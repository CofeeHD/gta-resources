# -*- coding: utf-8 -*-
"""Música synthwave ORIGINAL generada por código (libre de derechos) + efectos."""
import numpy as np

SR = 44100

# Progresiones (semitonos relativos a la tónica) y tempos para dar variedad.
STYLES = [
    {"bpm": 96, "root": 45, "prog": [0, -4, 3, -2]},     # Am F C G
    {"bpm": 104, "root": 40, "prog": [0, 3, -2, -4]},    # Em G D C
    {"bpm": 92, "root": 43, "prog": [0, -4, -7, -5]},    # Gm Eb C D
    {"bpm": 100, "root": 38, "prog": [0, 5, 3, -2]},     # Dm Gm F C
]


def _midi(n):
    return 440.0 * 2 ** ((n - 69) / 12)


def _saw(f, t):
    return 2 * ((t * f) % 1.0) - 1


def _lp(x, a):
    """Filtro paso bajo de un polo (vectorizado por bloques con scipy-free IIR)."""
    y = np.empty_like(x)
    acc = 0.0
    # versión rápida con numpy: usa lfilter si está disponible
    try:
        from scipy.signal import lfilter
        return lfilter([a], [1, a - 1], x).astype(np.float32)
    except Exception:
        for i in range(len(x)):
            acc += a * (x[i] - acc)
            y[i] = acc
        return y


def loop(style_idx, seed=0):
    st = STYLES[style_idx % len(STYLES)]
    rng = np.random.default_rng(seed)
    beat = 60.0 / st["bpm"]
    bar = beat * 4
    n_bars = 8
    total = int(SR * bar * n_bars)
    t = np.arange(total) / SR
    out = np.zeros(total, np.float32)
    root = st["root"]
    for b in range(n_bars):
        deg = st["prog"][b % 4]
        s0, s1 = int(b * bar * SR), int((b + 1) * bar * SR)
        tt = t[s0:s1] - t[s0]
        # pad: acorde menor/mayor simple con sierras desafinadas
        third = 3 if deg in (0, 5) or (deg == -7) else 4
        chord = [root + 12 + deg, root + 12 + deg + third, root + 12 + deg + 7, root + 24 + deg]
        pad = np.zeros_like(tt)
        for n in chord:
            f = _midi(n)
            pad += _saw(f * 1.003, tt) + _saw(f * 0.997, tt)
        env = np.minimum(1, tt / 0.6) * np.minimum(1, (bar - tt) / 0.3)
        out[s0:s1] += 0.035 * pad * env
        # bajo en corcheas
        fb = _midi(root + deg)
        step = beat / 2
        for k in range(8):
            a0 = s0 + int(k * step * SR)
            a1 = min(s1, a0 + int(step * 0.9 * SR))
            tk = np.arange(a1 - a0) / SR
            out[a0:a1] += 0.16 * _saw(fb * (2 if k % 4 == 3 else 1), tk) * np.exp(-tk * 6)
        # arpegio suave
        for k in range(16):
            a0 = s0 + int(k * beat / 4 * SR)
            a1 = min(s1, a0 + int(beat / 4 * SR))
            tk = np.arange(a1 - a0) / SR
            n = chord[[0, 1, 2, 3, 2, 1, 2, 3][k % 8]] + 12
            out[a0:a1] += 0.03 * np.sin(2 * np.pi * _midi(n) * tk) * np.exp(-tk * 10)
    out = _lp(out, 0.18)
    # batería
    for q in range(n_bars * 4):
        s = int(q * beat * SR)
        tk = np.arange(int(0.35 * SR)) / SR
        kick = np.sin(2 * np.pi * (50 + 90 * np.exp(-tk * 30)) * tk) * np.exp(-tk * 9)
        e = min(total, s + len(tk))
        out[s:e] += 0.5 * kick[: e - s]
        if q % 2 == 1:  # caja
            tn = np.arange(int(0.25 * SR)) / SR
            sn = rng.standard_normal(len(tn)) * np.exp(-tn * 18) * 0.22 + np.sin(2 * np.pi * 190 * tn) * np.exp(-tn * 25) * 0.2
            e = min(total, s + len(tn))
            out[s:e] += sn[: e - s]
        # charles a contratiempo
        hs = s + int(beat / 2 * SR)
        th = np.arange(int(0.05 * SR)) / SR
        hh = np.diff(rng.standard_normal(len(th) + 1)) * np.exp(-th * 80) * 0.06
        e = min(total, hs + len(th))
        if hs < total:
            out[hs:e] += hh[: e - hs]
    out /= np.max(np.abs(out)) + 1e-6
    return (out * 0.8).astype(np.float32)


def track(duration, style_idx):
    lp = loop(style_idx, seed=style_idx)
    n = int(duration * SR)
    reps = n // len(lp) + 1
    m = np.tile(lp, reps)[:n]
    fade = int(2.5 * SR)
    m[:int(0.8 * SR)] *= np.linspace(0, 1, int(0.8 * SR))
    m[-fade:] *= np.linspace(1, 0, fade)
    return m


def whoosh(seed=0):
    rng = np.random.default_rng(seed)
    n = int(0.45 * SR)
    t = np.arange(n) / SR
    noise = rng.standard_normal(n).astype(np.float32)
    env = np.sin(np.pi * np.clip(t / 0.45, 0, 1)) ** 2
    # barrido de filtro: mezcla progresiva entre ruido filtrado y brillante
    lowv = _lp(noise, 0.05)
    hi = noise - _lp(noise, 0.3)
    x = (lowv * (1 - t / 0.45) * 3 + hi * (t / 0.45) * 0.6) * env
    return (x / (np.max(np.abs(x)) + 1e-6) * 0.5).astype(np.float32)


def pop():
    n = int(0.12 * SR)
    t = np.arange(n) / SR
    return (np.sin(2 * np.pi * (900 - 3000 * t) * t) * np.exp(-t * 40) * 0.35).astype(np.float32)
