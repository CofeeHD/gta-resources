"""Render final con ffmpeg.

Cada escena se divide en varias tomas (cortes rápidos con "punch-in"), cada una con su
movimiento de cámara. Encima van la tarjeta de texto animada, el presentador (personaje
recortado que entra con rebote y "respira"), grano de película y efectos de glitch/flash.
Luego: transiciones entre escenas, subtítulos dinámicos, barra de progreso, música con
ducking, SFX sincronizados y normalización de audio.
Salida: MP4 H.264/AAC 1080x1920 (9:16), 30/60 fps.
"""
from __future__ import annotations

import logging
import shutil
import subprocess
from dataclasses import dataclass, field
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
CAMERA_CYCLE = ["zoom_in", "pan_right", "zoom_out", "pan_left", "pan_up"]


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
    visuals: list[A.Asset]
    card: Path
    camera: str
    sfx: str
    host: A.Asset | None = None
    host_side: str = "right"
    cuts: list[float] = field(default_factory=list)  # segundos (relativos) de los cortes internos

    @property
    def visual(self) -> A.Asset:  # compatibilidad
        return self.visuals[0]


def _camera_expr(camera: str, frames: int, punch: bool) -> tuple[str, str, str]:
    p = f"(on/{max(1, frames - 1)})"
    ease = f"(1-pow(1-{p},2))"
    kick = "+0.10*exp(-on/4)" if punch else ""
    cx, cy = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if camera == "zoom_out":
        return f"1.22-0.20*{ease}{kick}", cx, cy
    if camera == "pan_left":
        return f"1.18{kick}", f"(iw-iw/zoom)*(1-{ease})", cy
    if camera == "pan_right":
        return f"1.18{kick}", f"(iw-iw/zoom)*{ease}", cy
    if camera == "pan_up":
        return f"1.18{kick}", cx, f"(ih-ih/zoom)*(1-{ease})"
    if camera == "shake":
        return (
            f"1.14+0.04*{ease}{kick}",
            f"{cx}+16*sin(on*1.9)*exp(-on/30)+5*sin(on*0.7)",
            f"{cy}+14*cos(on*2.3)*exp(-on/30)+5*cos(on*0.5)",
        )
    return f"1+0.20*{ease}{kick}", cx, cy  # zoom_in


def _split_frames(total: int, n: int) -> list[int]:
    base = total // n
    out = [base] * n
    out[-1] += total - base * n
    return out


def render_scene(cfg: Config, plan: ScenePlan, out: Path, flash: bool) -> Path:
    W, H, fps = cfg.get_path("video.width"), cfg.get_path("video.height"), cfg.get_path("video.fps", 30)
    total_frames = int(round(plan.length * fps))
    n = len(plan.visuals)
    frames = _split_frames(total_frames, n)
    grade = "eq=contrast=1.07:saturation=1.2,vignette=angle=PI/5"
    cams = [plan.camera] + [c for c in CAMERA_CYCLE if c != plan.camera]

    inputs: list[str] = []
    chains: list[str] = []
    for k, (asset, fr) in enumerate(zip(plan.visuals, frames)):
        cam = cams[k % len(cams)]
        if asset.kind == "video":
            inputs += ["-stream_loop", "-1", "-i", str(asset.path)]
            dur = fr / fps
            z = {"zoom_out": "1.12-0.08*t/D", "shake": "1.10"}.get(cam, "1.04+0.08*t/D").replace("D", f"{dur:.3f}")
            chains.append(
                f"[{k}:v]fps={fps},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                f"scale=w='{W}*({z})':h=-2:eval=frame,crop={W}:{H},setsar=1,trim=end_frame={fr},setpts=PTS-STARTPTS[s{k}]"
            )
        else:
            inputs += ["-i", str(asset.path)]
            zexp, xexp, yexp = _camera_expr(cam, fr, punch=k > 0)
            chains.append(
                f"[{k}:v]zoompan=z='{zexp}':x='{xexp}':y='{yexp}':d={fr}:s={W}x{H}:fps={fps},"
                f"setsar=1,trim=end_frame={fr},setpts=PTS-STARTPTS[s{k}]"
            )
    concat = "".join(f"[s{k}]" for k in range(n)) + f"concat=n={n}:v=1:a=0,{grade}[bg]"

    ci = n
    inputs += ["-loop", "1", "-framerate", str(fps), "-t", f"{plan.length:.3f}", "-i", str(plan.card)]
    card = (
        f"[{ci}:v]format=rgba,fade=t=in:st=0.10:d=0.22:alpha=1,"
        f"fade=t=out:st={max(0.4, plan.length - 0.45):.3f}:d=0.25:alpha=1[card]"
    )
    over = f"[bg][card]overlay=x=(W-w)/2:y='210+90*pow(max(0,1-(t-0.10)/0.32),3)':format=auto[v1]"
    graph = [*chains, concat, card, over]
    last = "[v1]"

    if plan.host is not None:
        hi = n + 1
        hh = int(cfg.get_path("host.height", 760))
        inputs += ["-loop", "1", "-framerate", str(fps), "-t", f"{plan.length:.3f}", "-i", str(plan.host.path)]
        flip = ",hflip" if plan.host_side == "left" else ""
        graph.append(f"[{hi}:v]format=rgba,scale=-1:{hh}{flip}[host]")
        # Entrada con rebote (ease-out-back) + respiración (bob) + salida rápida al final.
        p = "clip((t-0.12)/0.45,0,1)"
        back = f"(1+2.70158*pow({p}-1,3)+1.70158*pow({p}-1,2))"
        q = f"clip((t-{plan.length - 0.35:.3f})/0.25,0,1)"
        if plan.host_side == "left":
            x = f"-50-(1-{back})*w-{q}*w"
        else:
            x = f"W-w+50+(1-{back})*w+{q}*w"
        y = "H-h+40+9*sin(t*5)"
        graph.append(f"{last}[host]overlay=x='{x}':y='{y}':format=auto[v2]")
        last = "[v2]"

    fx = ["noise=alls=6:allf=t+u"]
    if plan.sfx == "glitch":
        fx.append("rgbashift=rh=-12:bh=12:enable='lt(t,0.5)'")
    for c in plan.cuts:  # destello sutil en cada corte interno
        fx.append(f"eq=brightness=0.12:enable='between(t,{c:.3f},{c + 0.06:.3f})'")
    if flash:
        fx.append("fade=t=in:st=0:d=0.18:color=white")
    graph.append(f"{last}{','.join(fx)},format=yuv420p[v]")

    run(
        ["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(graph), "-map", "[v]",
         "-t", f"{plan.length:.3f}", "-r", str(fps), "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-an", str(out)]
    )
    return out


def _scene_queries(scene: dict) -> list[str]:
    qs = scene.get("visual_queries") or []
    if not qs and scene.get("visual_query"):
        qs = [scene["visual_query"]]
    return qs


def render_video(
    cfg: Config,
    script: dict,
    voice: list[SceneAudio],
    workdir: Path,
    out_path: Path,
    music_file: Path | None = None,
) -> tuple[Path, list[ScenePlan]]:
    W, fps = cfg.get_path("video.width"), cfg.get_path("video.fps", 30)
    T = cfg.get_path("video.transition_seconds", 0.3)
    pad = cfg.get_path("video.end_padding", 0.6)
    min_shot = cfg.get_path("video.min_shot_seconds", 1.3)
    workdir.mkdir(parents=True, exist_ok=True)
    lib = A.AssetLibrary(cfg)
    host_on = cfg.get_path("host.enabled", True)

    # 1) Planificación de escenas, tomas y presentador
    plans: list[ScenePlan] = []
    n = len(script["scenes"])
    side = "right"
    for i, (scene, va) in enumerate(zip(script["scenes"], voice)):
        length = va.duration + (pad if i == n - 1 else T)
        max_shots = max(1, int(length // min_shot))
        visuals: list[A.Asset] = []
        for j, q in enumerate(_scene_queries(scene)[:max_shots]):
            asset = lib.find(q)
            if asset is None:
                continue
            if asset.kind == "image":
                still = A.compose_still(cfg, asset.path, workdir / f"still_{i:02d}_{j}.jpg", scale=1.5)
                asset = A.Asset(still, "image", asset.license, asset.source, asset.attribution, asset.tags)
            visuals.append(asset)
        if not visuals:
            bgp = A.generated_background(cfg, i + 1, _keyword(scene), workdir / f"bg_{i:02d}.jpg", scale=1.5)
            visuals = [A.Asset(bgp, "image", "generated")]
        shot_len = length / len(visuals)
        cuts = [shot_len * k for k in range(1, len(visuals))]
        card = A.text_card(cfg, scene["on_screen_text"], scene["label"], workdir / f"card_{i:02d}.png")
        host = None
        pose = scene.get("host", "none")
        if host_on and pose and pose != "none":
            host = lib.find_host(pose)
            if host is not None:
                side = "left" if side == "right" else "right"
        plans.append(ScenePlan(i, va.duration, length, visuals, card, scene["camera"], scene["sfx"], host, side, cuts))

    # 2) Clips por escena
    clips = []
    for p in plans:
        flash = p.index == 0 or p.sfx == "impact"
        log.info("Escena %d/%d (%.1fs, %d tomas, presentador: %s)", p.index + 1, n, p.length, len(p.visuals),
                 p.host.path.stem if p.host else "no")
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
    events: list[tuple[str, float, float]] = []  # (sfx, segundo, volumen relativo)
    for i, p in enumerate(plans):
        kind = p.sfx if p.sfx != "none" else ("impact" if i == 0 else "whoosh")
        lead = 0.0 if i == 0 else (0.9 if kind == "riser" else 0.18)
        events.append((kind, max(0.0, starts[i] - lead), 1.0))
        for c in p.cuts:
            events.append(("whoosh", starts[i] + c - 0.12, 0.45))
        if p.host is not None:
            events.append(("pop", starts[i] + 0.15, 0.8))
    for kind, _, _ in events:
        inputs += ["-i", str(sfx_lib[kind])]

    parts = []
    prev = "[0:v]"
    for i in range(1, len(clips)):
        opts = TRANSITIONS.get(plans[i].sfx, TRANSITIONS["whoosh"])
        parts.append(f"{prev}[{i}:v]xfade=transition={opts[i % len(opts)]}:duration={T}:offset={starts[i]:.3f}[x{i}]")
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
    for k, (_, at, rel) in enumerate(events):
        ms = int(at * 1000)
        parts.append(f"[{vi + 2 + k}:a]volume={vol_s * rel:.3f},adelay={ms}|{ms}[s{k}]")
        mix_inputs += f"[s{k}]"
    lufs = cfg.get_path("audio.loudness_lufs", -14)
    parts.append(
        f"{mix_inputs}amix=inputs={2 + len(events)}:normalize=0:duration=first,"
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
