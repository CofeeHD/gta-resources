"""Música de fondo y efectos de sonido 100 % originales (síntesis procedural).

Al generarse por código no dependen de ninguna licencia de terceros. Si prefieres
pistas propias, colócalas en assets/music y declara su licencia en el manifiesto.
"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SR = 48000


def _write(path: Path, data: np.ndarray) -> Path:
    data = np.clip(data, -1, 1)
    if data.ndim == 1:
        data = np.stack([data, data], axis=1)
    pcm = (data * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    return path


def _env(n: int, a: float, r: float) -> np.ndarray:
    t = np.arange(n) / SR
    return np.minimum(1, t / max(a, 1e-4)) * np.exp(-t / max(r, 1e-4))


def _lowpass(x: np.ndarray, alpha: float) -> np.ndarray:
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):  # suficiente para muestras cortas
        acc += alpha * (v - acc)
        y[i] = acc
    return y


def _note(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def synthwave_track(seconds: float, bpm: int = 104, seed: int = 6) -> np.ndarray:
    """Loop synthwave/trap: bajo, acordes con pad, bombo, caja y hi-hats."""
    rng = np.random.default_rng(seed)
    beat = 60 / bpm
    n = int(seconds * SR) + SR
    t = np.arange(n) / SR
    out = np.zeros((n, 2))

    # Progresión menor (estilo nocturno de Miami): Am - F - C - G
    roots = [57, 53, 48, 55]
    bar = beat * 4
    for b in range(int(seconds / bar) + 2):
        root = roots[b % 4]
        s0 = int(b * bar * SR)
        seg = int(bar * SR)
        if s0 >= n:
            break
        seg = min(seg, n - s0)
        tt = np.arange(seg) / SR
        # Pad: tríada con sierra desafinada suavizada
        pad = np.zeros(seg)
        for iv in (0, 3 if b % 4 == 0 else 4, 7, 12):
            f = _note(root + iv)
            for det in (-0.12, 0.12):
                ph = 2 * np.pi * f * (1 + det / 100) * tt
                pad += 0.5 * np.sin(ph) + 0.18 * np.sin(2 * ph) + 0.08 * np.sin(3 * ph)
        pad *= np.minimum(1, tt / 0.4) * np.minimum(1, (bar - tt) / 0.3) * 0.035
        out[s0 : s0 + seg, 0] += pad
        out[s0 : s0 + seg, 1] += np.roll(pad, 240)
        # Bajo en corcheas con "pump"
        for k in range(8):
            bs = s0 + int(k * beat / 2 * SR)
            ln = min(int(beat / 2 * SR), n - bs)
            if ln <= 0:
                continue
            bt = np.arange(ln) / SR
            f = _note(root - 12 + (12 if k in (3, 7) else 0))
            sq = np.sign(np.sin(2 * np.pi * f * bt)) * 0.3 + np.sin(2 * np.pi * f * bt)
            out[bs : bs + ln] += (sq * _env(ln, 0.005, 0.12) * 0.11)[:, None]

    # Batería
    steps = int(seconds / (beat / 4)) + 4
    for s in range(steps):
        pos = int(s * beat / 4 * SR)
        if pos >= n:
            break
        if s % 8 == 0 or s % 16 == 11:  # bombo
            ln = min(int(0.35 * SR), n - pos)
            kt = np.arange(ln) / SR
            f = 50 + 110 * np.exp(-kt * 30)
            kick = np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(ln, 0.001, 0.16)
            out[pos : pos + ln] += (kick * 0.55)[:, None]
        if s % 16 == 8:  # caja
            ln = min(int(0.25 * SR), n - pos)
            nz = rng.standard_normal(ln)
            snare = (nz * 0.7 + np.sin(2 * np.pi * 190 * np.arange(ln) / SR) * 0.4) * _env(ln, 0.001, 0.07)
            out[pos : pos + ln] += (snare * 0.22)[:, None]
        if s % 2 == 0 or (s % 16 in (13, 15)):  # hi-hat
            ln = min(int(0.05 * SR), n - pos)
            hh = np.diff(rng.standard_normal(ln + 1)) * _env(ln, 0.0005, 0.012)
            pan = 0.6 if s % 4 else 1.0
            out[pos : pos + ln, 0] += hh * 0.05 * pan
            out[pos : pos + ln, 1] += hh * 0.05 * (1.6 - pan)

    # Fade in/out y normalización
    fade = np.minimum(1, t / 0.8) * np.minimum(1, (seconds - t).clip(0) / 1.5)
    out *= fade[:, None]
    out /= max(1e-6, np.abs(out).max()) / 0.85
    return out[: int(seconds * SR)]


def sfx_whoosh(d: float = 0.45, seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(d * SR)
    t = np.arange(n) / SR
    nz = rng.standard_normal(n)
    # barrido de filtro paso bajo -> sensación de movimiento
    alpha = 0.02 + 0.5 * np.sin(np.pi * t / d) ** 2
    y = np.empty(n)
    acc = 0.0
    for i in range(n):
        acc += alpha[i] * (nz[i] - acc)
        y[i] = acc
    y *= np.sin(np.pi * t / d) ** 1.5
    pan = np.linspace(-1, 1, n)
    st = np.stack([y * (1 - pan) / 2, y * (1 + pan) / 2], axis=1)
    return st / np.abs(st).max() * 0.8


def sfx_impact(d: float = 0.9, seed: int = 2) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(d * SR)
    t = np.arange(n) / SR
    f = 38 + 90 * np.exp(-t * 18)
    boom = np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(n, 0.002, 0.35)
    crack = _lowpass(rng.standard_normal(n), 0.35) * _env(n, 0.001, 0.05)
    y = np.tanh((boom * 1.2 + crack * 0.6) * 1.8)
    return np.stack([y, y], axis=1) * 0.9


def sfx_riser(d: float = 1.2, seed: int = 3) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(d * SR)
    t = np.arange(n) / SR
    f = 200 * (1 + 6 * (t / d) ** 2)
    tone = np.sin(2 * np.pi * np.cumsum(f) / SR) * 0.3
    nz = _lowpass(rng.standard_normal(n), 0.15) * 0.6
    y = (tone + nz) * (t / d) ** 2
    return np.stack([y, y], axis=1) / np.abs(y).max() * 0.7


def sfx_glitch(d: float = 0.35, seed: int = 4) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(d * SR)
    y = np.zeros(n)
    pos = 0
    while pos < n:
        ln = int(rng.uniform(0.01, 0.04) * SR)
        f = rng.choice([300, 800, 1600, 2400])
        seg = np.sign(np.sin(2 * np.pi * f * np.arange(min(ln, n - pos)) / SR)) * rng.uniform(0.2, 0.6)
        y[pos : pos + len(seg)] = seg
        pos += ln + int(rng.uniform(0, 0.02) * SR)
    y *= _env(n, 0.001, 0.2)
    return np.stack([y, np.roll(y, 300)], axis=1) * 0.5


def sfx_pop(d: float = 0.18) -> np.ndarray:
    n = int(d * SR)
    t = np.arange(n) / SR
    f = 380 + 900 * np.exp(-t * 40)
    y = np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(n, 0.001, 0.05)
    return np.stack([y, y], axis=1) * 0.8


SFX_BUILDERS = {"pop": sfx_pop, "whoosh": sfx_whoosh, "impact": sfx_impact, "riser": sfx_riser, "glitch": sfx_glitch}


def build_sfx_library(dirpath: Path) -> dict[str, Path]:
    dirpath.mkdir(parents=True, exist_ok=True)
    lib = {}
    for name, fn in SFX_BUILDERS.items():
        p = dirpath / f"{name}.wav"
        if not p.exists():
            _write(p, fn())
        lib[name] = p
    return lib


def build_music(path: Path, seconds: float, bpm: int = 104, seed: int = 6) -> Path:
    return _write(path, synthwave_track(seconds, bpm, seed))
