"""Rendu réel d'une timeline en fichier vidéo avec FFmpeg, puis contrôle qualité.

1. Chaque plan est rendu à part (recadrage, zoom, ralenti, couleurs, son) depuis
   l'ORIGINAL (ou le proxy pour l'aperçu). Ces morceaux sont mis en cache :
   modifier un plan ne refait que ce plan.
2. Assemblage : coupes franches (concat) et transitions (xfade / acrossfade),
   fondu d'ouverture et de fin, textes et sous-titres (ASS via libass),
   musique avec atténuation automatique sous la voix, bruitages de transition
   générés, normalisation du volume (EBU R128).
3. Contrôle qualité automatique sur le fichier produit.

Les originaux ne sont jamais modifiés ; tout est écrit dans le dossier du projet
(fichier temporaire puis renommage).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import ffmpeg as ff
from . import timeline as T
from .config import get_settings
from .jobs import JobContext, JobRunner
from .media_tasks import _hdr_filter
from .probe import MediaInfo, probe

RENDER_VERSION = "3"
PRESETS = {
    "youtube": {"label": "YouTube 16:9 · 1080p", "ratio": "16:9", "size": (1920, 1080), "codec": "h264", "bitrate": "12M"},
    "youtube_4k": {"label": "YouTube 16:9 · 4K (H.265)", "ratio": "16:9", "size": (3840, 2160), "codec": "hevc", "bitrate": "35M"},
    "tiktok": {"label": "TikTok 9:16 · 1080×1920", "ratio": "9:16", "size": (1080, 1920), "codec": "h264", "bitrate": "10M", "safe": "tiktok"},
    "reels": {"label": "Instagram Reels 9:16", "ratio": "9:16", "size": (1080, 1920), "codec": "h264", "bitrate": "10M", "safe": "reels"},
    "shorts": {"label": "YouTube Shorts 9:16", "ratio": "9:16", "size": (1080, 1920), "codec": "h264", "bitrate": "10M", "safe": "shorts"},
    "square": {"label": "Instagram carré 1:1", "ratio": "1:1", "size": (1080, 1080), "codec": "h264", "bitrate": "8M"},
    "portrait45": {"label": "Instagram portrait 4:5", "ratio": "4:5", "size": (1080, 1350), "codec": "h264", "bitrate": "8M"},
    "hevc": {"label": "Archive H.265 · 1080p (même format)", "ratio": None, "size": None, "codec": "hevc", "bitrate": "8M"},
    "prores": {"label": "Master ProRes 422 · MOV (même format)", "ratio": None, "size": None, "codec": "prores", "bitrate": None},
}
# Zones de sécurité (part de la hauteur / largeur cachée par l'interface de la plateforme)
SAFE = {
    "default": {"top": 0.06, "bottom": 0.08, "side": 0.06},
    "tiktok": {"top": 0.12, "bottom": 0.24, "side": 0.12},
    "reels": {"top": 0.12, "bottom": 0.22, "side": 0.10},
    "shorts": {"top": 0.10, "bottom": 0.22, "side": 0.12},
}
XFADE = {"fade": "fade", "fadeblack": "fadeblack", "flash": "fadewhite", "zoom": "zoomin", "whip": "hblur",
         "slide": "slideleft", "circle": "circleopen"}
LOOKS = {
    "naturel": "eq=contrast=1.03:saturation=1.05",
    "chaud": "colorbalance=rs=0.06:gs=0.01:bs=-0.06:rm=0.04:bm=-0.04,eq=saturation=1.08",
    "froid": "colorbalance=rs=-0.05:bs=0.06:bm=0.04,eq=saturation=0.98",
    "cinema": "colorbalance=rs=-0.04:bs=0.06:rh=0.06:bh=-0.05,curves=preset=medium_contrast,eq=saturation=0.92",
    "vif": "eq=contrast=1.08:saturation=1.3",
    "pastel": "eq=contrast=0.9:brightness=0.03:saturation=0.8",
    "noir_et_blanc": "hue=s=0,eq=contrast=1.15",
}


class RenderError(RuntimeError):
    pass


def even(x: float) -> int:
    return max(2, int(round(x / 2)) * 2)


def output_size(tl: dict, preset: str) -> tuple[int, int, str]:
    p = PRESETS[preset] if preset != "preview" else None
    if p is None:  # aperçu : ~540 px sur le petit côté
        w, h = T.FORMATS[tl["format"]["ratio"]]
        k = 540 / min(w, h)
        return even(w * k), even(h * k), tl["format"]["ratio"]
    if p["size"] is None:
        w, h = tl["format"]["width"], tl["format"]["height"]
        return w, h, tl["format"]["ratio"]
    return p["size"][0], p["size"][1], p["ratio"]


# ------------------------------------------------------------ morceaux
def _media_row(project, mid: str) -> tuple[dict, MediaInfo]:
    r = project.db.query_one("SELECT * FROM media WHERE id=?", (mid,))
    if r is None:
        raise RenderError("Un plan renvoie à un rush retiré du projet")
    return r, MediaInfo.model_validate_json(r["info_json"])


def _grade(tl: dict) -> list[str]:
    f = [LOOKS.get(tl.get("look", "naturel"), LOOKS["naturel"])]
    v = float(tl.get("vignette") or 0)
    if v > 0:
        f.append(f"vignette=a={0.15 + 0.55 * v:.3f}")
    g = int(tl.get("grain") or 0)
    if g > 0:
        f.append(f"noise=alls={g}:allf=t+u")
    return f


def segment(project, tl: dict, clip: dict, w: int, h: int, fps: int, preview: bool, ctx: JobContext | None) -> Path:
    s = get_settings()
    row, info = _media_row(project, clip["media_id"])
    proxy = project.proxy_path(clip["media_id"], "video")
    use_proxy = preview and proxy.exists()
    src = proxy if use_proxy else Path(row["path"])
    if not src.exists():
        raise RenderError(f"Original introuvable : {row['filename']} (le relier dans la bibliothèque)")
    dur = T.clip_duration(clip)
    key = hashlib.sha1(json.dumps({
        "v": RENDER_VERSION, "src": str(src), "mt": src.stat().st_mtime, "c": {k: clip.get(k) for k in (
            "src_in", "src_out", "speed", "volume", "zoom", "focus")}, "wh": (w, h, fps), "p": preview,
        "look": tl.get("look"), "grain": tl.get("grain"), "vig": tl.get("vignette")}, sort_keys=True).encode()).hexdigest()[:20]
    out = project.output_path(f"cache/render/{key}.mkv")
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    # Dimensions de l'image source affichée (rotation comprise)
    if use_proxy:
        pi = probe(proxy, s.ffprobe)
        sw, sh = pi.display_width or w, pi.display_height or h
    else:
        sw, sh = info.display_width or w, info.display_height or h
    z = clip.get("zoom") or None
    z0, z1 = (float(z["from"]), float(z["to"])) if z else (1.0, 1.0)
    cover = max(w / sw, h / sh)
    bw, bh = sw * cover, sh * cover  # image couvrant tout le cadre
    fx = float((clip.get("focus") or {}).get("x", 0.5))
    fy = float((clip.get("focus") or {}).get("y", 0.45))
    speed = float(clip.get("speed", 1.0))
    vf = [] if use_proxy else _hdr_filter(info, s.ffmpeg)
    vf.append(f"setpts=(PTS-STARTPTS)/{speed}")
    if z0 == z1 == 1.0:
        vf.append(f"scale={even(bw)}:{even(bh)}")
    else:
        zt = f"({z0}+({z1 - z0})*min(t/{dur:.3f},1))"
        vf.append(f"scale=w='trunc({bw:.1f}*{zt}/2)*2':h='trunc({bh:.1f}*{zt}/2)*2':eval=frame")
    vf.append(f"crop={w}:{h}:x='max(0,min(iw-{w},iw*{fx}-{w / 2}))':y='max(0,min(ih-{h},ih*{fy}-{h / 2}))'")
    vf += _grade(tl)
    vf += [f"fps={fps}", "format=yuv420p", "setsar=1"]
    args = [s.ffmpeg, "-ss", f"{clip['src_in']:.3f}", "-t", f"{(clip['src_out'] - clip['src_in']):.3f}",
            "-i", str(src)]
    has_audio = bool(info.has_audio)
    if not has_audio:
        args += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    af = []
    if has_audio:
        if abs(speed - 1) > 1e-3:
            af.append(f"atempo={max(0.5, min(2.0, speed))}")
        af += [f"volume={float(clip.get('volume', 1.0)):.3f}", "aresample=48000", "aformat=channel_layouts=stereo",
               "afade=t=in:d=0.03", "apad", f"atrim=0:{dur:.3f}"]
    else:
        af = ["anull"]
    enc = (["-c:v", "libx264", "-preset", "ultrafast", "-crf", "24"] if preview else
           ["-c:v", "libx264", "-preset", "veryfast", "-crf", "15"])
    tmp = out.with_name(f".{out.stem}.part.mkv")
    args += ["-map", "0:v:0", "-map", "0:a:0" if has_audio else "1:a:0", "-vf", ",".join(vf), "-af", ",".join(af),
             *enc, "-g", str(fps), "-c:a", "pcm_s16le", "-t", f"{dur:.3f}", "-f", "matroska", str(tmp)]
    ff.run(ctx, args, timeout=1800)
    tmp.replace(out)
    return out


# --------------------------------------------------------------- textes
def _ass_color(hex_color: str, alpha: int = 0) -> str:
    h = (hex_color or "#FFFFFF").lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", h):
        h = "FFFFFF"
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _ts(t: float) -> str:
    t = max(0.0, t)
    hh, rem = divmod(t, 3600)
    mm, ss = divmod(rem, 60)
    return f"{int(hh)}:{int(mm):02d}:{ss:05.2f}"


def _esc(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", "\\N")


def caption_events(project, tl: dict) -> list[tuple[float, float, str]]:
    """Sous-titres à partir de la transcription des plans qui gardent leur son (mot à mot)."""
    lay = T.layout(tl)
    words_by_media: dict[str, list[dict]] = {}
    out = []
    for i, c in enumerate(tl["clips"]):
        if c.get("volume", 1.0) < 0.5:
            continue  # son d'ambiance baissé : pas de sous-titres
        if c["media_id"] not in words_by_media:
            r = project.db.query_one("SELECT segments_json FROM transcripts WHERE media_id=?", (c["media_id"],))
            words_by_media[c["media_id"]] = [w for s in json.loads(r["segments_json"]) for w in s["words"]] if r else []
        sp = c.get("speed", 1.0)
        chunk: list[tuple[float, float, str]] = []
        for w in words_by_media[c["media_id"]]:
            if w["s"] < c["src_in"] - 0.05 or w["e"] > c["src_out"] + 0.05:
                continue
            a = lay[i]["start"] + (w["s"] - c["src_in"]) / sp
            b = lay[i]["start"] + (w["e"] - c["src_in"]) / sp
            chunk.append((a, b, w["w"].strip()))
            if len(chunk) >= 5 or w["w"].strip()[-1:] in ".?!," or (chunk and b - chunk[0][0] > 2.4):
                out.append((chunk[0][0], max(chunk[-1][1], chunk[0][0] + 0.6), " ".join(x[2] for x in chunk)))
                chunk = []
        if chunk:
            out.append((chunk[0][0], max(chunk[-1][1], chunk[0][0] + 0.6), " ".join(x[2] for x in chunk)))
    return out


def build_ass(project, tl: dict, w: int, h: int, safe_key: str) -> str | None:
    texts = tl.get("texts", [])
    caps = caption_events(project, tl) if tl.get("captions") else []
    if not texts and not caps:
        return None
    sz = SAFE.get(safe_key, SAFE["default"])
    unit = min(w, h)
    font = tl.get("font") or "Avenir Next"
    white, accent = _ass_color(tl.get("title_color", "#FFFFFF")), _ass_color(tl.get("accent_color", "#F5C542"))
    black = "&H00000000"
    shadow = "&H64000000"
    side = int(w * sz["side"])
    styles = [
        ("Title", font, unit * 0.085, white, 1, 0, 2, 5, side, int(h * 0.1)),
        ("Section", font, unit * 0.055, accent, 1, 0, 2, 8, side, int(h * sz["top"]) + int(unit * 0.02)),
        ("Lower", font, unit * 0.045, white, 1, 0, 2, 1, side, int(h * sz["bottom"])),
        ("End", font, unit * 0.07, white, 1, 0, 2, 5, side, int(h * 0.1)),
        ("Free", font, unit * 0.05, white, 1, 2, 1, 2, side, int(h * sz["bottom"])),
        ("Caption", font, unit * (0.058 if w < h else 0.05), white, 1, 3, 0, 2, side,
         int(h * (sz["bottom"] + (0.06 if w < h else 0.0)))),
    ]
    lines = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0",
             "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
             "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
             "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
             "Alignment, MarginL, MarginR, MarginV, Encoding"]
    for name, fn, size, col, bold, outline, sh, align, ml, mv in styles:
        lines.append(f"Style: {name},{fn},{int(size)},{col},{accent},{black},{shadow},{-1 if bold else 0},0,0,0,"
                     f"100,100,0,0,1,{outline},{sh},{align},{ml},{ml},{mv},1")
    lines += ["", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    creative = tl.get("intensity") == "creative"
    style_map = {"title": "Title", "section": "Section", "lower": "Lower", "end": "End", "free": "Free"}
    for x in texts:
        st = style_map.get(x.get("style"), "Free")
        anim = "{\\fad(350,350)}"
        if creative:
            anim = "{\\fad(120,200)\\fscx80\\fscy80\\t(0,220,\\fscx100\\fscy100)}"
        txt = _esc(x["text"])
        if creative and st in ("Title", "Section"):
            txt = txt.upper()
        lines.append(f"Dialogue: 1,{_ts(x['start'])},{_ts(x['start'] + x['duration'])},{st},,0,0,0,,{anim}{txt}")
    for a, b, txt in caps:
        t = _esc(txt.upper() if creative else txt)
        anim = "{\\fscx90\\fscy90\\t(0,120,\\fscx100\\fscy100)}" if creative else ""
        lines.append(f"Dialogue: 0,{_ts(a)},{_ts(b)},Caption,,0,0,0,,{anim}{t}")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------ encodage
def encoder_args(codec: str, preset: str, w: int, h: int) -> tuple[list[str], list[str], str]:
    s = get_settings()
    caps = ff.capabilities(s.ffmpeg)
    mac = sys.platform == "darwin"
    br = PRESETS.get(preset, {}).get("bitrate") or "10M"
    if preset == "preview":
        return ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", "-pix_fmt", "yuv420p"], \
            ["-c:a", "aac", "-b:a", "128k"], "mp4"
    if codec == "prores":
        enc = subprocess.run([s.ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
        v = (["-c:v", "prores_videotoolbox", "-profile:v", "standard"] if mac and "prores_videotoolbox" in enc
             else ["-c:v", "prores_ks", "-profile:v", "2", "-pix_fmt", "yuv422p10le"])
        return v, ["-c:a", "pcm_s16le"], "mov"
    if codec == "hevc":
        enc = subprocess.run([s.ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
        if mac and "hevc_videotoolbox" in enc:
            v = ["-c:v", "hevc_videotoolbox", "-b:v", br, "-tag:v", "hvc1"]
        else:
            v = ["-c:v", "libx265", "-preset", "medium", "-crf", "22", "-tag:v", "hvc1", "-x265-params", "log-level=error"]
        return v + ["-pix_fmt", "yuv420p"], ["-c:a", "aac", "-b:a", "192k"], "mp4"
    if mac and caps["h264_videotoolbox"]:
        v = ["-c:v", "h264_videotoolbox", "-b:v", br, "-maxrate", str(int(br[:-1]) * 3 // 2) + "M", "-profile:v", "high"]
    else:
        v = ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-profile:v", "high"]
    return v + ["-pix_fmt", "yuv420p"], ["-c:a", "aac", "-b:a", "192k"], "mp4"


def whoosh(idx: int, at: float) -> str:
    ms = max(0, int((at - 0.25) * 1000))
    return (f"anoisesrc=d=0.5:c=pink:a=0.6:r=48000,highpass=f=500,lowpass=f=7000,"
            f"afade=t=in:d=0.3:curve=exp,afade=t=out:st=0.3:d=0.2,volume=0.30,"
            f"aformat=channel_layouts=stereo,adelay={ms}|{ms}[sfx{idx}]")


def render(project, tl: dict, preset: str, out: Path, with_music: bool = True,
           ctx: JobContext | None = None) -> dict:
    s = get_settings()
    if not tl["clips"]:
        raise RenderError("La timeline est vide")
    preview = preset == "preview"
    w, h, ratio = output_size(tl, preset)
    fps = int(tl["format"].get("fps", 30))
    # Recadrage : si le format de sortie diffère, chaque plan est recadré sur son point d'intérêt (visages)
    n = len(tl["clips"])
    segs = []
    for i, c in enumerate(tl["clips"]):
        if ctx:
            ctx.check_cancelled()
            ctx.progress(0.6 * i / n, f"Préparation du plan {i + 1}/{n}")
        segs.append(segment(project, tl, c, w, h, fps, preview, ctx))
    lay = T.layout(tl)
    total = lay[-1]["end"]
    tmpdir = project.output_path(f"tmp/render_{os.getpid()}_{int(time.time() * 1000)}")
    tmpdir.mkdir(parents=True, exist_ok=True)
    try:
        args = [s.ffmpeg]
        for seg in segs:
            args += ["-i", str(seg)]
        fc = []
        for i in range(n):
            fc.append(f"[{i}:v]settb=AVTB,setpts=PTS-STARTPTS[v{i}]")
            fc.append(f"[{i}:a]asetpts=PTS-STARTPTS[a{i}]")
        # blocs de coupes franches, reliés par des transitions
        blocks: list[list[int]] = [[0]]
        for i in range(1, n):
            if T.trans_duration(tl, i) > 0:
                blocks.append([i])
            else:
                blocks[-1].append(i)
        for b, idxs in enumerate(blocks):
            if len(idxs) == 1:
                fc.append(f"[v{idxs[0]}]null[bv{b}]")
                fc.append(f"[a{idxs[0]}]anull[ba{b}]")
            else:
                ins = "".join(f"[v{i}][a{i}]" for i in idxs)
                fc.append(f"{ins}concat=n={len(idxs)}:v=1:a=1[bv{b}][ba{b}]")
        cur_v, cur_a = "[bv0]", "[ba0]"
        acc = sum(T.clip_duration(tl["clips"][i]) for i in blocks[0])
        sfx_times = []
        for b in range(1, len(blocks)):
            first = blocks[b][0]
            d = T.trans_duration(tl, first)
            kind = (tl["clips"][first].get("transition") or {}).get("type", "fade")
            fc.append(f"{cur_v}[bv{b}]xfade=transition={XFADE.get(kind, 'fade')}:duration={d:.3f}:offset={acc - d:.3f},"
                      f"settb=AVTB[xv{b}]")
            fc.append(f"{cur_a}[ba{b}]acrossfade=d={d:.3f}:c1=tri:c2=tri[xa{b}]")
            cur_v, cur_a = f"[xv{b}]", f"[xa{b}]"
            if kind in ("whip", "zoom", "slide", "flash") and tl.get("intensity") == "creative":
                sfx_times.append(acc - d / 2)
            acc += sum(T.clip_duration(tl["clips"][i]) for i in blocks[b]) - d
        # fondus d'ouverture et de fin
        fi, fo = (0.2, 0.6) if tl.get("intensity") == "creative" else (0.5, 1.0)
        vchain = [f"fade=t=in:st=0:d={fi}", f"fade=t=out:st={max(0, total - fo):.3f}:d={fo}"]
        ass = build_ass(project, tl, w, h, PRESETS.get(preset, {}).get("safe", "default"))
        if ass:
            (tmpdir / "textes.ass").write_text(ass, encoding="utf-8")
            vchain.append("subtitles=textes.ass")
        vchain += ["format=yuv420p"]
        fc.append(f"{cur_v}{','.join(vchain)}[vout]")
        fc.append(f"{cur_a}afade=t=in:d={fi},afade=t=out:st={max(0, total - fo):.3f}:d={fo}[voice]")
        mix = ["[voice]"]
        m = tl.get("music") if with_music else None
        if m and Path(m["path"]).exists():
            mi = n
            args += ["-ss", f"{float(m.get('offset', 0)):.3f}", "-t", f"{total + 1:.3f}", "-i", m["path"]]
            mvol = float(m.get("volume", 0.8))
            fc.append(f"[{mi}:a]aresample=48000,aformat=channel_layouts=stereo,volume={mvol:.3f},"
                      f"afade=t=in:d={0.05 if tl.get('intensity') == 'creative' else 1.0},"
                      f"afade=t=out:st={max(0, total - 2.5):.3f}:d=2.5,atrim=0:{total:.3f}[mus]")
            speech = any(c.get("role") == "a-roll" for c in tl["clips"])
            if m.get("duck", True) and speech:
                mix = ["[voice2]", "[ducked]"]
                fc.append("[voice]asplit=2[voice2][sc]")
                fc.append("[mus][sc]sidechaincompress=threshold=0.02:ratio=12:attack=20:release=400:makeup=1[ducked]")
            else:
                mix.append("[mus]")
        elif m:
            raise RenderError("Fichier de musique introuvable : " + m.get("title", ""))
        for k, at in enumerate(sfx_times):
            fc.append(whoosh(k, at))
            mix.append(f"[sfx{k}]")
        if len(mix) > 1:
            fc.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0[amixed]")
            last = "[amixed]"
        else:
            last = "[voice]"
        lufs = -14
        fc.append(f"{last}loudnorm=I={lufs}:TP=-1.5:LRA=11,aresample=48000,atrim=0:{total:.3f}[aout]")
        codec = PRESETS.get(preset, {}).get("codec", "h264")
        venc, aenc, container = encoder_args(codec, preset, w, h)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = tmpdir / f"sortie.{container}"
        args += ["-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "[aout]", *venc, *aenc,
                 "-r", str(fps), "-t", f"{total:.3f}"]
        if container == "mp4":
            args += ["-movflags", "+faststart"]
        args += [str(tmp.name)]
        ff.run(ctx, args, duration=total, timeout=7200, cwd=tmpdir,
               on_progress=(lambda p: ctx.progress(0.6 + 0.35 * p, "Assemblage et encodage")) if ctx else None)
        final = out.with_suffix("." + container)
        if not preview:
            if ctx:
                ctx.progress(0.95, "Réglage du volume final")
            fix_loudness(tmp, tmpdir, lufs, ctx)
        shutil.move(str(tmp), str(final))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    if ctx:
        ctx.progress(0.96, "Contrôle qualité")
    qc = quality_check(final, tl, w, h, fps, total, with_music=bool(m), preview=preview)
    return {"path": str(final), "width": w, "height": h, "fps": fps, "duration": round(total, 3), "qc": qc}


def measure_lufs(path: Path) -> float | None:
    s = get_settings()
    eb = subprocess.run([s.ffmpeg, "-hide_banner", "-nostdin", "-i", str(path), "-vn", "-af", "ebur128", "-f",
                         "null", "-"], capture_output=True, text=True, errors="replace").stderr
    mt = re.findall(r"I:\s+(-?[\d.]+) LUFS", eb)
    return float(mt[-1]) if mt else None


def fix_loudness(path: Path, tmpdir: Path, target: float, ctx: JobContext | None) -> None:
    """2e passe : mesure le volume réel et le corrige (vidéo copiée telle quelle, sans réencodage)."""
    lufs = measure_lufs(path)
    if lufs is None or abs(lufs - target) <= 0.7 or lufs < -60:
        return
    gain = max(-20.0, min(20.0, target - lufs))
    s = get_settings()
    fixed = tmpdir / f"volume{path.suffix}"
    acodec = ["-c:a", "pcm_s16le"] if path.suffix == ".mov" else ["-c:a", "aac", "-b:a", "192k"]
    args = [s.ffmpeg, "-i", str(path), "-map", "0:v", "-map", "0:a", "-c:v", "copy",
            "-af", f"volume={gain:.2f}dB,alimiter=limit=0.84:level=false", *acodec]
    if path.suffix == ".mp4":
        args += ["-movflags", "+faststart"]
    ff.run(ctx, args + [str(fixed)], timeout=1800)
    fixed.replace(path)


# ------------------------------------------------------- contrôle qualité
def quality_check(path: Path, tl: dict, w: int, h: int, fps: int, expected: float, with_music: bool,
                  preview: bool = False) -> dict:
    s = get_settings()
    checks = []

    def add(name: str, ok: bool, detail: str, warn: bool = False):
        checks.append({"name": name, "ok": ok, "warn": warn and not ok, "detail": detail})

    pr = json.loads(subprocess.run([s.ffprobe, "-v", "error", "-print_format", "json", "-show_streams", "-show_format",
                                    str(path)], capture_output=True, text=True).stdout or "{}")
    streams = pr.get("streams", [])
    v = next((x for x in streams if x.get("codec_type") == "video"), None)
    a = next((x for x in streams if x.get("codec_type") == "audio"), None)
    add("Fichier lisible", bool(v) and bool(a), "vidéo + son présents" if v and a else "flux manquant")
    if v:
        add("Résolution", (v["width"], v["height"]) == (w, h), f"{v['width']}×{v['height']}")
        num, den = (v.get("avg_frame_rate") or "0/1").split("/")
        rate = float(num) / float(den or 1) if float(den or 1) else 0
        add("Cadence", abs(rate - fps) < 0.05, f"{rate:.2f} i/s")
    dur = float(pr.get("format", {}).get("duration", 0))
    add("Durée", abs(dur - expected) <= max(0.1, 2 / fps), f"{dur:.2f} s (prévu {expected:.2f} s)")
    if v and a and v.get("duration") and a.get("duration"):
        gap = abs(float(v["duration"]) - float(a["duration"]))
        add("Synchro son / image", gap <= 1.0 / fps + 0.03, f"écart {gap * 1000:.0f} ms")
    # images noires involontaires (hors fondus d'ouverture/fin et fondus au noir)
    bd = subprocess.run([s.ffmpeg, "-hide_banner", "-nostdin", "-i", str(path), "-vf",
                         "blackdetect=d=0.4:pix_th=0.08", "-an", "-f", "null", "-"],
                        capture_output=True, text=True, errors="replace").stderr
    allowed = [(0, 1.2), (expected - 1.5, expected + 1)]
    lay = T.layout(tl)
    for i, c in enumerate(tl["clips"]):
        if (c.get("transition") or {}).get("type") == "fadeblack":
            allowed.append((lay[i]["start"] - 0.2, lay[i]["start"] + T.trans_duration(tl, i) + 0.2))
    blacks = []
    for mt in re.finditer(r"black_start:([\d.]+) black_end:([\d.]+)", bd):
        b0, b1 = float(mt.group(1)), float(mt.group(2))
        if not any(b0 >= x0 and b1 <= x1 for x0, x1 in allowed):
            blacks.append((b0, b1))
    add("Pas d'image noire involontaire", not blacks,
        "aucune" if not blacks else ", ".join(f"{b0:.1f}–{b1:.1f} s" for b0, b1 in blacks[:4]), warn=True)
    if not preview:
        lufs = measure_lufs(path)
        if lufs is not None:
            add("Volume (loudness)", -16.5 <= lufs <= -11.5, f"{lufs:.1f} LUFS (cible -14)", warn=True)
    ok = all(c["ok"] or c["warn"] for c in checks)
    return {"ok": ok, "checks": checks, "with_music": with_music}


# ---------------------------------------------------------------- tâches
def _timeline_for_job(ctx: JobContext) -> dict:
    store = T.Store(ctx.project)
    tl, _meta = store.get(ctx.payload["timeline_id"], ctx.payload.get("version"))
    return tl


def preview_path(project, tid: str, version: int) -> Path:
    return project.output_path(f"cache/previews/{tid}_v{version}.mp4")


def preview_job(ctx: JobContext) -> None:
    tl = _timeline_for_job(ctx)
    out = preview_path(ctx.project, ctx.payload["timeline_id"], ctx.payload["version"])
    res = render(ctx.project, tl, "preview", out, with_music=True, ctx=ctx)
    ctx.project.db.log("timeline.preview", f"Aperçu de « {tl['name']} » v{ctx.payload['version']} prêt",
                       timeline_id=ctx.payload["timeline_id"], qc_ok=res["qc"]["ok"])
    ctx.runner.bus.publish("preview", project_id=ctx.project.id, timeline_id=ctx.payload["timeline_id"],
                           version=ctx.payload["version"])


def _safe_name(s: str) -> str:
    return re.sub(r"[^\w\- ]+", "", s, flags=re.U).strip()[:60] or "montage"


def export_job(ctx: JobContext) -> None:
    p = ctx.payload
    tl = _timeline_for_job(ctx)
    preset = p["preset"]
    suffix = "" if p.get("with_music", True) else "_sans-musique"
    base = f"exports/{_safe_name(tl['name'])}_v{p['version']}_{preset}{suffix}"
    out = ctx.project.output_path(base + ".mp4")
    ctx.project.db.execute("UPDATE exports SET status='running' WHERE id=?", (p["export_id"],))
    ctx.runner.bus.publish("export", project_id=ctx.project.id, export_id=p["export_id"])
    try:
        res = render(ctx.project, tl, preset, out, with_music=p.get("with_music", True), ctx=ctx)
    except Exception:
        ctx.project.db.execute("UPDATE exports SET status=? WHERE id=?",
                               ("pending" if ctx.interrupted else "error", p["export_id"]))
        ctx.runner.bus.publish("export", project_id=ctx.project.id, export_id=p["export_id"])
        raise
    ctx.project.db.execute("UPDATE exports SET status='done', path=?, qc_json=? WHERE id=?",
                           (res["path"], json.dumps(res), p["export_id"]))
    ctx.project.db.log("export.done", f"Exporté : {Path(res['path']).name} "
                       f"({'contrôle OK' if res['qc']['ok'] else 'contrôle qualité : problèmes'})",
                       export_id=p["export_id"])
    ctx.runner.bus.publish("export", project_id=ctx.project.id, export_id=p["export_id"])


def register(runner: JobRunner) -> None:
    runner.register("preview", preview_job)
    runner.register("export", export_job)
