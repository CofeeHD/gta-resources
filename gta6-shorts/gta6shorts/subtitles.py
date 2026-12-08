"""Subtítulos dinámicos (ASS): bloques de 2-3 palabras, palabra activa resaltada con "pop"."""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from .config import Config, hex_to_ass
from .tts import Word


def _ts(t: float) -> str:
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _norm(w: str) -> str:
    w = unicodedata.normalize("NFKD", w.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", w)


def _esc(t: str) -> str:
    return t.replace("\\", "").replace("{", "(").replace("}", ")")


def build_ass(
    timeline: list[tuple[float, list[Word], list[str]]],
    cfg: Config,
    out: Path,
) -> Path:
    """timeline: [(inicio_escena, palabras_con_tiempo_relativo, palabras_enfasis)]."""
    st = cfg["style"]
    W, H = cfg.get_path("video.width"), cfg.get_path("video.height")
    size = st.get("subtitle_size", 92)
    hi = hex_to_ass(st.get("subtitle_highlight", "#FFE600"))
    emph = hex_to_ass(st["palette"]["primary"])
    white = "&H00FFFFFF"
    y = st.get("subtitle_y", 1330)
    per = max(1, int(st.get("subtitle_words_per_chunk", 3)))

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,{st.get('subtitle_font', 'DejaVu Sans')},{size},{white},{white},&H00000000,&H96000000,-1,0,0,0,100,100,1,0,1,9,4,5,60,60,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    for scene_start, words, emphasis in timeline:
        emph_set = {_norm(e) for phrase in emphasis for e in phrase.split()}
        for c in range(0, len(words), per):
            chunk = words[c : c + per]
            chunk_end = words[c + per].start if c + per < len(words) else chunk[-1].end + 0.15
            for k, w in enumerate(chunk):
                start = scene_start + w.start
                end = scene_start + (chunk[k + 1].start if k + 1 < len(chunk) else chunk_end)
                parts = []
                for j, ww in enumerate(chunk):
                    txt = _esc(ww.text.upper())
                    if j == k:
                        color = emph if _norm(ww.text) in emph_set else hi
                        parts.append(
                            r"{\c" + color + r"&\fscx118\fscy118\t(0,90,\fscx108\fscy108)}" + txt + r"{\c" + white + r"&\fscx100\fscy100}"
                        )
                    else:
                        parts.append(txt)
                pop = r"\fad(40,0)\t(0,80,\fscx104\fscy104)" if k == 0 else ""
                lines.append(
                    f"Dialogue: 0,{_ts(start)},{_ts(end)},Sub,,0,0,0,,{{\\an5\\pos({W // 2},{y}){pop}}}" + " ".join(parts)
                )
    out.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")
    return out
