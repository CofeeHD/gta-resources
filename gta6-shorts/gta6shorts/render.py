"""Render final con ffmpeg: escenas con movimiento de cámara, textos animados,
transiciones, subtítulos dinámicos, música con ducking, SFX y normalización de audio.
Salida: MP4 H.264/AAC 1080x1920 (9:16), 30/60 fps.
"""
from __future__ import annotations

import logging
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import assets as A
from .audio import build_music, build_sfx_library
from .config import Config
from .subtitles import build_ass
from .tts import SceneAudio, ffprobe_duration

log = logging.getLogger(__name__)

TRANSITIONS = {
    "whoosh": ["slideleft", "smoothleft", "slideup", "wipeleft", "smoothup"],
    "impact": ["fadewhite"],
    "glitch": ["pixelize", "hblur"],
    "riser": ["zoomin", "circleopen"],
    "none": ["fade", "dissolve"],
}


def run(cmd: list[str], cwd: Path | None = None) -> None:
    log.debug(" ".join(cmd))
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg falló:\n{' '.join(cmd)}\n{res.stderr[-3000:]}")


@dataclass
class ScenePlan:
    index: int
    duration: float  # duración del audio de la escena
    length: float  # duración del clip (incluye solapamiento de transición)
    visual: A.Asset
    card: Path
    camera: str
    sfx: str


def _camera_expr(camera: str, frames: int) -> tuple[str, str, str]:
    p = f"(on/{max(1, frames - 1)})"
    ease = f"(1-pow(1-{p},2))"
    cx, cy = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if camera == "zoom_out":
        return f"1.20-0.20*{ease}", cx, cy
    if camera == "pan_left":
        return "1.18", f"(iw-iw/zoom)*(1-{ease})", cy
    if camera == "pan_right":
        return "1.18", f"(iw-iw/zoom)*{ease}", cy
    if camera == "pan_up":
        return "1.18", cx, f"(ih-ih/zoom)*(1-{ease})"
    if camera == "shake":
        return (
            f"1.14+0.04*{ease}",
            f"{cx}+14*sin(on*1.9)*exp(-on/40)+4*sin(on*0.7)",
            f"{cy}+12*cos(on*2.3)*exp(-on/40)+4*cos(on*0.5)",
        )
    return f"1+0.20*{ease}", cx, cy  # zoom_in (por defecto)


def render_scene(cfg: Config, plan: ScenePlan, out: Path, flash: bool) -> Path:
    W, H, fps = cfg.get_path("video.width"), cfg.get_path("video.height"), cfg.get_path("video.fps", 30)
    frames = int(round(plan.length * fps))
    card_y = 210
    grade = "eq=contrast=1.06:saturation=1.18,vignette=angle=PI/5"
    if plan.visual.kind == "video":
        inputs = ["-stream_loop", "-1", "-i", str(plan.visual.path)]
        z = {"zoom_out": "1.12-0.08*t/D", "shake": "1.10"}.get(plan.camera, "1.04+0.08*t/D").replace("D", f"{plan.length:.3f}")
        bg = (
            f"[0:v]fps={fps},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
            f"scale=w='{W}*({z})':h=-2:eval=frame,crop={W}:{H},setsar=1,{grade}[bg]"
        )
    else:
        inputs = ["-i", str(plan.visual.path)]
        zexp, xexp, yexp = _camera_expr(plan.camera, frames)
        bg = f"[0:v]zoompan=z='{zexp}':x='{xexp}':y='{yexp}':d={frames}:s={W}x{H}:fps={fps},setsar=1,{grade}[bg]"
    inputs += ["-loop", "1", "-framerate", str(fps), "-t", f"{plan.length:.3f}", "-i", str(plan.card)]
    card = (
        "[1:v]format=rgba,fade=t=in:st=0.10:d=0.22:alpha=1,"
        f"fade=t=out:st={max(0.4, plan.length - 0.45):.3f}:d=0.25:alpha=1[card]"
    )
    over = f"[bg][card]overlay=x=(W-w)/2:y='{card_y}+90*pow(max(0\\,1-(t-0.10)/0.32)\\,3)':format=auto"
    tail = ",fade=t=in:st=0:d=0.18:color=white" if flash else ""
    graph = f"{bg};{card};{over}{tail},format=yuv420p[v]"
    run(
        ["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", graph, "-map", "[v]",
         "-t", f"{plan.length:.3f}", "-r", str(fps), "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-an", str(out)]
    )
    return out


def render_video(
    cfg: Config,
    script: dict,
    voice: list[SceneAudio],
    workdir: Path,
    out_path: Path,
    music_file: Path | None = None,
) -> tuple[Path, list[ScenePlan]]:
    W, H, fps = cfg.get_path("video.width"), cfg.get_path("video.height"), cfg.get_path("video.fps", 30)
    T = cfg.get_path("video.transition_seconds", 0.3)
    pad = cfg.get_path("video.end_padding", 0.6)
    workdir.mkdir(parents=True, exist_ok=True)
    lib = A.AssetLibrary(cfg)

    # 1) Planificación de escenas y material visual
    plans: list[ScenePlan] = []
    n = len(script["scenes"])
    for i, (scene, va) in enumerate(zip(script["scenes"], voice)):
        length = va.duration + (pad if i == n - 1 else T)
        asset = lib.find(scene["visual_query"])
        if asset is None:
            bgp = A.generated_background(cfg, i + 1, _keyword(scene), workdir / f"bg_{i:02d}.jpg", scale=1.5)
            asset = A.Asset(bgp, "image", "generated")
        elif asset.kind == "image":
            still = A.compose_still(cfg, asset.path, workdir / f"still_{i:02d}.jpg", scale=1.5)
            asset = A.Asset(still, "image", asset.license, asset.source, asset.attribution, asset.tags)
        card = A.text_card(cfg, scene["on_screen_text"], scene["label"], workdir / f"card_{i:02d}.png")
        plans.append(ScenePlan(i, va.duration, length, asset, card, scene["camera"], scene["sfx"]))

    # 2) Clips por escena
    clips = []
    for p in plans:
        flash = p.index == 0 or p.sfx == "impact"
        log.info("Escena %d/%d (%.1fs, %s, %s)", p.index + 1, n, p.length, p.visual.kind, p.camera)
        clips.append(render_scene(cfg, p, workdir / f"scene_{p.index:02d}.mp4", flash))

    # 3) Tiempos de inicio de cada escena
    starts, acc = [], 0.0
    for p in plans:
        starts.append(acc)
        acc += p.duration
    total = acc + pad

    # 4) Subtítulos
    timeline = [(s, va.words, sc.get("emphasis_words", [])) for s, va, sc in zip(starts, voice, script["scenes"])]
    build_ass(timeline, cfg, workdir / "subs.ass")

    # 5) Audio: voz + música + SFX
    sfx_lib = build_sfx_library(workdir / "sfx")
    if music_file is None:
        music_file = build_music(workdir / "music.wav", total + 1, cfg.get_path("audio.music_bpm", 104))
    voice_list = workdir / "voice.txt"
    voice_list.write_text("".join(f"file '{v.path.resolve()}'\n" for v in voice), "utf-8")
    voice_wav = workdir / "voice_full.wav"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(voice_list),
         "-af", f"apad=pad_dur={pad}", "-ar", "48000", "-ac", "2", str(voice_wav)])

    # 6) Ensamblado final
    inputs: list[str] = []
    for c in clips:
        inputs += ["-i", str(c)]
    vi = len(clips)
    inputs += ["-i", str(voice_wav), "-stream_loop", "-1", "-i", str(music_file)]
    sfx_events = []  # (indice_input, segundo)
    for i, p in enumerate(plans):
        kind = p.sfx if p.sfx != "none" else ("impact" if i == 0 else "whoosh")
        lead = 0.0 if i == 0 else (0.9 if kind == "riser" else 0.18)
        at = max(0.0, starts[i] - lead)
        inputs += ["-i", str(sfx_lib[kind])]
        sfx_events.append((len(sfx_events), at))

    parts = []
    prev, offset = "[0:v]", 0.0
    for i in range(1, len(clips)):
        offset = starts[i]
        trans_opts = TRANSITIONS.get(plans[i].sfx, TRANSITIONS["whoosh"])
        trans = trans_opts[i % len(trans_opts)]
        parts.append(f"{prev}[{i}:v]xfade=transition={trans}:duration={T}:offset={offset:.3f}[x{i}]")
        prev = f"[x{i}]"
    fonts = cfg.resolve("assets/fonts")
    shutil.copy(workdir / "subs.ass", workdir / "subs_final.ass")
    bar = ""
    if cfg.get_path("style.progress_bar", True):
        col = cfg.get_path("style.palette.primary").lstrip("#")
        parts.append(f"color=c=0x{col}:s={W}x12:r={fps}[pb]")
        bar = f";[sv][pb]overlay=x='-W+W*t/{total:.3f}':y=H-12:shortest=0[vb]"
    parts.append(f"{prev}ass=subs_final.ass:fontsdir='{fonts}'[sv]{bar}")
    vout = "[vb]" if bar else "[sv]"

    vol_m, vol_s = cfg.get_path("audio.music_volume", 0.16), cfg.get_path("audio.sfx_volume", 0.55)
    parts.append(f"[{vi}:a]asplit=2[vo][sc]")
    parts.append(f"[{vi + 1}:a]volume={vol_m},atrim=0:{total:.3f}[mu]")
    parts.append("[mu][sc]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=350[duck]")
    mix_inputs = "[vo][duck]"
    for k, at in sfx_events:
        idx = vi + 2 + k
        ms = int(at * 1000)
        parts.append(f"[{idx}:a]volume={vol_s},adelay={ms}|{ms}[s{k}]")
        mix_inputs += f"[s{k}]"
    lufs = cfg.get_path("audio.loudness_lufs", -14)
    parts.append(
        f"{mix_inputs}amix=inputs={2 + len(sfx_events)}:normalize=0:duration=first,"
        f"loudnorm=I={lufs}:TP=-1.5:LRA=11,aresample=48000[a]"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    run(
        ["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(parts),
         "-map", vout, "-map", "[a]", "-t", f"{total:.3f}",
         "-c:v", "libx264", "-profile:v", "high", "-preset", cfg.get_path("video.preset", "medium"),
         "-crf", str(cfg.get_path("video.crf", 18)), "-pix_fmt", "yuv420p", "-r", str(fps),
         "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(out_path.resolve())],
        cwd=workdir,
    )
    log.info("Video listo: %s (%.1fs)", out_path, ffprobe_duration(out_path))
    return out_path, plans


def _keyword(scene: dict) -> str:
    words = [w for w in scene["on_screen_text"].split() if len(w) > 3]
    return max(words, key=len) if words else ""
