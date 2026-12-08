"""CLI:  python -m gta6shorts <comando>

  auto     [--category X]   investiga, escribe el guion y renderiza el video
  research [--category X]   solo investigación + guion (para revisar antes de renderizar)
  render   guion.json       renderiza un guion existente (revisado/editado a mano)
  demo                      render de prueba con el guion de ejemplo
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from .config import load_config
from .pipeline import make_script, produce, slugify


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="gta6shorts", description="Shorts automáticos de GTA 6")
    ap.add_argument("--config", default=None)
    ap.add_argument("--tts", choices=["edge", "elevenlabs", "offline"], default=None, help="forzar proveedor de voz")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("auto", "research"):
        p = sub.add_parser(name)
        p.add_argument("--category", default=None)
    r = sub.add_parser("render")
    r.add_argument("script")
    r.add_argument("--no-history", action="store_true")
    sub.add_parser("demo")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(levelname)s %(message)s")
    cfg = load_config(args.config)

    if args.cmd in ("auto", "research"):
        script, dossier = make_script(cfg, args.category)
        drafts = cfg.resolve("output/drafts")
        drafts.mkdir(parents=True, exist_ok=True)
        base = drafts / slugify(script["topic"])
        base.with_suffix(".json").write_text(json.dumps(script, ensure_ascii=False, indent=2), "utf-8")
        base.with_suffix(".dossier.md").write_text(dossier, "utf-8")
        print(f"Guion: {base.with_suffix('.json')}\nDossier: {base.with_suffix('.dossier.md')}")
        if args.cmd == "research":
            return 0
        print(produce(cfg, script, tts_provider=args.tts))
        return 0
    if args.cmd == "render":
        script = json.loads(Path(args.script).read_text("utf-8"))
        print(produce(cfg, script, tts_provider=args.tts, record_history=not args.no_history))
        return 0
    if args.cmd == "demo":
        script = json.loads(cfg.resolve("examples/demo_script.json").read_text("utf-8"))
        print(produce(cfg, script, cfg.resolve("output/demo"), tts_provider=args.tts, record_history=False))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
