# -*- coding: utf-8 -*-
"""Voz en off con Kokoro TTS (offline, español). Cachea cada frase en disco."""
import hashlib, os, re
import numpy as np
import soundfile as sf

MODEL = os.environ.get("KOKORO_MODEL", "/opt/tts/kokoro-v1.0.onnx")
VOICES = os.environ.get("KOKORO_VOICES", "/opt/tts/voices-v1.0.bin")
VOICE = os.environ.get("VOICE", "em_alex")
SPEED = float(os.environ.get("VOICE_SPEED", "1.08"))
SR = 24000

# Ortografía "fonética" para que la voz española pronuncie bien nombres en inglés.
PRON = [
    (r"\bGTA VI\b", "ge te a seis"), (r"\bGTA 6\b", "ge te a seis"),
    (r"\bGTA V\b", "ge te a cinco"), (r"\bGTA Plus\b", "ge te a plus"), (r"\bGTA\+", "ge te a plus"),
    (r"\bGTA\b", "ge te a"), (r"\bRDR 2\b", "Red Ded dos"),
    (r"\bRed Dead Redemption 2\b", "Red Ded Redémpshon dos"),
    (r"\bRockstar North\b", "Rocstar Norz"), (r"\bRockstar\b", "Rocstar"), (r"\bTake-Two\b", "Teik Tu"),
    (r"\bVice City\b", "Váis Síti"), (r"\bLiberty City\b", "Líberti Síti"),
    (r"\bJason\b", "Yéison"), (r"\bDuval\b", "Duvál"), (r"\bLucía Caminos\b", "Lucía Camínos"),
    (r"\bGrassrivers\b", "Grasríverz"), (r"\bPort Gellhorn\b", "Port Guélhorn"),
    (r"\bMount Kalaga\b", "Maunt Kalága"), (r"\bLeonida Keys\b", "Leonida Kis"),
    (r"\bPS5 Pro\b", "Pléisteishon cinco Pro"), (r"\bPS5\b", "Pléisteishon cinco"), (r"\bPS4\b", "Pléisteishon cuatro"),
    (r"\bPlayStation Network\b", "Pléisteishon Nétuork"), (r"\bPlayStation\b", "Pléisteishon"),
    (r"\bXbox Series X\|S\b", "Ecsbox Síries equis y ese"), (r"\bXbox Series S\b", "Ecsbox Síries ese"),
    (r"\bSeries X\b", "Síries equis"), (r"\bSeries S\b", "Síries ese"), (r"\bXbox One\b", "Ecsbox Uan"),
    (r"\bXbox\b", "Ecsbox"),
    (r"\bUltimate\b", "Áltimeit"), (r"\bStandard\b", "Estándar"), (r"\bOnline\b", "Onláin"), (r"\bonline\b", "onláin"),
    (r"\bVintage Vice City Pack\b", "Víntach Váis Síti Pac"), (r"\bVapid Stanier\b", "Vápid Estánier"),
    (r"\bBrian Heder\b", "Bráian Jéder"), (r"\bCal Hampton\b", "Cal Jámpton"), (r"\bBoobie Ike\b", "Búbi Áik"),
    (r"\bDre'Quan Priest\b", "Drécuan Prist"), (r"\bReal Dimez\b", "Ríal Dáims"),
    (r"\bTommy Vercetti\b", "Tómi Verchéti"), (r"\bNiko Bellic\b", "Níco Bélic"), (r"\bDMA Design\b", "De eme a Disáin"),
    (r"\bspoilers\b", "espóilers"), (r"\bspoiler\b", "espóiler"), (r"\bSpoilers\b", "Espóilers"),
    (r"\bmalware\b", "malguer"), (r"\bfirmware\b", "fírmguer"), (r"\bAPK\b", "a pe ca"),
    (r"\bUSB\b", "u ese be"), (r"\bSSD\b", "ese ese de"), (r"\bHDR\b", "hache de erre"), (r"\bPC\b", "pe ce"),
    (r"\bX\b(?=,| \w)", "equis"), (r"\bInstagram\b", "Ínstagram"), (r"\bTikTok\b", "Tic Toc"),
    (r"\bYouTube\b", "Yutub"), (r"\bMicrosoft\b", "Máicrosoft"), (r"\bEverglades\b", "Évergleids"),
    (r"\bOkeechobee\b", "Okichóbi"), (r"\bart déco\b", "art decó"),
]


def phonetic(text):
    for pat, rep in PRON:
        text = re.sub(pat, rep, text)
    return text


_k = None


def _kokoro():
    global _k
    if _k is None:
        from kokoro_onnx import Kokoro
        _k = Kokoro(MODEL, VOICES)
    return _k


def say(text, cache_dir):
    """Devuelve (np.float32 mono 24 kHz) para el texto, usando caché."""
    spoken = phonetic(text)
    h = hashlib.sha1(f"{VOICE}|{SPEED}|{spoken}".encode()).hexdigest()[:16]
    path = os.path.join(cache_dir, h + ".wav")
    if os.path.exists(path):
        a, _ = sf.read(path, dtype="float32")
        return a
    os.makedirs(cache_dir, exist_ok=True)
    samples, sr = _kokoro().create(spoken, voice=VOICE, speed=SPEED, lang="es")
    a = np.asarray(samples, dtype=np.float32)
    # recorta silencios de los extremos
    nz = np.where(np.abs(a) > 0.01)[0]
    if len(nz):
        a = a[max(0, nz[0] - 600): nz[-1] + 1200]
    peak = np.max(np.abs(a)) or 1.0
    a = a / peak * 0.89
    sf.write(path, a, SR)
    return a
