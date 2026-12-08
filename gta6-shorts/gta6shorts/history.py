"""Registro de temas publicados para no repetir contenido."""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

STOP = set(
    "el la los las un una de del y o en que por para con sin es son al lo se su sus gta 6 vi grand theft auto "
    "todo todos nuevo nueva nuevos sobre como mas muy ya".split()
)


def _tokens(text: str) -> set[str]:
    t = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    return {w for w in re.findall(r"[a-z0-9]+", t) if w not in STOP and len(w) > 2}


class History:
    def __init__(self, path: Path):
        self.path = path
        self.items: list[dict] = json.loads(path.read_text("utf-8")) if path.exists() else []

    def titles(self, limit: int = 60) -> list[str]:
        return [f"{i['topic']} ({i['category']})" for i in self.items[-limit:]]

    def is_duplicate(self, topic: str, threshold: float = 0.6) -> str | None:
        a = _tokens(topic)
        if not a:
            return None
        for it in self.items:
            b = _tokens(it["topic"])
            if b and len(a & b) / len(a | b) >= threshold:
                return it["topic"]
        return None

    def add(self, topic: str, category: str, title: str, video: str) -> None:
        self.items.append(
            {
                "topic": topic,
                "category": category,
                "title": title,
                "video": video,
                "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.items, ensure_ascii=False, indent=2), "utf-8")
