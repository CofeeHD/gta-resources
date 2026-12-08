"""Generación del guion (salida estructurada JSON) a partir del dossier."""
from __future__ import annotations

import json
import re

import anthropic

from .config import Config
from .research import FALLBACK_BETA

LABELS = ["OFICIAL", "RUMOR", "FILTRACION", "TEORIA", "DATO", "GUIA"]
HOST_POSES = ["none", "point", "surprised", "thinking"]
CAMERAS = ["zoom_in", "zoom_out", "pan_left", "pan_right", "pan_up", "shake"]
SFX = ["whoosh", "impact", "riser", "glitch", "none"]

SCRIPT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "topic", "category", "title", "scenes", "sources", "hashtags", "description", "verification_notes",
    ],
    "properties": {
        "topic": {"type": "string", "description": "Tema en una línea"},
        "category": {"type": "string"},
        "title": {"type": "string", "description": "Título de YouTube, máx. 70 caracteres, sin clickbait falso"},
        "scenes": {
            "type": "array",
            "description": "6 a 10 escenas. La escena 1 es el gancho (≤3 s). La última es el cierre/CTA.",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["narration", "on_screen_text", "label", "visual_queries", "emphasis_words", "camera", "sfx", "host"],
                "properties": {
                    "narration": {"type": "string", "description": "Texto que dice el narrador"},
                    "on_screen_text": {"type": "string", "description": "Texto animado grande, 2-6 palabras"},
                    "label": {"type": "string", "enum": LABELS},
                    "visual_queries": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "2-3 tomas distintas para cortes rápidos (en inglés, para buscar b-roll)",
                    },
                    "host": {
                        "type": "string",
                        "enum": HOST_POSES,
                        "description": "Pose del presentador animado: úsalo en el gancho, sorpresas, teorías y el cierre (3-4 escenas máx.)",
                    },
                    "emphasis_words": {"type": "array", "items": {"type": "string"}},
                    "camera": {"type": "string", "enum": CAMERAS},
                    "sfx": {"type": "string", "enum": SFX},
                },
            },
        },
        "sources": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["title", "url", "type"],
                "properties": {
                    "title": {"type": "string"},
                    "url": {"type": "string"},
                    "type": {"type": "string", "enum": ["oficial", "medio", "comunidad", "filtracion"]},
                },
            },
        },
        "hashtags": {"type": "array", "items": {"type": "string"}},
        "description": {"type": "string"},
        "verification_notes": {"type": "string", "description": "Qué está confirmado y qué no, para el revisor humano"},
    },
}

SCRIPT_SYSTEM = """Eres guionista de un canal de YouTube Shorts sobre GTA 6, en español latino neutro,
con estilo juvenil, dinámico y entretenido (como un amigo gamer que te cuenta algo increíble).

Formato:
- Duración hablada total entre {min_s} y {max_s} segundos: entre {min_w} y {max_w} palabras de narración en total.
- Escena 1 = GANCHO de máximo 3 segundos (≤9 palabras): una pregunta o dato impactante. Sin saludos, sin "hola a todos",
  sin "en este video". Empieza directo.
- Escenas intermedias: una idea por escena, frases cortas, lenguaje simple, curiosidad creciente
  (open loops: "pero lo más loco viene ahora…").
- Última escena: cierre que invite a comentar con una pregunta concreta y a suscribirse. Breve.
- Escribe números y siglas como se pronuncian ("GTA seis", "dos mil veintiséis") en la narración;
  en on_screen_text usa la forma visual ("GTA 6", "2026").

Veracidad (no negociable):
- Usa SOLO hechos presentes en el dossier. No agregues datos de tu memoria.
- Cada escena lleva la etiqueta del dato que presenta. Si es RUMOR, FILTRACION o TEORIA, la narración lo dice
  explícitamente ("según rumores…", "esto NO está confirmado…", "la comunidad cree que…").
- Nunca presentes un rumor como confirmado ni exageres el título más allá de lo que dice el video.
- sources: solo URLs que aparezcan en el dossier.
- La descripción incluye: resumen, lista de fuentes, aclaración de qué es oficial y qué no, y el aviso
  "Canal de fans, no afiliado con Rockstar Games ni Take-Two Interactive."
"""


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic()


def write_script(cfg: Config, dossier: str, history_titles: list[str], avoid: str | None = None) -> dict:
    min_s, max_s = cfg.get_path("video.min_seconds", 30), cfg.get_path("video.max_seconds", 60)
    # ~2.7 palabras/seg con voz neural a +12 %; dejamos margen para pausas y transiciones.
    min_w, max_w = int(min_s * 2.7) + 5, int(max_s * 2.7) - 25
    system = SCRIPT_SYSTEM.format(min_s=min_s, max_s=max_s, min_w=min_w, max_w=max_w)
    extra = f"\nNO elijas este tema (ya publicado): {avoid}" if avoid else ""
    user = (
        "DOSSIER DE INVESTIGACIÓN:\n" + dossier
        + "\n\nTemas ya publicados (evítalos):\n" + "\n".join(f"- {t}" for t in history_titles)
        + extra
        + "\n\nElige el mejor candidato del dossier y escribe el guion completo."
    )
    resp = _client().beta.messages.create(
        model=cfg.get_path("claude.model", "claude-opus-5-5"),
        max_tokens=16000,
        system=system,
        messages=[{"role": "user", "content": user}],
        thinking={"type": "adaptive"},
        output_config={
            "effort": cfg.get_path("claude.script_effort", "high"),
            "format": {"type": "json_schema", "schema": SCRIPT_SCHEMA},
        },
        betas=[FALLBACK_BETA],
        fallbacks="default",
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError(f"El guion fue rechazado por el modelo: {resp.stop_details}")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("El guion se cortó por max_tokens.")
    text = next(b.text for b in resp.content if b.type == "text")
    script = json.loads(text)
    validate_script(script, cfg)
    return script


def word_count(script: dict) -> int:
    return sum(len(re.findall(r"\w+", s["narration"])) for s in script["scenes"])


def validate_script(script: dict, cfg: Config) -> list[str]:
    """Validaciones duras (excepción) y avisos (lista)."""
    scenes = script.get("scenes") or []
    if not 3 <= len(scenes) <= 14:
        raise ValueError(f"Número de escenas inválido: {len(scenes)}")
    for s in scenes:
        if s["label"] not in LABELS:
            raise ValueError(f"Etiqueta inválida: {s['label']}")
    warnings = []
    hook_words = len(re.findall(r"\w+", scenes[0]["narration"]))
    if hook_words > 12:
        warnings.append(f"El gancho tiene {hook_words} palabras (ideal ≤ 9).")
    if any(s["label"] in ("RUMOR", "FILTRACION", "TEORIA") for s in scenes):
        unconf = re.compile(r"rumor|no (est[aá]|ha sido) confirmad|filtraci|teor[ií]a|se dice|la comunidad|supuestamente|podr[ií]a", re.I)
        for i, s in enumerate(scenes):
            if s["label"] in ("RUMOR", "FILTRACION", "TEORIA") and not unconf.search(s["narration"]):
                warnings.append(f"Escena {i + 1} es {s['label']} pero la narración no lo aclara.")
    if not script.get("sources"):
        warnings.append("El guion no tiene fuentes.")
    wc = word_count(script)
    if wc < cfg.get_path("video.min_seconds", 30) * 2.4:
        warnings.append(f"Guion corto ({wc} palabras): podría durar menos de 30 s.")
    return warnings
