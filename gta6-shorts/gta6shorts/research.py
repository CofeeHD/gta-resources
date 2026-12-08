"""Investigación automática: titulares RSS + Claude con búsqueda web.

El resultado es un "dossier" en texto con candidatos de tema, cada afirmación
etiquetada (OFICIAL / RUMOR / FILTRACION / TEORIA) y con su URL de origen.
Los titulares RSS solo se usan como pistas: el modelo debe verificar cada dato.
"""
from __future__ import annotations

import logging
from datetime import date

import anthropic
import feedparser

from .config import Config

log = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


def fetch_rss_headlines(cfg: Config) -> list[dict]:
    items: list[dict] = []
    for url in cfg.get_path("research.rss_feeds", []):
        try:
            feed = feedparser.parse(url)
        except Exception as exc:  # red caída, feed inválido…
            log.warning("RSS falló (%s): %s", url, exc)
            continue
        for e in feed.entries:
            items.append(
                {
                    "title": e.get("title", ""),
                    "link": e.get("link", ""),
                    "published": e.get("published", ""),
                    "source": (e.get("source") or {}).get("title", ""),
                }
            )
    seen, out = set(), []
    for it in items:
        key = it["title"].lower()[:80]
        if key and key not in seen:
            seen.add(key)
            out.append(it)
    return out[: cfg.get_path("research.max_rss_items", 25)]


RESEARCH_SYSTEM = """Eres el investigador de un canal de YouTube Shorts dedicado EXCLUSIVAMENTE a Grand Theft Auto VI (GTA 6).
Tu trabajo es encontrar temas interesantes, recientes y con potencial viral, y VERIFICARLOS.

Reglas de veracidad (obligatorias):
- Nunca inventes noticias, fechas, cifras, nombres ni citas. Si no lo encontraste en una fuente, no existe.
- Prioriza fuentes oficiales: {official}. Después, medios reconocidos: {media}.
- Clasifica cada afirmación con UNA etiqueta:
  OFICIAL = confirmado por Rockstar Games / Take-Two (comunicado, tráiler, web o redes oficiales).
  RUMOR = reportado por medios o insiders sin confirmación oficial.
  FILTRACION = proviene de una filtración no verificada.
  TEORIA = especulación o análisis de la comunidad.
- Un tráiler oficial es fuente OFICIAL para lo que se ve en él; la interpretación de lo que se ve es TEORIA.
- Si fuentes se contradicen, dilo. Si algo fue desmentido, dilo.
- Indica la fecha de cada fuente cuando la tengas. Hoy es {today}.
"""

RESEARCH_PROMPT = """Investiga temas para el próximo Short sobre GTA 6.
{category_line}
Titulares RSS recientes (solo pistas; verifica antes de usar):
{rss}

Temas YA publicados en el canal (NO los repitas ni hagas variaciones obvias):
{history}

Entrega un dossier en español con 3 a 5 temas candidatos. Para cada candidato:
1. Tema (una línea) y categoría (una de: {categories}).
2. Por qué puede ser viral (novedad, curiosidad, polémica, utilidad).
3. Hechos verificados, cada uno con etiqueta [OFICIAL|RUMOR|FILTRACION|TEORIA], URL y fecha.
4. Qué NO se sabe todavía.
Termina recomendando el mejor candidato.
"""


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic()


def research(cfg: Config, history_titles: list[str], category: str | None = None) -> str:
    """Devuelve el dossier de investigación (texto) con fuentes."""
    rss = fetch_rss_headlines(cfg)
    rss_txt = "\n".join(f"- {r['title']} ({r['source']}, {r['published']}) {r['link']}" for r in rss) or "- (sin titulares)"
    hist_txt = "\n".join(f"- {t}" for t in history_titles) or "- (ninguno todavía)"
    category_line = f"Categoría solicitada: {category}." if category else "Elige la categoría con más potencial ahora mismo."

    system = RESEARCH_SYSTEM.format(
        official=", ".join(cfg.get_path("research.official_domains", [])),
        media=", ".join(cfg.get_path("research.trusted_media_domains", [])),
        today=date.today().isoformat(),
    )
    messages: list[dict] = [
        {
            "role": "user",
            "content": RESEARCH_PROMPT.format(
                category_line=category_line,
                rss=rss_txt,
                history=hist_txt,
                categories=", ".join(cfg.get_path("categories", [])),
            ),
        }
    ]
    tools = [
        {"type": "web_search_20260318", "name": "web_search", "max_uses": cfg.get_path("claude.max_web_searches", 8)},
        {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 6},
    ]

    client = _client()
    for _ in range(6):  # reanuda turnos pausados por herramientas de servidor
        with client.beta.messages.stream(
            model=cfg.get_path("claude.model", "claude-opus-5-5"),
            max_tokens=32000,
            system=system,
            messages=messages,
            tools=tools,
            thinking={"type": "adaptive"},
            output_config={"effort": cfg.get_path("claude.research_effort", "high")},
            betas=[FALLBACK_BETA],
            fallbacks="default",
        ) as stream:
            resp = stream.get_final_message()
        if resp.stop_reason == "refusal":
            raise RuntimeError(f"La investigación fue rechazada por el modelo: {resp.stop_details}")
        if resp.stop_reason == "pause_turn":
            messages.append({"role": "assistant", "content": resp.content})
            continue
        break

    text = "\n".join(b.text for b in resp.content if b.type == "text").strip()
    # Añade al final las URLs citadas para que el guionista pueda referenciarlas.
    cited = []
    for b in resp.content:
        for c in getattr(b, "citations", None) or []:
            url = getattr(c, "url", None)
            if url and url not in cited:
                cited.append(url)
    if cited:
        text += "\n\nFuentes citadas:\n" + "\n".join(f"- {u}" for u in cited)
    if not text:
        raise RuntimeError("La investigación no devolvió texto.")
    return text
