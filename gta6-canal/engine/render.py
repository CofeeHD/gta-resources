# -*- coding: utf-8 -*-
"""Motor de montaje: genera voz, música, animaciones, subtítulos, miniatura y metadatos.

Uso:
    python3 engine/render.py                 # los 19 videos
    python3 engine/render.py 01 07           # solo algunos
    CHANNEL="MI CANAL" python3 engine/render.py
"""
import math, os, random, subprocess, sys, json, textwrap
from functools import lru_cache
from multiprocessing import Pool

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageChops

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from episodes import EPISODES  # noqa: E402
import tts, music  # noqa: E402

W, H, FPS = 1920, 1080, 30
CHANNEL = os.environ.get("CHANNEL", "ZONA SEIS")
OUT = os.path.join(ROOT, "salida")
CACHE = os.path.join(ROOT, ".cache")
FONT_ANTON = os.path.join(ROOT, "fonts", "Anton.ttf")
FONT_MONT = os.path.join(ROOT, "fonts", "Montserrat.ttf")
DISCLAIMER = "Canal de fans no oficial · Sin afiliación con Rockstar Games"

PALETTES = [
    dict(a=(255, 46, 136), b=(25, 227, 255), c=(255, 200, 70), top=(8, 4, 26), mid=(52, 10, 78), hor=(255, 92, 120)),
    dict(a=(255, 120, 40), b=(80, 230, 255), c=(255, 230, 90), top=(6, 8, 28), mid=(30, 20, 90), hor=(255, 120, 90)),
    dict(a=(190, 70, 255), b=(40, 255, 190), c=(255, 210, 80), top=(6, 4, 20), mid=(40, 10, 70), hor=(240, 80, 180)),
    dict(a=(255, 60, 90), b=(255, 210, 60), c=(60, 220, 255), top=(10, 4, 18), mid=(70, 12, 50), hor=(255, 130, 80)),
]
WHITE = (255, 255, 255)
DARK = (10, 6, 22)


# ---------------------------------------------------------------- utilidades
def clamp(x, a=0.0, b=1.0):
    return a if x < a else b if x > b else x


def ease_out(p):
    p = clamp(p)
    return 1 - (1 - p) ** 3


def ease_back(p):
    p = clamp(p)
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (p - 1) ** 3 + c1 * (p - 1) ** 2


@lru_cache(maxsize=256)
def font(kind, size, weight=700):
    if kind == "anton":
        return ImageFont.truetype(FONT_ANTON, size)
    f = ImageFont.truetype(FONT_MONT, size)
    try:
        f.set_variation_by_axes([weight])
    except Exception:
        pass
    return f


_sprites = {}


def text_sprite(text, kind="mont", size=48, weight=700, fill=WHITE, stroke=0, stroke_fill=DARK, glow=None, maxw=None):
    if maxw:
        while size > 18:
            f = font(kind, size, weight)
            if f.getlength(text) + 2 * stroke <= maxw:
                break
            size = int(size * 0.94)
    key = (text, kind, size, weight, fill, stroke, stroke_fill, glow)
    if key in _sprites:
        return _sprites[key]
    f = font(kind, size, weight)
    l, t, r, b = f.getbbox(text, stroke_width=stroke)
    pad = 30 if glow else 6
    im = Image.new("RGBA", (r - l + 2 * pad, b - t + 2 * pad), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if glow:
        g = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ImageDraw.Draw(g).text((pad - l, pad - t), text, font=f, fill=glow + (255,), stroke_width=stroke + 4, stroke_fill=glow + (255,))
        g = g.filter(ImageFilter.GaussianBlur(14))
        im = Image.alpha_composite(im, g)
        d = ImageDraw.Draw(im)
    d.text((pad - l, pad - t), text, font=f, fill=fill + (255,) if len(fill) == 3 else fill,
           stroke_width=stroke, stroke_fill=stroke_fill)
    _sprites[key] = im
    return im


def tinted(sprite, color):
    key = ("tint", id(sprite), color)
    if key in _sprites:
        return _sprites[key]
    im = Image.new("RGBA", sprite.size, color + (0,))
    im.putalpha(sprite.getchannel("A").point(lambda v: int(v * 0.8)))
    _sprites[key] = im
    return im


def panel(w, h, fill=(12, 8, 30, 200), radius=22, border=None, bw=3):
    key = ("panel", w, h, fill, radius, border, bw)
    if key in _sprites:
        return _sprites[key]
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=fill, outline=border, width=bw if border else 0)
    _sprites[key] = im
    return im


def paste(img, sp, x, y, alpha=1.0, anchor="mm", scale=1.0):
    if alpha <= 0.01:
        return
    if scale != 1.0:
        sp = sp.resize((max(1, int(sp.width * scale)), max(1, int(sp.height * scale))), Image.BILINEAR)
    if anchor[0] == "m":
        x -= sp.width // 2
    elif anchor[0] == "r":
        x -= sp.width
    if anchor[1] == "m":
        y -= sp.height // 2
    elif anchor[1] == "b":
        y -= sp.height
    mask = sp.getchannel("A")
    if alpha < 0.99:
        mask = mask.point(lambda v, a=alpha: int(v * a))
    img.paste(sp, (int(x), int(y)), mask)


def wrap(text, f, maxw):
    words, lines, cur = text.split(), [], ""
    for w_ in words:
        t = (cur + " " + w_).strip()
        if f.getlength(t) <= maxw:
            cur = t
        else:
            lines.append(cur)
            cur = w_
    if cur:
        lines.append(cur)
    return lines


# ---------------------------------------------------------------- fondo
_bg_cache = {}
BG_FRAMES = 60
HORIZON = 650


def _palms(pal):
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    col = (6, 2, 14, 255)
    for (bx, lean, hgt, flip) in [(110, 120, 560, 1), (300, 60, 420, 1), (1820, -130, 590, -1), (1640, -50, 400, -1)]:
        pts = []
        for i in range(21):
            s = i / 20
            pts.append((bx + lean * s ** 1.7, H - 80 - hgt * s))
        for i in range(20):
            wdt = 22 - 12 * i / 20
            d.line([pts[i], pts[i + 1]], fill=col, width=int(wdt))
        tx, ty = pts[-1]
        for ang in [-170, -140, -110, -60, -30, -5, 20, 200]:
            a = math.radians(ang)
            L = 210
            ex, ey = tx + math.cos(a) * L, ty + math.sin(a) * L * 0.55 + 60
            mx, my = tx + math.cos(a) * L * 0.5, ty + math.sin(a) * L * 0.4 - 25
            nx, ny = -(my - ty), (mx - tx)
            n = math.hypot(nx, ny) or 1
            nx, ny = nx / n * 18, ny / n * 18
            d.polygon([(tx, ty), (mx + nx, my + ny), (ex, ey), (mx - nx, my - ny)], fill=col)
    return im


def build_bg(pi):
    if pi in _bg_cache:
        return _bg_cache[pi]
    pal = PALETTES[pi]
    y = np.linspace(0, 1, HORIZON)[:, None]
    top, mid, hor = [np.array(c, np.float32) for c in (pal["top"], pal["mid"], pal["hor"])]
    sky = np.where(y < 0.6, top + (mid - top) * (y / 0.6), mid + (hor - mid) * ((y - 0.6) / 0.4))
    sky = np.repeat(sky[:, None, :], W, axis=1).reshape(HORIZON, W, 3)
    base = Image.new("RGB", (W, H), pal["top"])
    base.paste(Image.fromarray(sky.astype(np.uint8)), (0, 0))
    # sol
    sun = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sun)
    cx, cy, r = W // 2, HORIZON - 40, 250
    for i in range(r * 2):
        yy = cy - r + i
        p = i / (2 * r)
        c = tuple(int(pal["c"][k] * (1 - p) + pal["a"][k] * p) for k in range(3))
        half = math.sqrt(max(0, r * r - (yy - cy) ** 2))
        cut = (i > r * 0.9) and ((i // 14) % 2 == 1) and i < 2 * r
        if not cut and yy < HORIZON:
            sd.line([(cx - half, yy), (cx + half, yy)], fill=c + (255,))
    glow = sun.filter(ImageFilter.GaussianBlur(40))
    base.paste(glow, (0, 0), glow)
    base.paste(sun, (0, 0), sun)
    # montañas
    rnd = random.Random(pi)
    m = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    md = ImageDraw.Draw(m)
    pts = [(0, HORIZON)]
    x = 0
    while x < W:
        x += rnd.randint(60, 160)
        pts.append((x, HORIZON - rnd.randint(20, 110) * (0.4 if abs(x - W / 2) < 300 else 1)))
    pts.append((W, HORIZON))
    md.polygon(pts, fill=(20, 8, 40, 255))
    base.paste(m, (0, 0), m)
    stars = [(rnd.randint(0, W), rnd.randint(0, 380), rnd.random()) for _ in range(140)]
    palms = _palms(pal)
    frames = []
    vx, vy = W / 2, HORIZON
    for fi in range(BG_FRAMES):
        f = base.copy()
        d = ImageDraw.Draw(f)
        for (sx, sy, ph) in stars:
            tw = 0.5 + 0.5 * math.sin(2 * math.pi * (fi / BG_FRAMES * 2 + ph * 6))
            v = int(120 + 135 * tw)
            d.point((sx, sy), fill=(v, v, v))
            if ph > 0.85:
                d.point((sx + 1, sy), fill=(v, v, v))
        d.rectangle([0, HORIZON, W, H], fill=(14, 4, 30))
        grid = Image.new("RGBA", (W, H - HORIZON), (0, 0, 0, 0))
        gd = ImageDraw.Draw(grid)
        gc = pal["a"] + (255,)
        phase = fi / BG_FRAMES
        hf = H - HORIZON
        for k in range(24):
            z = k + 1 - phase  # profundidad: al avanzar la fase, las líneas se acercan
            yy = hf * 1.2 / (z + 1.2)  # distancia desde el horizonte (perspectiva)
            if 0 <= yy < hf:
                gd.line([(0, yy), (W, yy)], fill=gc, width=2)
        for k in range(-24, 25):
            x0 = vx + k * 45
            x1 = vx + k * 260
            gd.line([(x0, 0), (x1, H - HORIZON)], fill=gc, width=2)
        gg = grid.filter(ImageFilter.GaussianBlur(4))
        f.paste(gg, (0, HORIZON), gg)
        f.paste(grid, (0, HORIZON), grid)
        f.paste(palms, (0, 0), palms)
        frames.append(f)
    # oscurecer para legibilidad + viñeta
    vign = Image.new("L", (W, H), 0)
    vd = ImageDraw.Draw(vign)
    vd.ellipse([-300, -250, W + 300, H + 250], fill=255)
    vign = vign.filter(ImageFilter.GaussianBlur(160))
    darkf = Image.new("RGB", (W, H), (0, 0, 0))
    out = []
    for f in frames:
        f = Image.blend(darkf, f, 0.62)
        f = Image.composite(f, Image.blend(darkf, f, 0.45), vign)
        out.append(f)
    _bg_cache[pi] = out
    return out


# ---------------------------------------------------------------- mapa (ilustración)
LAND = [(0.02, 0.06), (0.30, 0.03), (0.50, 0.08), (0.64, 0.06), (0.72, 0.12), (0.76, 0.24), (0.80, 0.38),
        (0.84, 0.52), (0.86, 0.64), (0.84, 0.76), (0.78, 0.84), (0.70, 0.86), (0.64, 0.80), (0.58, 0.70),
        (0.52, 0.56), (0.48, 0.42), (0.44, 0.30), (0.40, 0.22), (0.30, 0.20), (0.18, 0.20), (0.06, 0.18), (0.0, 0.14)]
REGIONS = {
    "PORT GELLHORN": (0.17, 0.13), "MOUNT KALAGA": (0.58, 0.19), "AMBROSIA": (0.66, 0.42),
    "GRASSRIVERS": (0.64, 0.66), "VICE CITY": (0.82, 0.68), "LEONIDA KEYS": (0.52, 0.93),
}
MAP_W, MAP_H, MAP_X, MAP_Y = 900, 760, 940, 120


def map_base(pi):
    key = ("map", pi)
    if key in _sprites:
        return _sprites[key]
    pal = PALETTES[pi]
    im = Image.new("RGBA", (MAP_W, MAP_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    pts = [(x * MAP_W, y * MAP_H) for x, y in LAND]
    keys = [(0.74, 0.89), (0.68, 0.92), (0.61, 0.94), (0.54, 0.95), (0.47, 0.955), (0.40, 0.95)]
    glow = Image.new("RGBA", im.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.polygon(pts, outline=pal["b"] + (255,), width=10)
    for kx, ky in keys:
        gd.ellipse([kx * MAP_W - 26, ky * MAP_H - 10, kx * MAP_W + 26, ky * MAP_H + 10], outline=pal["b"] + (255,), width=8)
    glow = glow.filter(ImageFilter.GaussianBlur(10))
    im = Image.alpha_composite(im, glow)
    d = ImageDraw.Draw(im)
    d.polygon(pts, fill=(18, 10, 44, 235), outline=pal["b"] + (255,), width=4)
    for kx, ky in keys:
        d.ellipse([kx * MAP_W - 24, ky * MAP_H - 9, kx * MAP_W + 24, ky * MAP_H + 9], fill=(18, 10, 44, 235), outline=pal["b"] + (255,), width=3)
    # retícula sutil
    for gx in range(0, MAP_W, 70):
        d.line([(gx, 0), (gx, MAP_H)], fill=(255, 255, 255, 14))
    for gy in range(0, MAP_H, 70):
        d.line([(0, gy), (MAP_W, gy)], fill=(255, 255, 255, 14))
    _sprites[key] = im
    return im


# ---------------------------------------------------------------- iconos
def draw_icon(img, kind, cx, cy, r, pal, a=1.0):
    col = {"x": (255, 70, 80), "check": (60, 230, 120), "warn": (255, 200, 40), "tip": pal["b"], "heart": pal["a"]}[kind]
    key = ("icon", kind, r, col)
    if key not in _sprites:
        s = Image.new("RGBA", (r * 2 + 60, r * 2 + 60), (0, 0, 0, 0))
        d = ImageDraw.Draw(s)
        c = r + 30
        g = Image.new("RGBA", s.size, (0, 0, 0, 0))
        ImageDraw.Draw(g).ellipse([30, 30, 30 + 2 * r, 30 + 2 * r], fill=col + (200,))
        s = Image.alpha_composite(s, g.filter(ImageFilter.GaussianBlur(18)))
        d = ImageDraw.Draw(s)
        d.ellipse([30, 30, 30 + 2 * r, 30 + 2 * r], fill=col + (255,))
        k = r * 0.45
        if kind == "x":
            d.line([(c - k, c - k), (c + k, c + k)], fill=WHITE, width=int(r * 0.22))
            d.line([(c - k, c + k), (c + k, c - k)], fill=WHITE, width=int(r * 0.22))
        elif kind == "check":
            d.line([(c - k, c), (c - k * 0.2, c + k * 0.75), (c + k, c - k * 0.7)], fill=WHITE, width=int(r * 0.22), joint="curve")
        elif kind == "warn":
            d.polygon([(c, c - k * 1.1), (c + k * 1.15, c + k * 0.9), (c - k * 1.15, c + k * 0.9)], fill=DARK)
            f = font("anton", int(r * 0.9))
            d.text((c, c + k * 0.1), "!", font=f, fill=col, anchor="mm")
        elif kind == "tip":
            f = font("anton", int(r * 1.2))
            d.text((c, c), "!", font=f, fill=DARK, anchor="mm")
        elif kind == "heart":
            d.ellipse([c - k, c - k * 0.8, c, c + k * 0.2], fill=WHITE)
            d.ellipse([c, c - k * 0.8, c + k, c + k * 0.2], fill=WHITE)
            d.polygon([(c - k * 0.98, c - k * 0.2), (c + k * 0.98, c - k * 0.2), (c, c + k)], fill=WHITE)
        _sprites[key] = s
    sp = _sprites[key]
    paste(img, sp, cx, cy, a, scale=0.6 + 0.4 * ease_back(a))


# ---------------------------------------------------------------- escenas
def appear(u, ta, dur=0.4):
    return ease_out((u - ta) / dur)


def reveal_times(n, d, start=0.35, end_frac=0.78):
    if n <= 1:
        return [start]
    span = max(0.5, d * end_frac - start)
    return [start + i * span / (n - 1) for i in range(n)] if n > 1 else [start]


def sc_hook(img, s, u, d, pal):
    p = ease_back(u / 0.5)
    big = text_sprite(s["big"], "anton", 260, fill=WHITE, stroke=8, stroke_fill=DARK, glow=pal["a"], maxw=1700)
    scale = 1.6 - 0.6 * clamp(p, 0, 1.2)
    glitch = (u < 0.45) or (int(u * FPS) % 70 in (0, 1, 2))
    cy = 430
    if glitch:
        off = random.randint(6, 16)
        paste(img, tinted(big, pal["b"]), W // 2 - off, cy, 0.8, scale=scale)
        paste(img, tinted(big, pal["a"]), W // 2 + off, cy + 3, 0.8, scale=scale)
    paste(img, big, W // 2, cy, clamp(u / 0.2), scale=scale)
    a2 = appear(u, 0.45)
    sm = text_sprite(s["small"], "mont", 64, 900, fill=DARK, maxw=1500)
    pw = sm.width + 70
    paste(img, panel(pw, sm.height + 36, fill=pal["c"] + (255,), radius=10), W // 2, 680 + (1 - a2) * 40, a2)
    paste(img, sm, W // 2, 680 + (1 - a2) * 40, a2)


def sc_stat(img, s, u, d, pal):
    val = s["value"]
    num = val.replace(",", ".")
    try:
        target = float(num)
        dec = len(num.split(".")[1]) if "." in num else 0
        p = ease_out(u / 1.1)
        cur = target * p
        txt = f"{cur:.{dec}f}".replace(".", ",") if dec else str(int(round(cur)))
    except ValueError:
        txt = val
    txt = s.get("prefix", "") + txt + s.get("suffix", "")
    sp = text_sprite(txt, "anton", 300, fill=WHITE, stroke=8, stroke_fill=DARK, glow=pal["a"])
    pulse = 1 + 0.03 * math.sin(u * 3) if u > 1.1 else 0.9 + 0.1 * ease_back(u / 0.5)
    paste(img, sp, W // 2, 420, clamp(u / 0.25), scale=pulse)
    a2 = appear(u, 0.6)
    lab = text_sprite(s["label"].upper(), "mont", 52, 800, fill=WHITE, maxw=1500)
    paste(img, panel(lab.width + 60, lab.height + 30, fill=(10, 6, 24, 210), border=pal["b"] + (255,)), W // 2, 690, a2)
    paste(img, lab, W // 2, 690, a2)


def sc_compare(img, s, u, d, pal):
    L, R = s["left"], s["right"]
    n = max(len(L["items"]), len(R["items"]))
    pw, ph = 760, 200 + 100 * n
    y0 = 470 - ph // 2 + 20
    for side, data, cx, col, delay in [(0, L, 500, pal["a"], 0.0), (1, R, 1420, pal["b"], 0.25)]:
        a = appear(u, delay)
        dx = (1 - a) * (-120 if side == 0 else 120)
        paste(img, panel(pw, ph, fill=(10, 6, 26, 215), border=col + (255,), bw=4), cx + dx, y0 + ph // 2, a)
        hd = text_sprite(data["name"], "anton", 92, fill=col, maxw=pw - 60)
        paste(img, hd, cx + dx, y0 + 85, a)
        times = reveal_times(len(data["items"]), d, 0.6 + delay, 0.7)
        for i, it in enumerate(data["items"]):
            ai = appear(u, times[i])
            sp = text_sprite(it, "mont", 50, 700, fill=WHITE, maxw=pw - 70)
            paste(img, sp, cx + dx, y0 + 195 + i * 100 + (1 - ai) * 20, ai * a)
    av = ease_back((u - 0.4) / 0.5)
    if av > 0:
        vs = text_sprite("VS", "anton", 90, fill=DARK)
        sz = 150
        key = ("vsc", sz, pal["c"])
        if key not in _sprites:
            c = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
            ImageDraw.Draw(c).ellipse([0, 0, sz - 1, sz - 1], fill=pal["c"] + (255,))
            _sprites[key] = c
        sc = clamp(av, 0, 1.3) * (1 + 0.04 * math.sin(u * 5))
        paste(img, _sprites[key], W // 2, y0 + ph // 2, 1, scale=max(0.05, sc))
        paste(img, vs, W // 2, y0 + ph // 2, 1, scale=max(0.05, sc))


def _title(img, s, u, pal, y=195):
    if not s.get("title"):
        return
    a = appear(u, 0)
    t = text_sprite(s["title"].upper(), "anton", 96, fill=WHITE, stroke=3, stroke_fill=DARK, maxw=1600)
    paste(img, t, 160 + (1 - a) * -60, y, a, anchor="lm")
    bar = panel(min(t.width, 300), 10, fill=pal["a"] + (255,), radius=5)
    paste(img, bar, 166, y + t.height // 2 + 4, a, anchor="lm")


def sc_list(img, s, u, d, pal, numbered=False):
    _title(img, s, u, pal)
    items = s["items"]
    n = len(items)
    times = reveal_times(n, d)
    step = 130 if n <= 4 else 108
    y0 = 370 if n <= 3 else 345
    start = s.get("start", 1)
    for i, it in enumerate(items):
        a = appear(u, times[i], 0.45)
        if a <= 0:
            continue
        yy = y0 + i * step
        size = 54 if len(it) < 40 else 44
        sp = text_sprite(it, "mont", size, 700, fill=WHITE, maxw=1400)
        pw = sp.width + 170
        x = 160 + (1 - a) * -80
        hl = (i == max([k for k, t_ in enumerate(times) if u >= t_] or [0]))
        border = (pal["b"] if hl else (90, 80, 130)) + (255,)
        paste(img, panel(pw, 96, fill=(10, 6, 26, 215), border=border, bw=3), x, yy, a, anchor="lm")
        if numbered:
            key = ("num", start + i, pal["a"])
            if key not in _sprites:
                c = Image.new("RGBA", (72, 72), (0, 0, 0, 0))
                cd = ImageDraw.Draw(c)
                cd.ellipse([0, 0, 71, 71], fill=pal["a"] + (255,))
                cd.text((36, 37), str(start + i), font=font("anton", 46), fill=WHITE, anchor="mm")
                _sprites[key] = c
            paste(img, _sprites[key], x + 60, yy, a)
        else:
            paste(img, panel(28, 28, fill=pal["a"] + (255,), radius=4), x + 58, yy, a)
        paste(img, sp, x + 120, yy, a, anchor="lm")


def sc_faq(img, s, u, d, pal):
    items = s["items"]
    times = reveal_times(len(items), d, 0.3, 0.85)
    for i, (q, ans) in enumerate(items):
        a = appear(u, times[i], 0.4)
        if a <= 0:
            continue
        yy = 195 + i * 132
        x = 120 + (1 - a) * -80
        paste(img, panel(1680, 110, fill=(10, 6, 26, 220), border=(pal["b"] if u >= times[i] and (i == len(items) - 1 or u < times[i + 1]) else (80, 70, 120)) + (255,)), x, yy, a, anchor="lm")
        qs = text_sprite(q, "mont", 46, 700, fill=WHITE, maxw=820)
        paste(img, qs, x + 40, yy, a, anchor="lm")
        a2 = appear(u, times[i] + 0.35, 0.35)
        as_ = text_sprite(ans, "mont", 50, 900, fill=pal["c"], maxw=780)
        paste(img, as_, x + 1640, yy, a2, anchor="rm")


def sc_timeline(img, s, u, d, pal):
    _title(img, s, u, pal)
    ev = [e for e in s["events"] if e[0] or e[1]]
    n = len(ev)
    x0, x1, yl = 230, 1690, 540
    grow = ease_out(u / max(1.0, d * 0.75))
    d_ = ImageDraw.Draw(img)
    d_.line([(x0, yl), (x0 + (x1 - x0) * grow, yl)], fill=pal["b"], width=8)
    xs = [x0 + (x1 - x0) * (i + 0.5) / n for i in range(n)]
    for i, (yr, lab) in enumerate(ev):
        frac = (xs[i] - x0) / (x1 - x0)
        if grow < frac:
            continue
        ta = frac * max(1.0, d * 0.75) * 0.6
        a = appear(u, ta, 0.4)
        r = 26
        d_.ellipse([xs[i] - r, yl - r, xs[i] + r, yl + r], fill=pal["a"], outline=WHITE, width=5)
        ys = text_sprite(yr, "anton", 88 if len(yr) <= 5 else 64, fill=WHITE, stroke=3, stroke_fill=DARK, maxw=440)
        paste(img, ys, xs[i], yl - 110 + (1 - a) * 30, a)
        ls = text_sprite(lab, "mont", 44, 800, fill=pal["c"], maxw=440)
        paste(img, panel(ls.width + 40, ls.height + 26), xs[i], yl + 105, a)
        paste(img, ls, xs[i], yl + 105 + (1 - a) * 20, a)


def sc_map(img, s, u, d, pal, pi):
    a = appear(u, 0, 0.5)
    paste(img, map_base(pi), MAP_X + MAP_W // 2 + (1 - a) * 80, MAP_Y + MAP_H // 2, a)
    hl = s["highlight"]
    times = reveal_times(len(hl), d, 0.3, 0.8)
    current = None
    for name, (rx, ry) in REGIONS.items():
        px, py = MAP_X + rx * MAP_W, MAP_Y + ry * MAP_H
        if name in hl:
            idx = hl.index(name)
            ai = appear(u, times[idx], 0.4)
            if ai > 0:
                current = name if u >= times[idx] else current
                pulse = 1 + 0.18 * math.sin(u * 4 + idx)
                key = ("rglow", pal["a"])
                if key not in _sprites:
                    g = Image.new("RGBA", (220, 220), (0, 0, 0, 0))
                    ImageDraw.Draw(g).ellipse([50, 50, 170, 170], fill=pal["a"] + (210,))
                    _sprites[key] = g.filter(ImageFilter.GaussianBlur(22))
                paste(img, _sprites[key], px, py, ai, scale=pulse)
                dd = ImageDraw.Draw(img)
                dd.ellipse([px - 13, py - 13, px + 13, py + 13], fill=WHITE, outline=pal["a"], width=4)
                lab = text_sprite(name, "mont", 30, 900, fill=WHITE, stroke=3, stroke_fill=DARK)
                paste(img, lab, px, py + (-42 if name == "VICE CITY" else 42), ai)
                continue
        dd = ImageDraw.Draw(img)
        dd.ellipse([px - 7, py - 7, px + 7, py + 7], fill=(120, 110, 160))
    if current:
        k = hl.index(current)
        a2 = appear(u, times[k], 0.4)
        nm = text_sprite(current, "anton", 120, fill=WHITE, stroke=3, stroke_fill=DARK, glow=pal["a"], maxw=760)
        paste(img, nm, 120, 400 + (1 - a2) * 30, a2, anchor="lm")
        tag = text_sprite(f"REGIÓN {k + 1} DE {len(hl)}" if len(hl) > 1 else "REGIÓN DE LEONIDA", "mont", 40, 800, fill=pal["c"])
        paste(img, tag, 130, 300, a2, anchor="lm")
    note = text_sprite("ILUSTRACIÓN NO OFICIAL · POSICIONES ORIENTATIVAS", "mont", 26, 700, fill=(200, 190, 230))
    paste(img, note, 130, 520, a, anchor="lm")


def sc_card(img, s, u, d, pal):
    a = appear(u, 0, 0.45)
    pw, ph = 1500, 470
    cy = 470 + (1 - a) * 40
    paste(img, panel(pw, ph, fill=(10, 6, 26, 225), border=pal["a"] + (255,), bw=4), W // 2, cy, a)
    draw_icon(img, s["icon"], W // 2 - pw // 2 + 190, int(cy), 100, pal, appear(u, 0.15, 0.5))
    tx = W // 2 - pw // 2 + 360
    t = text_sprite(s["title"].upper(), "anton", 82, fill=WHITE, maxw=pw - 420)
    paste(img, t, tx, cy - 95, a, anchor="lm")
    f = font("mont", 46, 600)
    lines = wrap(s["text"], f, pw - 420)
    a2 = appear(u, 0.5, 0.5)
    for i, ln in enumerate(lines[:4]):
        sp = text_sprite(ln, "mont", 46, 600, fill=(225, 220, 245))
        paste(img, sp, tx, cy + 10 + i * 62, a2, anchor="lm")


def sc_profile(img, s, u, d, pal):
    a = appear(u, 0, 0.5)
    cx, cy = 480, 480
    dd = ImageDraw.Draw(img)
    rot = u * 0.6
    for k, (rad, col, wd) in enumerate([(270, pal["a"], 8), (235, pal["b"], 4)]):
        rr = rad * (0.7 + 0.3 * a)
        ang = rot * (1 if k == 0 else -1.3) + math.pi / 4
        pts = [(cx + rr * math.cos(ang + i * math.pi / 2), cy + rr * math.sin(ang + i * math.pi / 2)) for i in range(4)]
        dd.line(pts + [pts[0]], fill=col, width=wd, joint="curve")
    initials = "".join(w_[0] for w_ in s["name"].split()[:2])
    ini = text_sprite(initials, "anton", 210, fill=WHITE, glow=pal["a"])
    paste(img, ini, cx, cy, a, scale=0.8 + 0.2 * ease_back(u / 0.6))
    nm = text_sprite(s["name"], "anton", 120, fill=WHITE, stroke=3, stroke_fill=DARK, maxw=1000)
    paste(img, nm, 860 + (1 - a) * 60, 230, a, anchor="lm")
    paste(img, panel(260, 10, fill=pal["a"] + (255,), radius=5), 866, 310, a, anchor="lm")
    times = reveal_times(len(s["facts"]), d, 0.6, 0.75)
    for i, fct in enumerate(s["facts"]):
        ai = appear(u, times[i], 0.4)
        yy = 400 + i * 100
        sp = text_sprite(fct, "mont", 48, 700, fill=WHITE, maxw=880)
        paste(img, panel(26, 26, fill=pal["b"] + (255,), radius=4), 880 + (1 - ai) * 40, yy, ai)
        paste(img, sp, 920 + (1 - ai) * 40, yy, ai, anchor="lm")


def sc_outro(img, s, u, d, pal):
    a = appear(u, 0, 0.5)
    pulse = 1 + 0.05 * math.sin(u * 6)
    key = ("subbtn",)
    if key not in _sprites:
        b = Image.new("RGBA", (700, 150), (0, 0, 0, 0))
        bd = ImageDraw.Draw(b)
        bd.rounded_rectangle([0, 0, 699, 149], radius=24, fill=(230, 20, 40, 255))
        bd.text((350, 78), "SUSCRÍBETE", font=font("anton", 92), fill=WHITE, anchor="mm")
        _sprites[key] = b
    paste(img, _sprites[key], W // 2, 300, a, scale=pulse * (0.7 + 0.3 * ease_back(u / 0.5)))
    bell_a = appear(u, 0.6)
    dd = ImageDraw.Draw(img)
    if bell_a > 0:
        bx, by = W // 2 + 430, 300
        sw = math.sin(u * 10) * 0.25 if u < 2.5 else 0
        pts = []
        for t_ in np.linspace(0, math.pi, 12):
            pts.append((bx + 46 * math.cos(t_ + sw), by - 10 - 50 * math.sin(t_)))
        pts += [(bx - 60, by + 40), (bx + 60, by + 40)]
        dd.polygon([pts[0]] + pts[1:12] + [(bx - 60, by + 40), (bx + 60, by + 40)], fill=pal["c"])
        dd.ellipse([bx - 14, by + 38, bx + 14, by + 62], fill=pal["c"])
    a2 = appear(u, 0.9)
    lab = text_sprite("SIGUIENTE VIDEO", "mont", 40, 900, fill=pal["c"])
    paste(img, lab, W // 2, 500, a2)
    nx = text_sprite(s["next"], "anton", 78, fill=WHITE, maxw=1500)
    paste(img, panel(nx.width + 90, nx.height + 50, fill=(10, 6, 26, 225), border=pal["b"] + (255,), bw=4), W // 2, 600 + (1 - a2) * 30, a2)
    paste(img, nx, W // 2, 600 + (1 - a2) * 30, a2)
    dsc = text_sprite(DISCLAIMER, "mont", 28, 600, fill=(210, 200, 235))
    paste(img, dsc, W // 2, 780, a2)


def draw_scene(img, s, u, d, pal, pi):
    t = s["t"]
    if t == "hook":
        sc_hook(img, s, u, d, pal)
    elif t == "stat":
        sc_stat(img, s, u, d, pal)
    elif t == "compare":
        sc_compare(img, s, u, d, pal)
    elif t == "bullets":
        sc_list(img, s, u, d, pal, False)
    elif t == "steps":
        sc_list(img, s, u, d, pal, True)
    elif t == "faq":
        sc_faq(img, s, u, d, pal)
    elif t == "timeline":
        sc_timeline(img, s, u, d, pal)
    elif t == "map":
        sc_map(img, s, u, d, pal, pi)
    elif t == "card":
        sc_card(img, s, u, d, pal)
    elif t == "profile":
        sc_profile(img, s, u, d, pal)
    elif t == "outro":
        sc_outro(img, s, u, d, pal)


# ---------------------------------------------------------------- HUD / subtítulos
def hud(img, pal, t, T, chapter):
    logo = text_sprite(CHANNEL, "anton", 44, fill=WHITE)
    key = ("logo", CHANNEL, pal["a"])
    if key not in _sprites:
        w_ = logo.width + 50
        p = Image.new("RGBA", (w_ + 20, 70), (0, 0, 0, 0))
        ImageDraw.Draw(p).polygon([(16, 0), (w_ + 20, 0), (w_ + 4, 69), (0, 69)], fill=pal["a"] + (255,))
        p.paste(logo, ((w_ + 20 - logo.width) // 2, (70 - logo.height) // 2), logo)
        _sprites[key] = p
    paste(img, _sprites[key], 50, 40, 1, anchor="lt")
    if chapter:
        ch = text_sprite(chapter.upper(), "mont", 30, 800, fill=WHITE)
        paste(img, panel(ch.width + 40, 56, fill=(10, 6, 26, 190), border=pal["b"] + (255,), bw=2, radius=28), W - 50, 75, 1, anchor="rm")
        paste(img, ch, W - 70, 75, 1, anchor="rm")
    d = ImageDraw.Draw(img)
    d.rectangle([0, H - 8, W, H], fill=(30, 20, 50))
    d.rectangle([0, H - 8, int(W * t / T), H], fill=pal["a"])


def caption(img, text):
    if not text:
        return
    sp = text_sprite(text, "mont", 46, 700, fill=WHITE, stroke=0)
    paste(img, panel(sp.width + 50, sp.height + 26, fill=(0, 0, 0, 175), radius=14), W // 2, 975, 1)
    paste(img, sp, W // 2, 975, 1)


def chunk_caption(text, maxc=44):
    words, out, cur = text.split(), [], ""
    for w_ in words:
        t = (cur + " " + w_).strip()
        if len(t) > maxc and cur:
            out.append(cur)
            cur = w_
        else:
            cur = t
        if cur.endswith((".", "?", "!", ":")) and len(cur) > 18:
            out.append(cur)
            cur = ""
    if cur:
        out.append(cur)
    return out


# ---------------------------------------------------------------- pipeline
LEAD, TAIL = 0.3, 0.45


def build_timeline(ep):
    cache = os.path.join(CACHE, "tts")
    segs, t = [], 0.0
    for s in ep["scenes"]:
        audio = tts.say(s["say"], cache)
        dur = len(audio) / tts.SR
        lead = 0.12 if s["t"] == "hook" else LEAD
        total = lead + dur + TAIL + (0.6 if s["t"] == "outro" else 0)
        chunks = chunk_caption(s["say"])
        lens = [len(c) + 6 for c in chunks]
        acc, caps = 0, []
        for c, l in zip(chunks, lens):
            c0 = t + lead + dur * acc / sum(lens)
            acc += l
            c1 = t + lead + dur * acc / sum(lens)
            caps.append((c0, c1, c))
        segs.append(dict(scene=s, start=t, dur=total, audio=audio, speech_at=t + lead, caps=caps))
        t += total
    return segs, t


def fmt_ts(x, srt=True):
    h, m = int(x // 3600), int(x % 3600 // 60)
    s = x % 60
    if srt:
        return f"{h:02d}:{m:02d}:{int(s):02d},{int((s - int(s)) * 1000):03d}"
    return f"{m}:{int(s):02d}" if h == 0 else f"{h}:{m:02d}:{int(s):02d}"


def chapters(segs, total):
    ch = []
    for sg in segs:
        name = sg["scene"].get("chapter")
        if name and (not ch or ch[-1][1] != name):
            ch.append([sg["start"], name])
    # YouTube exige: empieza en 0:00, mínimo 3 capítulos y cada uno >= 10 s.
    merged = []
    for st, nm in ch:
        if merged and int(st) - int(merged[-1][0]) < 10:
            continue  # demasiado corto: se queda dentro del capítulo anterior
        merged.append([st, nm])
    if merged:
        merged[0][0] = 0
    if len(merged) >= 2 and int(total) - int(merged[-1][0]) < 10:
        merged.pop()
    return merged if len(merged) >= 3 else []


def write_audio(ep_dir, segs, T, style):
    sr_out = music.SR
    voice = np.zeros(int(T * tts.SR) + tts.SR, np.float32)
    for sg in segs:
        i0 = int(sg["speech_at"] * tts.SR)
        voice[i0:i0 + len(sg["audio"])] += sg["audio"]
    vpath = os.path.join(ep_dir, "_voz.wav")
    sf.write(vpath, voice, tts.SR)
    mus = music.track(T + 1, style)
    sfx = np.zeros_like(mus)
    wh, pp = music.whoosh(style), music.pop()
    for k, sg in enumerate(segs):
        i0 = max(0, int((sg["start"] - 0.12) * sr_out))
        snd = wh if k % 2 == 0 else wh[::-1] * 0.7
        e = min(len(sfx), i0 + len(snd))
        sfx[i0:e] += snd[: e - i0] * 0.55
    mpath, spath = os.path.join(ep_dir, "_musica.wav"), os.path.join(ep_dir, "_sfx.wav")
    sf.write(mpath, mus, sr_out)
    sf.write(spath, sfx, sr_out)
    return vpath, mpath, spath


def render_episode(idx):
    ep = EPISODES[idx]
    pi = idx % len(PALETTES)
    pal = PALETTES[pi]
    style = idx % len(music.STYLES)
    name = f"{ep['id']}-{ep['slug']}"
    ep_dir = os.path.join(OUT, name)
    os.makedirs(ep_dir, exist_ok=True)
    segs, T = build_timeline(ep)
    T += 0.4
    vpath, mpath, spath = write_audio(ep_dir, segs, T, style)
    bg = build_bg(pi)
    nframes = int(T * FPS)
    tmp_video = os.path.join(ep_dir, "_video.mp4")
    enc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                            "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                            "-pix_fmt", "yuv420p", "-threads", "2", tmp_video], stdin=subprocess.PIPE)
    random.seed(idx)
    si = 0
    allcaps = [c for sg in segs for c in sg["caps"]]
    ci = 0
    chapter = None
    for fi in range(nframes):
        t = fi / FPS
        while si + 1 < len(segs) and t >= segs[si + 1]["start"]:
            si += 1
            _sprites_trim()
        sg = segs[si]
        u = t - sg["start"]
        d = sg["dur"]
        img = bg[fi % BG_FRAMES].copy()
        draw_scene(img, sg["scene"], u, d, pal, pi)
        # fundido de salida de escena
        fade = clamp((d - u) / 0.22) if si + 1 < len(segs) else clamp((T - t) / 0.6)
        if fade < 1:
            img = Image.blend(bg[fi % BG_FRAMES], img, fade)
        if sg["scene"].get("chapter"):
            chapter = sg["scene"]["chapter"]
        hud(img, pal, t, T, chapter)
        while ci + 1 < len(allcaps) and t >= allcaps[ci + 1][0]:
            ci += 1
        c0, c1, ctext = allcaps[ci]
        if c0 <= t <= c1 + 0.25:
            caption(img, ctext)
        enc.stdin.write(img.tobytes())
    enc.stdin.close()
    enc.wait()
    final = os.path.join(ep_dir, f"{name}.mp4")
    fc = ("[1:a]aresample=44100,pan=stereo|c0=c0|c1=c0,asplit=2[v1][v2];"
          "[2:a]pan=stereo|c0=c0|c1=c0,volume=0.30[m];"
          "[m][v1]sidechaincompress=threshold=0.02:ratio=6:attack=30:release=500[md];"
          "[3:a]pan=stereo|c0=c0|c1=c0[s];"
          "[v2][md][s]amix=inputs=3:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", tmp_video, "-i", vpath, "-i", mpath, "-i", spath,
                    "-filter_complex", fc, "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-t", f"{T:.2f}", "-movflags", "+faststart", final], check=True)
    for p in (tmp_video, vpath, mpath, spath):
        os.remove(p)
    # subtítulos
    with open(os.path.join(ep_dir, "subtitulos.srt"), "w", encoding="utf-8") as f:
        for n, (c0, c1, txt) in enumerate(allcaps, 1):
            f.write(f"{n}\n{fmt_ts(c0)} --> {fmt_ts(c1 + 0.2)}\n{txt}\n\n")
    thumbnail(ep, pi, os.path.join(ep_dir, "miniatura.png"))
    write_meta(ep, segs, T, ep_dir)
    _sprites.clear()
    return name, T


def _sprites_trim():
    if len(_sprites) > 600:
        keep = {k: v for k, v in _sprites.items() if isinstance(k, tuple) and k and k[0] in ("map", "icon", "logo", "subbtn", "rglow")}
        _sprites.clear()
        _sprites.update(keep)


# ---------------------------------------------------------------- miniatura y metadatos
def thumbnail(ep, pi, path):
    pal = PALETTES[pi]
    th = ep["thumb"]
    bg = build_bg(pi)[0].copy()
    img = bg
    d = ImageDraw.Draw(img, "RGBA")
    d.polygon([(0, 0), (900, 0), (640, H), (0, H)], fill=(8, 4, 20, 150))
    d.polygon([(1180, 0), (1260, 0), (1000, H), (920, H)], fill=pal["a"] + (220,))
    top = text_sprite(th["top"], "mont", 84, 900, fill=DARK, maxw=1500)
    paste(img, panel(top.width + 70, top.height + 40, fill=pal["c"] + (255,), radius=12), 90, 190, 1, anchor="lm")
    paste(img, top, 125, 190, 1, anchor="lm")
    big = text_sprite(th["big"], "anton", 330, fill=WHITE, stroke=14, stroke_fill=DARK, glow=pal["a"], maxw=1720)
    paste(img, big, 70, 520, 1, anchor="lm")
    sub = text_sprite(th["sub"], "anton", 110, fill=pal["b"], stroke=8, stroke_fill=DARK, maxw=1650)
    paste(img, sub, 90, 820, 1, anchor="lm")
    # insignia
    r = 140
    b = Image.new("RGBA", (2 * r + 60, 2 * r + 60), (0, 0, 0, 0))
    bd = ImageDraw.Draw(b)
    bd.ellipse([30, 30, 30 + 2 * r, 30 + 2 * r], fill=pal["a"] + (255,), outline=WHITE, width=10)
    bfont = font("anton", 150 if len(th["badge"]) <= 2 else 110)
    try:
        bd.text((r + 30, r + 34), th["badge"], font=bfont, fill=WHITE, anchor="mm")
    except Exception:
        pass
    b = b.rotate(-10, resample=Image.BICUBIC)
    paste(img, b, W - 230, 220, 1)
    img = img.resize((1280, 720), Image.LANCZOS)
    img.save(path, optimize=True)


def write_meta(ep, segs, T, ep_dir):
    chs = chapters(segs, T)
    lines = [ep["blurb"], ""]
    if chs:
        lines.append("⏱️ Capítulos")
        lines += [f"{fmt_ts(st, False)} {nm}" for st, nm in chs]
        lines.append("")
    lines += [
        "🔔 Suscríbete y activa la campana: guías de GTA 6 todos los días, sin spoilers en títulos ni miniaturas.",
        "",
        "ℹ️ Datos verificados a 16/11/2026 con fuentes oficiales de Rockstar Games y medios especializados. "
        "Si algo cambia, lo actualizaremos en el comentario fijado.",
        "",
        "Canal de fans no oficial. Sin afiliación con Rockstar Games ni Take-Two Interactive. "
        "Grand Theft Auto, GTA y sus logotipos son marcas de Take-Two Interactive. "
        "Gráficos y música originales. Narración con voz sintética.",
        "",
        "#GTA6 #GTAVI #GrandTheftAuto6",
    ]
    desc = "\n".join(lines)
    meta = {"titulo": ep["title"], "descripcion": desc, "etiquetas": ep["tags"], "duracion_seg": round(T, 1),
            "idioma": "es", "categoria": "Videojuegos (20)", "contenido_para_ninos": False}
    with open(os.path.join(ep_dir, "metadata.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    with open(os.path.join(ep_dir, "SUBIR.txt"), "w", encoding="utf-8") as f:
        f.write(f"TÍTULO:\n{ep['title']}\n\nDESCRIPCIÓN:\n{desc}\n\nETIQUETAS:\n{', '.join(ep['tags'])}\n\n"
                f"DURACIÓN: {fmt_ts(T, False)}\nMINIATURA: miniatura.png\nSUBTÍTULOS: subtitulos.srt (español)\n")


def main():
    ids = sys.argv[1:]
    idxs = [i for i, e in enumerate(EPISODES) if not ids or e["id"] in ids]
    # 1) voz (secuencial: el modelo ya usa todos los núcleos)
    for i in idxs:
        for s in EPISODES[i]["scenes"]:
            tts.say(s["say"], os.path.join(CACHE, "tts"))
        print("voz lista", EPISODES[i]["id"], flush=True)
    # 2) render en paralelo
    workers = int(os.environ.get("WORKERS", "3"))
    with Pool(workers) as p:
        for name, T in p.imap_unordered(render_episode, idxs):
            print(f"OK {name} {T:.1f}s", flush=True)


if __name__ == "__main__":
    main()
