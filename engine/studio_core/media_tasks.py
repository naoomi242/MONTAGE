"""Tâches de préparation des médias : poster, proxy, bande de vignettes, forme d'onde.

Toutes ces tâches LISENT l'original et ÉCRIVENT uniquement dans le dossier du
projet (fichier temporaire puis renommage atomique).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np

from . import ffmpeg as ff
from .config import get_settings
from .jobs import JobCancelled, JobContext, JobRunner
from .probe import MediaInfo

PROXY_SHORT_SIDE = 720
STRIP_FRAMES = 10
WAVEFORM_RATE = 50  # pics par seconde


def _media(ctx: JobContext) -> tuple[dict, MediaInfo, Path]:
    row = ctx.project.db.query_one("SELECT * FROM media WHERE id=?", (ctx.job["media_id"],))
    if row is None:
        raise RuntimeError("Média supprimé du projet")
    src = Path(row["path"])
    if not src.exists():
        raise FileNotFoundError(f"Original introuvable : {src}")
    return row, MediaInfo.model_validate_json(row["info_json"]), src


def _set_state(ctx: JobContext, column: str, state: str) -> None:
    assert column in {"proxy_state", "poster_state", "strip_state", "waveform_state"}
    ctx.project.db.execute(f"UPDATE media SET {column}=? WHERE id=?", (state, ctx.job["media_id"]))
    ctx.runner.bus.publish("media", project_id=ctx.project.id, media_id=ctx.job["media_id"])


def _tmp(target: Path) -> Path:
    return target.with_name(f".{target.stem}.part{target.suffix}")


def _guarded(column: str):
    def deco(fn):
        def wrapper(ctx: JobContext) -> None:
            _set_state(ctx, column, "running")
            try:
                fn(ctx)
            except Exception as exc:
                if ctx.interrupted:
                    state = "pending"
                elif isinstance(exc, JobCancelled) or ctx._cancel.is_set():
                    state = "cancelled"
                else:
                    state = "error"
                _set_state(ctx, column, state)
                raise
            _set_state(ctx, column, "done")
        return wrapper
    return deco


def _scale_filter(info: MediaInfo, short_side: int) -> str:
    w = info.display_width or info.width or 0
    h = info.display_height or info.height or 0
    if w >= h:
        return f"scale=-2:'min({short_side},ih)'"
    return f"scale='min({short_side},iw)':-2"


def _hdr_filter(info: MediaInfo, ffmpeg: str) -> list[str]:
    caps = ff.capabilities(ffmpeg)
    if info.is_hdr and caps["zscale"] and caps["tonemap"]:
        return [
            "zscale=t=linear:npl=100", "format=gbrpf32le", "zscale=p=bt709",
            "tonemap=hable:desat=0", "zscale=t=bt709:m=bt709:r=tv",
        ]
    return []


@_guarded("poster_state")
def make_poster(ctx: JobContext) -> None:
    s = get_settings()
    _row, info, src = _media(ctx)
    if info.kind == "audio":
        return
    target = ctx.project.poster_path(ctx.job["media_id"])
    tmp = _tmp(target)
    vf = ",".join([*_hdr_filter(info, s.ffmpeg), "scale=480:-2", "format=yuvj420p"])
    args = [s.ffmpeg]
    if info.kind == "video" and info.duration:
        args += ["-ss", f"{min(1.0, info.duration * 0.1):.3f}"]
    args += ["-i", str(src), "-frames:v", "1", "-vf", vf, "-q:v", "4", "-f", "image2", str(tmp)]
    ff.run(ctx, args, timeout=120)
    tmp.replace(target)


@_guarded("proxy_state")
def make_proxy(ctx: JobContext) -> None:
    s = get_settings()
    _row, info, src = _media(ctx)
    target = ctx.project.proxy_path(ctx.job["media_id"], info.kind)
    tmp = _tmp(target)
    args = [s.ffmpeg, "-i", str(src)]
    if info.kind == "video":
        vf = ",".join([*_hdr_filter(info, s.ffmpeg), _scale_filter(info, PROXY_SHORT_SIDE), "format=yuv420p"])
        gop = max(1, round(info.fps or 30) // 2)  # image-clé toutes les ~0,5 s : navigation fluide
        args += ["-map", "0:v:0", "-vf", vf, *ff.h264_args(s.ffmpeg), "-g", str(gop)]
        if info.has_audio:
            args += ["-map", "0:a:0", "-c:a", "aac", "-b:a", "128k", "-ac", "2"]
        args += ["-movflags", "+faststart", "-f", "mp4", str(tmp)]
    elif info.kind == "audio":
        args += ["-map", "0:a:0", "-vn", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-f", "mp4", str(tmp)]
    else:  # image
        args += ["-frames:v", "1", "-vf", "scale='min(1920,iw)':-2,format=yuvj420p", "-q:v", "3", "-f", "image2", str(tmp)]
    ff.run(ctx, args, duration=info.duration, on_progress=lambda p: ctx.progress(p * 0.98))
    tmp.replace(target)
    if info.kind == "video":
        ctx.runner.enqueue(ctx.project, "strip", ctx.job["media_id"], priority=6)
        ctx.runner.enqueue(ctx.project, "analyze", ctx.job["media_id"], priority=7)


@_guarded("strip_state")
def make_strip(ctx: JobContext) -> None:
    """Bande de vignettes (survol dans la bibliothèque), générée depuis le proxy."""
    s = get_settings()
    row, info, src = _media(ctx)
    proxy = ctx.project.proxy_path(row["id"], info.kind)
    source = proxy if proxy.exists() else src
    duration = info.duration or 0
    if duration <= 0:
        return
    target = ctx.project.strip_path(row["id"])
    tmp = _tmp(target)
    fps_expr = f"{STRIP_FRAMES}/{max(duration, 0.1):.3f}"
    vf = f"fps={fps_expr},scale=160:-2,tile={STRIP_FRAMES}x1"
    ff.run(ctx, [s.ffmpeg, "-i", str(source), "-an", "-vf", vf, "-frames:v", "1", "-q:v", "5", "-f", "image2", str(tmp)],
           duration=duration, on_progress=ctx.progress)
    tmp.replace(target)


@_guarded("waveform_state")
def make_waveform(ctx: JobContext) -> None:
    s = get_settings()
    _row, info, src = _media(ctx)
    if not info.has_audio:
        return
    target = ctx.project.waveform_path(ctx.job["media_id"])
    sample_rate = 8000
    bucket = sample_rate // WAVEFORM_RATE
    cmd = [s.ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-i", str(src),
           "-map", "0:a:0", "-ac", "1", "-ar", str(sample_rate), "-f", "s16le", "pipe:1"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    ctx.attach_process(proc)
    peaks: list[np.ndarray] = []
    leftover = np.zeros(0, dtype=np.int16)
    total = (info.duration or 0) * sample_rate
    read = 0
    assert proc.stdout is not None
    while True:
        chunk = proc.stdout.read(bucket * 2 * 4000)
        if not chunk:
            break
        samples = np.concatenate([leftover, np.frombuffer(chunk[: len(chunk) // 2 * 2], dtype=np.int16)])
        n = len(samples) // bucket * bucket
        if n:
            block = np.abs(samples[:n].astype(np.int32)).reshape(-1, bucket).max(axis=1)
            peaks.append(block)
        leftover = samples[n:]
        read += len(chunk) // 2
        if total:
            ctx.progress(read / total)
    rc = proc.wait()
    ctx.attach_process(None)
    ctx.check_cancelled()
    if rc != 0:
        raise ff.FFmpegError("Lecture audio impossible pour la forme d'onde")
    if len(leftover):
        peaks.append(np.array([np.abs(leftover.astype(np.int32)).max()]))
    arr = np.concatenate(peaks) if peaks else np.zeros(0)
    scaled = np.clip(np.round(arr / 32768 * 255), 0, 255).astype(int).tolist()
    tmp = _tmp(target)
    tmp.write_text(json.dumps({"rate": WAVEFORM_RATE, "peaks": scaled}), encoding="utf-8")
    tmp.replace(target)


def register(runner: JobRunner) -> None:
    runner.register("poster", make_poster)
    runner.register("proxy", make_proxy)
    runner.register("strip", make_strip)
    runner.register("waveform", make_waveform)
