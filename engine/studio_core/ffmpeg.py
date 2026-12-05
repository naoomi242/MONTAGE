"""Exécution de FFmpeg avec suivi de progression et annulation."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from functools import lru_cache
from typing import Callable

from .jobs import JobContext


class FFmpegError(RuntimeError):
    pass


@lru_cache(maxsize=4)
def capabilities(ffmpeg: str) -> dict:
    enc = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    flt = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    return {
        "h264_videotoolbox": " h264_videotoolbox " in enc,
        "libx264": " libx264 " in enc,
        "zscale": " zscale " in flt,
        "tonemap": " tonemap " in flt,
    }


def h264_args(ffmpeg: str, quality: str = "proxy") -> list[str]:
    """Encodeur H.264 : matériel (VideoToolbox) sur Mac si disponible, sinon libx264."""
    caps = capabilities(ffmpeg)
    if sys.platform == "darwin" and caps["h264_videotoolbox"]:
        return ["-c:v", "h264_videotoolbox", "-b:v", "5M", "-maxrate", "8M", "-profile:v", "high"]
    if caps["libx264"]:
        return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-profile:v", "high"]
    return ["-c:v", "h264"]


def run(ctx: JobContext | None, args: list[str], duration: float | None = None,
        on_progress: Callable[[float], None] | None = None, timeout: float | None = None,
        cwd: str | Path | None = None) -> None:
    """Lance ffmpeg ; progression lue via -progress pipe:1."""
    cmd = [args[0], "-hide_banner", "-nostdin", "-y", "-progress", "pipe:1", "-nostats", *args[1:]]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace", cwd=cwd)
    if ctx is not None:
        ctx.attach_process(proc)
    stderr_tail: list[str] = []

    def _drain_stderr() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            stderr_tail.append(line)
            if len(stderr_tail) > 40:
                del stderr_tail[:-40]

    import threading
    t = threading.Thread(target=_drain_stderr, daemon=True)
    t.start()
    assert proc.stdout is not None
    for line in proc.stdout:
        if duration and on_progress and line.startswith("out_time_us="):
            try:
                us = int(line.split("=", 1)[1])
                on_progress(min(1.0, us / 1e6 / duration))
            except ValueError:
                pass
    try:
        rc = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise
    t.join(2)
    if ctx is not None:
        ctx.attach_process(None)
        ctx.check_cancelled()
    if rc != 0:
        tail = "".join(stderr_tail).strip().splitlines()[-5:]
        raise FFmpegError("FFmpeg a échoué : " + " | ".join(tail)[:800])
