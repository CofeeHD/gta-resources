"""Orquestación: investigar → guion → voz → render → metadatos → historial."""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from datetime import datetime
from pathlib import Path

from .config import Config
from .history import History
from .render import render_video
from .scriptwriter import validate_script, write_script
from .tts import synthesize_scenes

log = logging.getLogger(__name__)

DISCLAIMER = "Canal de fans, no afiliado con Rockstar Games ni Take-Two Interactive. Grand Theft Auto es marca de Take-Two Interactive."


def slugify(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:60] or "video"


def history_for(cfg: Config) -> History:
    return History(cfg.resolve("data/history.json"))


def make_script(cfg: Config, category: str | None = None) -> tuple[dict, str]:
    from .research import research

    hist = history_for(cfg)
    dossier = research(cfg, hist.titles(), category)
    script = write_script(cfg, dossier, hist.titles())
    dup = hist.is_duplicate(script["topic"])
    if dup:
        log.warning("Tema repetido (%s). Pidiendo otro candidato…", dup)
        script = write_script(cfg, dossier, hist.titles(), avoid=script["topic"])
        if hist.is_duplicate(script["topic"]):
            raise RuntimeError("El dossier solo contenía temas ya publicados. Prueba otra categoría.")
    return script, dossier


def build_metadata(cfg: Config, script: dict, plans, duration: float) -> dict:
    labels = sorted({s["label"] for s in script["scenes"]})
    status_lines = {
        "OFICIAL": "✅ OFICIAL: confirmado por Rockstar Games / Take-Two.",
        "RUMOR": "⚠️ RUMOR: reportado por terceros, sin confirmación oficial.",
        "FILTRACION": "⚠️ FILTRACIÓN: material no verificado.",
        "TEORIA": "💭 TEORÍA: especulación de la comunidad.",
    }
    desc = [script["description"].strip(), ""]
    legend = [status_lines[l] for l in labels if l in status_lines]
    if legend:
        desc += ["Qué es qué en este video:"] + legend + [""]
    if script.get("sources"):
        desc += ["Fuentes:"] + [f"- {s['title']}: {s['url']}" for s in script["sources"]] + [""]
    credits = sorted({f"{v.attribution} ({v.license}) {v.source}".strip()
                      for p in plans for v in p.visuals
                      if v.license in ("cc-by", "cc-by-sa", "pexels") and (v.attribution or v.source)})
    if credits:
        desc += ["Créditos de imagen/video:"] + [f"- {c}" for c in credits] + [""]
    desc += ["Música y efectos de sonido: originales, generados para este canal.", DISCLAIMER]
    tags = [h if h.startswith("#") else f"#{h}" for h in script.get("hashtags", [])]
    for must in ("#GTA6", "#Shorts"):
        if must.lower() not in {t.lower() for t in tags}:
            tags.append(must)
    desc += ["", " ".join(tags[:12])]
    return {
        "title": script["title"][:100],
        "description": "\n".join(desc),
        "hashtags": tags,
        "category": script["category"],
        "topic": script["topic"],
        "duration_seconds": round(duration, 2),
        "labels": labels,
        "verification_notes": script.get("verification_notes", ""),
        "review_status": "pendiente_de_revision" if cfg.get_path("safety.require_human_review", True) else "aprobado",
        "made_for_kids": False,
        "contains_synthetic_media": True,  # voz IA → declarar al subir a YouTube
    }


def produce(cfg: Config, script: dict, out_dir: Path | None = None, tts_provider: str | None = None,
            record_history: bool = True, voice_file: Path | None = None, words_file: Path | None = None) -> Path:
    warnings = validate_script(script, cfg)
    for w in warnings:
        log.warning("Guion: %s", w)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = out_dir or cfg.resolve("output") / f"{stamp}-{slugify(script['topic'])}"
    work = out_dir / "work"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=2), "utf-8")

    if voice_file:
        from .tts import from_external

        voice = from_external(script, voice_file, words_file, work / "voice", cfg)
    else:
        voice = synthesize_scenes(script, cfg, work / "voice", tts_provider)
    total = sum(v.duration for v in voice) + cfg.get_path("video.end_padding", 0.6)
    lo, hi = cfg.get_path("video.min_seconds", 30), cfg.get_path("video.max_seconds", 60)
    if not lo <= total <= hi:
        log.warning("Duración %.1fs fuera de %d–%d s", total, lo, hi)

    video, plans = render_video(cfg, script, voice, work, out_dir / "video.mp4")
    from .tts import ffprobe_duration

    meta = build_metadata(cfg, script, plans, ffprobe_duration(video))
    meta["warnings"] = warnings
    (out_dir / "metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), "utf-8")
    (out_dir / "description.txt").write_text(meta["description"], "utf-8")
    if record_history:
        history_for(cfg).add(script["topic"], script["category"], script["title"], str(video))
    return video
