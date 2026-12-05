"""Lecture des métadonnées d'un fichier média avec ffprobe (lecture seule)."""

from __future__ import annotations

import json
import subprocess
from fractions import Fraction
from pathlib import Path

from pydantic import BaseModel

VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".mts", ".m2ts", ".mxf", ".webm", ".3gp", ".insv"}
AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".aif", ".aiff", ".ogg", ".opus", ".caf"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".tif", ".tiff", ".webp"}
SUPPORTED_EXTS = VIDEO_EXTS | AUDIO_EXTS | IMAGE_EXTS

HDR_TRANSFERS = {"smpte2084", "arib-std-b67"}


class ProbeError(RuntimeError):
    pass


class MediaInfo(BaseModel):
    kind: str  # video | audio | image
    container: str | None = None
    duration: float | None = None
    size_bytes: int
    width: int | None = None
    height: int | None = None
    display_width: int | None = None  # après rotation
    display_height: int | None = None
    rotation: int = 0
    fps: float | None = None
    fps_fraction: str | None = None
    video_codec: str | None = None
    pix_fmt: str | None = None
    bit_rate: int | None = None
    color_transfer: str | None = None
    color_primaries: str | None = None
    is_hdr: bool = False
    has_audio: bool = False
    audio_codec: str | None = None
    audio_channels: int | None = None
    audio_sample_rate: int | None = None
    creation_time: str | None = None
    camera: str | None = None


def _parse_rate(rate: str | None) -> tuple[float | None, str | None]:
    if not rate or rate in ("0/0", "0"):
        return None, None
    try:
        frac = Fraction(rate)
    except (ValueError, ZeroDivisionError):
        return None, None
    if frac <= 0:
        return None, None
    return round(float(frac), 3), f"{frac.numerator}/{frac.denominator}"


def _rotation(stream: dict) -> int:
    rot = 0
    tags = stream.get("tags") or {}
    if "rotate" in tags:
        try:
            rot = int(float(tags["rotate"]))
        except ValueError:
            rot = 0
    for sd in stream.get("side_data_list") or []:
        if "rotation" in sd:
            try:
                rot = int(float(sd["rotation"]))
            except (TypeError, ValueError):
                pass
    return rot % 360


def probe(path: Path, ffprobe: str) -> MediaInfo:
    cmd = [
        ffprobe, "-v", "error", "-hide_banner",
        "-print_format", "json", "-show_format", "-show_streams",
        str(path),
    ]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
    except subprocess.TimeoutExpired as exc:
        raise ProbeError(f"ffprobe a dépassé le délai pour {path.name}") from exc
    if out.returncode != 0:
        raise ProbeError(f"Fichier illisible ({path.name}) : {out.stderr.strip()[:300]}")
    data = json.loads(out.stdout or "{}")
    streams = data.get("streams") or []
    fmt = data.get("format") or {}

    video = next(
        (s for s in streams if s.get("codec_type") == "video"
         and not (s.get("disposition") or {}).get("attached_pic")),
        None,
    )
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    ext = path.suffix.lower()
    if video is not None and ext in IMAGE_EXTS:
        kind = "image"
    elif video is not None:
        kind = "video"
    elif audio is not None:
        kind = "audio"
    else:
        raise ProbeError(f"Aucune piste vidéo ou audio dans {path.name}")

    duration = fmt.get("duration") or (video or audio or {}).get("duration")
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    camera = tags.get("com.apple.quicktime.model") or tags.get("model")
    make = tags.get("com.apple.quicktime.make") or tags.get("make")
    if camera and make and make.lower() not in camera.lower():
        camera = f"{make} {camera}"

    info = MediaInfo(
        kind=kind,
        container=fmt.get("format_name"),
        duration=float(duration) if duration and kind != "image" else None,
        size_bytes=int(fmt.get("size") or path.stat().st_size),
        bit_rate=int(fmt["bit_rate"]) if fmt.get("bit_rate") else None,
        creation_time=tags.get("com.apple.quicktime.creationdate") or tags.get("creation_time"),
        camera=camera,
    )
    if video is not None:
        rot = _rotation(video)
        w, h = video.get("width"), video.get("height")
        fps, fps_frac = _parse_rate(video.get("avg_frame_rate"))
        if fps is None:
            fps, fps_frac = _parse_rate(video.get("r_frame_rate"))
        transfer = video.get("color_transfer")
        info.width, info.height = w, h
        info.rotation = rot
        if w and h:
            swap = rot in (90, 270)
            info.display_width, info.display_height = (h, w) if swap else (w, h)
        info.fps = fps if kind == "video" else None
        info.fps_fraction = fps_frac if kind == "video" else None
        info.video_codec = video.get("codec_name")
        info.pix_fmt = video.get("pix_fmt")
        info.color_transfer = transfer
        info.color_primaries = video.get("color_primaries")
        info.is_hdr = transfer in HDR_TRANSFERS
    if audio is not None:
        info.has_audio = True
        info.audio_codec = audio.get("codec_name")
        info.audio_channels = audio.get("channels")
        sr = audio.get("sample_rate")
        info.audio_sample_rate = int(sr) if sr else None
    return info
