"""Narración IA (voz masculina, español latino) con tiempos por palabra.

Proveedores:
  edge        – voces neurales de Microsoft Edge (gratis). Voz por defecto es-MX-JorgeNeural.
  elevenlabs  – mayor naturalidad; requiere ELEVENLABS_API_KEY y un voice_id masculino latino.
  offline     – sin voz (silencio con tiempos estimados). Solo para probar el render sin red.
"""
from __future__ import annotations

import asyncio
import base64
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import requests

from .config import Config


@dataclass
class Word:
    text: str
    start: float
    end: float


@dataclass
class SceneAudio:
    path: Path
    duration: float
    words: list[Word] = field(default_factory=list)


def ffprobe_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(out.stdout.strip())


def _to_wav(src: Path, dst: Path) -> None:
    # Normaliza a WAV 48 kHz mono y recorta silencios al inicio y al final.
    af = (
        "silenceremove=start_periods=1:start_threshold=-50dB,"
        "areverse,silenceremove=start_periods=1:start_threshold=-50dB,areverse,"
        "apad=pad_dur=0.08"
    )
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-af", af, "-ar", "48000", "-ac", "1", str(dst)],
        check=True,
    )


def _estimate_words(text: str, duration: float, offset: float = 0.0) -> list[Word]:
    tokens = text.split()
    weights = [max(2, len(re.sub(r"\W", "", t))) + 1 for t in tokens]
    total = sum(weights) or 1
    t, out = offset, []
    for tok, w in zip(tokens, weights):
        d = duration * w / total
        out.append(Word(tok, t, t + d))
        t += d
    return out


# ---------------------------------------------------------------- edge-tts
async def _edge_async(text: str, cfg: Config, mp3: Path) -> list[Word]:
    import edge_tts

    comm = edge_tts.Communicate(
        text,
        cfg.get_path("tts.edge_voice", "es-MX-JorgeNeural"),
        rate=cfg.get_path("tts.edge_rate", "+12%"),
        pitch=cfg.get_path("tts.edge_pitch", "+0Hz"),
        proxy=os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy"),
        boundary="WordBoundary",
    )
    words: list[Word] = []
    with open(mp3, "wb") as fh:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                fh.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                s = chunk["offset"] / 1e7
                words.append(Word(chunk["text"], s, s + chunk["duration"] / 1e7))
    return words


def _edge(text: str, cfg: Config, workdir: Path, idx: int) -> SceneAudio:
    mp3, wav = workdir / f"vo_{idx:02d}.mp3", workdir / f"vo_{idx:02d}.wav"
    raw_words = asyncio.run(_edge_async(text, cfg, mp3))
    _to_wav(mp3, wav)
    dur = ffprobe_duration(wav)
    if raw_words:
        shift = raw_words[0].start  # el recorte de silencio inicial desplaza los tiempos
        words = [Word(w.text, max(0, w.start - shift), max(0.05, w.end - shift)) for w in raw_words]
        words = _restore_punctuation(text, words)
    else:
        words = _estimate_words(text, dur)
    return SceneAudio(wav, dur, words)


def _restore_punctuation(text: str, words: list[Word]) -> list[Word]:
    """Edge devuelve palabras sin signos; recupera los tokens originales (¿, !, comas) si cuadran."""
    toks = text.split()
    if len(toks) == len(words):
        return [Word(t, w.start, w.end) for t, w in zip(toks, words)]
    return words


# ---------------------------------------------------------------- ElevenLabs
def _elevenlabs(text: str, cfg: Config, workdir: Path, idx: int) -> SceneAudio:
    key = os.environ["ELEVENLABS_API_KEY"]
    voice = cfg.get_path("tts.elevenlabs_voice_id")
    if not voice:
        raise RuntimeError("Configura tts.elevenlabs_voice_id con una voz masculina en español latino.")
    r = requests.post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice}/with-timestamps",
        headers={"xi-api-key": key},
        json={"text": text, "model_id": cfg.get_path("tts.elevenlabs_model", "eleven_multilingual_v2")},
        timeout=120,
    )
    r.raise_for_status()
    data = r.json()
    mp3, wav = workdir / f"vo_{idx:02d}.mp3", workdir / f"vo_{idx:02d}.wav"
    mp3.write_bytes(base64.b64decode(data["audio_base64"]))
    _to_wav(mp3, wav)
    al = data.get("alignment") or {}
    chars, starts, ends = al.get("characters", []), al.get("character_start_times_seconds", []), al.get("character_end_times_seconds", [])
    words, cur, cs = [], "", 0.0
    for ch, s, e in zip(chars, starts, ends):
        if ch.isspace():
            if cur:
                words.append(Word(cur, cs, e))
            cur = ""
            continue
        if not cur:
            cs = s
        cur += ch
        last_end = e
    if cur:
        words.append(Word(cur, cs, last_end))
    shift = words[0].start if words else 0
    words = [Word(w.text, w.start - shift, w.end - shift) for w in words]
    dur = ffprobe_duration(wav)
    return SceneAudio(wav, dur, words or _estimate_words(text, dur))


# ---------------------------------------------------------------- offline
def _offline(text: str, cfg: Config, workdir: Path, idx: int) -> SceneAudio:
    n = len(text.split())
    dur = max(1.2, n / 2.8)
    wav = workdir / f"vo_{idx:02d}.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", f"{dur:.3f}", str(wav)],
        check=True,
    )
    return SceneAudio(wav, dur, _estimate_words(text, dur))


PROVIDERS = {"edge": _edge, "elevenlabs": _elevenlabs, "offline": _offline}


def synthesize_scenes(script: dict, cfg: Config, workdir: Path, provider: str | None = None) -> list[SceneAudio]:
    provider = provider or cfg.get_path("tts.provider", "edge")
    fn = PROVIDERS[provider]
    workdir.mkdir(parents=True, exist_ok=True)
    scenes = [fn(s["narration"], cfg, workdir, i) for i, s in enumerate(script["scenes"])]
    return _fit_duration(scenes, cfg, workdir)


def _fit_duration(scenes: list[SceneAudio], cfg: Config, workdir: Path) -> list[SceneAudio]:
    """Si la narración supera el máximo, acelera ligeramente (máx. 15 %) sin cambiar el tono."""
    limit = cfg.get_path("video.max_seconds", 60) - cfg.get_path("video.end_padding", 0.6) - 0.2
    total = sum(s.duration for s in scenes)
    if total <= limit:
        return scenes
    factor = total / limit
    if factor > 1.15:
        raise RuntimeError(f"Narración de {total:.1f}s: demasiado larga para {limit:.0f}s. Acorta el guion.")
    out = []
    for i, s in enumerate(scenes):
        fast = workdir / f"vo_{i:02d}_fit.wav"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(s.path), "-af", f"atempo={factor:.4f}", str(fast)], check=True)
        out.append(SceneAudio(fast, ffprobe_duration(fast), [Word(w.text, w.start / factor, w.end / factor) for w in s.words]))
    return out


# ---------------------------------------------------------------- narración externa
def _spoken_tokens(words: list[dict]) -> list[Word]:
    """Quita etiquetas de dirección ([excited], [pause 1s]…) y signos sueltos."""
    out, inside = [], False
    for w in words:
        t = w["text"].strip()
        if t.startswith("["):
            inside = True
        if inside:
            if t.endswith("]"):
                inside = False
            continue
        if not re.search(r"\w", t):
            continue
        out.append(Word(t, float(w["start"]), float(w["end"])))
    return out


def from_external(script: dict, audio: Path, words_json: Path | None, workdir: Path, cfg: Config) -> list[SceneAudio]:
    """Usa una narración ya generada (p. ej. ElevenLabs/Magnific) y la corta por escena
    usando los tiempos por palabra. El texto de cada escena debe coincidir con la narración."""
    import json

    workdir.mkdir(parents=True, exist_ok=True)
    wav = workdir / "external.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(audio), "-ar", "48000", "-ac", "1", str(wav)], check=True)
    total = ffprobe_duration(wav)
    scene_tok = [[t for t in s["narration"].split() if re.search(r"\w", t)] for s in script["scenes"]]
    if words_json is None:  # sin tiempos: reparto proporcional al número de palabras
        n = sum(len(t) for t in scene_tok)
        words, t0 = [], 0.0
        for toks in scene_tok:
            d = total * len(toks) / n
            words += _estimate_words(" ".join(toks), d, t0)
            t0 += d
    else:
        words = _spoken_tokens(json.loads(Path(words_json).read_text("utf-8")))
    expected = sum(len(t) for t in scene_tok)
    if len(words) != expected:
        raise RuntimeError(f"La narración tiene {len(words)} palabras y el guion {expected}: el texto no coincide.")

    # Puntos de corte: a mitad del silencio entre la última palabra de una escena y la primera de la siguiente
    bounds, idx = [0.0], 0
    for toks in scene_tok[:-1]:
        idx += len(toks)
        bounds.append((words[idx - 1].end + words[idx].start) / 2)
    bounds.append(total)

    scenes, idx = [], 0
    for i, toks in enumerate(scene_tok):
        a, b = bounds[i], bounds[i + 1]
        out = workdir / f"vo_{i:02d}.wav"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(wav), "-ss", f"{a:.3f}", "-to", f"{b:.3f}", str(out)], check=True)
        sw = [Word(tok, w.start - a, w.end - a) for tok, w in zip(toks, words[idx : idx + len(toks)])]
        idx += len(toks)
        scenes.append(SceneAudio(out, ffprobe_duration(out), sw))
    return _fit_duration(scenes, cfg, workdir)
