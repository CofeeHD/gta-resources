"""Biblioteca de imágenes/clips con licencia verificada + fondos generados.

Regla: solo se usa material declarado en assets/licensed/manifest.yaml con una
licencia permitida (config.assets.allowed_licenses). Lo que no esté declarado
se ignora. Si no hay material adecuado se genera un fondo original.
"""
from __future__ import annotations

import logging
import math
import os
import re
from dataclasses import dataclass
from pathlib import Path

import requests
import yaml
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .config import Config, hex_to_rgb

log = logging.getLogger(__name__)

VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}


@dataclass
class Asset:
    path: Path
    kind: str  # image | video | generated
    license: str
    source: str = ""
    attribution: str = ""
    tags: tuple[str, ...] = ()


def _words(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-záéíóúñ0-9]+", s.lower()) if len(w) > 2}


class AssetLibrary:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.dir = cfg.resolve(cfg.get_path("assets.library_dir"))
        self.allowed = {l.lower() for l in cfg.get_path("assets.allowed_licenses", [])}
        self.assets: list[Asset] = []
        self.used: set[Path] = set()
        manifest = cfg.resolve(cfg.get_path("assets.manifest"))
        if manifest.exists():
            entries = yaml.safe_load(manifest.read_text("utf-8")) or []
            for e in entries:
                p = (self.dir / e["file"]).resolve()
                lic = str(e.get("license", "")).lower()
                if lic not in self.allowed:
                    log.warning("Ignorado (licencia '%s' no permitida): %s", lic, e["file"])
                    continue
                if not p.exists():
                    log.warning("No existe: %s", p)
                    continue
                kind = "video" if p.suffix.lower() in VIDEO_EXT else "image"
                self.assets.append(
                    Asset(p, kind, lic, e.get("source", ""), e.get("attribution", ""), tuple(t.lower() for t in e.get("tags", [])))
                )

    def find(self, query: str) -> Asset | None:
        if query.startswith("file:"):  # referencia directa a un archivo del manifiesto
            target = (self.dir / query[5:].strip()).resolve()
            for a in self.assets:
                if a.path == target:
                    self.used.add(a.path)
                    return a
            log.warning("No está en el manifiesto (o sin licencia válida): %s", query)
            return None
        q = _words(query)
        best, score = None, 0.0
        for a in self.assets:
            if "host" in a.tags:
                continue
            s = len(q & set(a.tags)) + 0.5 * len(q & _words(a.path.stem))
            if a.path in self.used:
                s -= 0.75  # preferir variedad
            if s > score:
                best, score = a, s
        if best:
            self.used.add(best.path)
            return best
        return self._pexels(query) if self.cfg.get_path("assets.pexels_fallback") else None

    def find_host(self, pose: str) -> Asset | None:
        """Presentador del canal: PNG transparente con tags [host, <pose>]."""
        hosts = [a for a in self.assets if "host" in a.tags]
        for a in hosts:
            if pose.lower() in a.tags:
                return a
        return hosts[0] if hosts else None

    # B-roll genérico (autos, playas, neón…). Licencia Pexels: uso gratuito, sin atribución obligatoria.
    def _pexels(self, query: str) -> Asset | None:
        key = os.environ.get("PEXELS_API_KEY")
        if not key:
            return None
        q = re.sub(r"\b(gta|grand theft auto|rockstar|lucia|jason|vi|6)\b", "", query, flags=re.I).strip() or "miami night"
        try:
            r = requests.get(
                "https://api.pexels.com/videos/search",
                headers={"Authorization": key},
                params={"query": q, "orientation": "portrait", "size": "medium", "per_page": 5},
                timeout=30,
            )
            r.raise_for_status()
            for v in r.json().get("videos", []):
                files = sorted(
                    [f for f in v["video_files"] if f.get("height", 0) >= 1280 and f.get("file_type") == "video/mp4"],
                    key=lambda f: f["height"],
                )
                if not files:
                    continue
                dst = self.dir / "pexels" / f"pexels_{v['id']}.mp4"
                if not dst.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    with requests.get(files[0]["link"], stream=True, timeout=120) as dl:
                        dl.raise_for_status()
                        with open(dst, "wb") as fh:
                            for chunk in dl.iter_content(1 << 16):
                                fh.write(chunk)
                    self._append_manifest(dst, q, v)
                a = Asset(dst, "video", "pexels", v.get("url", ""), v.get("user", {}).get("name", ""), tuple(_words(q)))
                if a.path in self.used:
                    continue
                self.used.add(a.path)
                return a
        except requests.RequestException as exc:
            log.warning("Pexels falló: %s", exc)
        return None

    def _append_manifest(self, path: Path, q: str, v: dict) -> None:
        manifest = self.cfg.resolve(self.cfg.get_path("assets.manifest"))
        entries = yaml.safe_load(manifest.read_text("utf-8")) if manifest.exists() else []
        entries = entries or []
        entries.append(
            {
                "file": str(path.relative_to(self.dir)),
                "license": "pexels",
                "source": v.get("url", ""),
                "attribution": v.get("user", {}).get("name", ""),
                "tags": sorted(_words(q)),
            }
        )
        manifest.write_text(yaml.safe_dump(entries, allow_unicode=True, sort_keys=False), "utf-8")


# ------------------------------------------------------------------ gráficos
def load_font(cfg: Config, size: int) -> ImageFont.FreeTypeFont:
    custom = cfg.get_path("style.font_file")
    for cand in [cfg.resolve(custom) if custom else None, Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")]:
        if cand and Path(cand).exists():
            return ImageFont.truetype(str(cand), size)
    return ImageFont.load_default(size)


def generated_background(cfg: Config, seed: int, keyword: str, out: Path, scale: float = 1.0) -> Path:
    """Fondo original estilo 'Vice City neón': degradado atardecer, sol con franjas, cuadrícula y palmeras."""
    W, H = int(cfg.get_path("video.width") * scale), int(cfg.get_path("video.height") * scale)
    pal = cfg.get_path("style.palette")
    dark, pri, sec, acc = (hex_to_rgb(pal[k]) for k in ("dark", "primary", "secondary", "accent"))
    img = Image.new("RGB", (W, H), dark)
    d = ImageDraw.Draw(img)
    horizon = int(H * (0.55 + 0.05 * math.sin(seed)))
    for y in range(horizon):
        k = y / horizon
        c = tuple(int(dark[i] * (1 - k) ** 1.5 + (pri[i] * 0.7 + acc[i] * 0.3) * k**1.5) for i in range(3))
        d.line([(0, y), (W, y)], fill=c)
    # Sol con franjas
    r = int(W * 0.33)
    cx = int(W * (0.5 + 0.18 * math.sin(seed * 1.7)))
    sun = Image.new("L", (W, H), 0)
    sd = ImageDraw.Draw(sun)
    sd.ellipse([cx - r, horizon - r * 1.3, cx + r, horizon + r * 0.7], fill=255)
    for i in range(7):
        yy = horizon - int(r * 0.1) - i * int(r * 0.13)
        sd.rectangle([0, yy, W, yy + int((4 + (6 - i) * 3) * scale)], fill=0)
    sun_col = Image.new("RGB", (W, H), acc)
    img.paste(sun_col, (0, 0), sun)
    # Suelo con cuadrícula en perspectiva
    d.rectangle([0, horizon, W, H], fill=dark)
    for i in range(1, 22):
        y = horizon + int((H - horizon) * (i / 22) ** 2.2)
        d.line([(0, y), (W, y)], fill=sec, width=max(1, int(3 * scale)))
    for i in range(-14, 15):
        d.line([(W / 2 + i * 12 * scale, horizon), (W / 2 + i * W * 0.18, H)], fill=sec, width=max(1, int(3 * scale)))
    # Palmeras (siluetas con tronco curvo y hojas caídas)
    sil = (10, 4, 18)
    for side in (-1, 1):
        bx = W / 2 + side * W * (0.40 + 0.04 * math.cos(seed + side))
        base_y = horizon + 40 * scale
        height = H * (0.30 + 0.03 * math.sin(seed * 2 + side))
        lean = -side * W * 0.06
        pts = [(bx + lean * (k / 12) ** 2, base_y - height * k / 12) for k in range(13)]
        for k in range(12):
            d.line([pts[k], pts[k + 1]], fill=sil, width=int((30 - k * 1.2) * scale))
        tx, ty = pts[-1]
        for a in range(9):
            ang = math.pi * (0.05 + 0.9 * a / 8)
            length = (190 + 40 * math.sin(a * 2.1 + seed)) * scale
            prev = (tx, ty)
            for k in range(1, 11):
                u = k / 10
                x = tx + math.cos(ang) * length * u
                y = ty - math.sin(ang) * length * u * 0.55 + (length * 0.75) * u**2
                d.line([prev, (x, y)], fill=sil, width=max(2, int((16 - 13 * u) * scale)))
                prev = (x, y)
    # Palabra clave gigante y tenue
    if keyword:
        f = load_font(cfg, int(W * 0.22))
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        kw = keyword.upper()[:10]
        bb = ld.textbbox((0, 0), kw, font=f)
        ld.text(((W - (bb[2] - bb[0])) / 2, H * 0.16), kw, font=f, fill=(*sec, 38))
        img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
    img = img.filter(ImageFilter.GaussianBlur(1.2 * scale))
    img.save(out, quality=95)
    return out


def compose_still(cfg: Config, src: Path, out: Path, scale: float = 1.0) -> Path:
    """Encaja una imagen en 9:16: si es horizontal, fondo desenfocado + imagen centrada."""
    W, H = int(cfg.get_path("video.width") * scale), int(cfg.get_path("video.height") * scale)
    im = Image.open(src).convert("RGB")
    ratio = im.width / im.height
    bg = im.resize((W, int(W / ratio)) if ratio < W / H else (int(H * ratio), H), Image.LANCZOS)
    bg = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2, (bg.width - W) // 2 + W, (bg.height - H) // 2 + H))
    if ratio > 0.75:  # horizontal o cuadrada
        bg = bg.filter(ImageFilter.GaussianBlur(40 * scale)).point(lambda v: int(v * 0.55))
        fg = im.resize((W, int(W / ratio)), Image.LANCZOS)
        fh = min(fg.height, int(H * 0.62))
        if fg.height > fh:
            fg = im.resize((int(fh * ratio), fh), Image.LANCZOS)
        bg.paste(fg, ((W - fg.width) // 2, int(H * 0.30)))
    bg.save(out, quality=95)
    return out


def text_card(cfg: Config, text: str, label: str, out: Path) -> Path:
    """PNG transparente: etiqueta de veracidad + texto grande animable."""
    W = cfg.get_path("video.width")
    pal = cfg.get_path("style.palette")
    labels = cfg.get_path("style.labels")
    pretty = {"TEORIA": "TEORÍA", "FILTRACION": "FILTRACIÓN", "GUIA": "GUÍA"}.get(label, label)
    img = Image.new("RGBA", (W, 620), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # etiqueta
    lf = load_font(cfg, 46)
    tb = d.textbbox((0, 0), pretty, font=lf)
    bw, bh = tb[2] - tb[0] + 56, tb[3] - tb[1] + 30
    bx = (W - bw) // 2
    col = hex_to_rgb(labels.get(label, pal["secondary"]))
    d.rounded_rectangle([bx, 10, bx + bw, 10 + bh], radius=bh // 2, fill=(*col, 255))
    d.text((bx + 28, 10 + 15 - tb[1]), pretty, font=lf, fill=(0, 0, 0, 255))
    # texto principal con ajuste de línea
    size = 104
    words = text.upper().split()
    while True:
        f = load_font(cfg, size)
        lines, cur = [], ""
        for w in words:
            test = (cur + " " + w).strip()
            if d.textlength(test, font=f) > W - 120 and cur:
                lines.append(cur)
                cur = w
            else:
                cur = test
        lines.append(cur)
        if len(lines) <= 3 or size <= 64:
            break
        size -= 8
    y = 10 + bh + 30
    for i, ln in enumerate(lines):
        lw = d.textlength(ln, font=f)
        fill = hex_to_rgb(pal["primary"] if i % 2 == 0 else pal["secondary"])
        x = (W - lw) / 2
        d.text((x + 6, y + 8), ln, font=f, fill=(0, 0, 0, 160))  # sombra
        d.text((x, y), ln, font=f, fill=(255, 255, 255, 255), stroke_width=10, stroke_fill=(*fill, 255))
        y += int(size * 1.12)
    img = img.crop((0, 0, W, min(620, y + 20)))
    img.save(out)
    return out
