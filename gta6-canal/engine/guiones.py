# -*- coding: utf-8 -*-
"""Exporta todos los guiones a GUIONES.md (texto narrado + qué se ve en pantalla)."""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
from episodes import EPISODES

def visual(s):
    t = s["t"]
    if t == "hook": return f'Gancho: «{s["big"]}» / {s["small"]}'
    if t == "stat": return f'Cifra animada: {s.get("prefix","")}{s["value"]}{s.get("suffix","")} — {s["label"]}'
    if t == "compare": return f'Comparativa: {s["left"]["name"]} ({", ".join(s["left"]["items"])}) vs {s["right"]["name"]} ({", ".join(s["right"]["items"])})'
    if t in ("bullets", "steps"): return f'{"Pasos" if t=="steps" else "Lista"}: {s.get("title","")} — ' + " · ".join(s["items"])
    if t == "faq": return "Preguntas: " + " · ".join(f"{q} → {a}" for q, a in s["items"])
    if t == "timeline": return f'Línea temporal: {s["title"]} — ' + " · ".join(f"{a} {b}" for a, b in s["events"] if a or b)
    if t == "map": return "Mapa ilustrado de Leonida, resalta: " + ", ".join(s["highlight"])
    if t == "card": return f'Tarjeta: {s["title"]} — {s["text"]}'
    if t == "profile": return f'Ficha: {s["name"]} — ' + " · ".join(s["facts"])
    if t == "outro": return f'Cierre: Suscríbete + siguiente video «{s["next"]}»'
    return t

out = ["# Guiones de los 19 videos\n", "Generado desde `engine/episodes.py` (edita allí y vuelve a renderizar).\n"]
for e in EPISODES:
    out.append(f'\n## {e["id"]} · {e["title"]}\n')
    for i, s in enumerate(e["scenes"], 1):
        out.append(f'**{i}. [{visual(s)}]**  \n🎙️ {s["say"]}\n')
open(os.path.join(os.path.dirname(__file__), "..", "GUIONES.md"), "w", encoding="utf-8").write("\n".join(out))
