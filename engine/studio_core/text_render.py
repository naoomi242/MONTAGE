"""Textes et sous-titres dessinés en images (Pillow), puis superposés par FFmpeg.

Pourquoi pas le filtre « subtitles » de FFmpeg : il dépend de libass, absente du FFmpeg
installé par Homebrew depuis 2025. Ce module ne dépend que de Pillow et du filtre
« overlay », présent dans toutes les versions de FFmpeg.

Principe : la chronologie est découpée aux instants où un texte apparaît, disparaît ou
change d'opacité (fondus). Pour chaque intervalle, une image transparente plein cadre
réunit les textes visibles. Les images sont enchaînées par le démultiplexeur « concat »
de FFmpeg (une seule entrée), puis superposées à la vidéo.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONT_CANDIDATES = [
    # macOS
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    # Linux
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]
FADE_STEPS = 5


@lru_cache(maxsize=1)
def font_path() -> str | None:
    for p in FONT_CANDIDATES:
        if Path(p).is_file():
            return p
    return None


@lru_cache(maxsize=64)
def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    p = font_path()
    if p:
        return ImageFont.truetype(p, size)
    return ImageFont.load_default(size=size)


def _rgb(hex_color: str | None, default: str = "FFFFFF") -> tuple[int, int, int]:
    h = (hex_color or "").lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", h):
        h = default
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        cur = ""
        for word in para.split():
            test = f"{cur} {word}".strip()
            if not cur or draw.textlength(test, font=font) <= max_w:
                cur = test
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
    return [x for x in lines if x] or [""]


def styles(w: int, h: int, safe: dict, title_color: str | None, accent_color: str | None) -> dict:
    """Taille, couleur, position (ancre) et rendu de chaque style de texte."""
    unit = min(w, h)
    white, accent = _rgb(title_color), _rgb(accent_color, "F5C542")
    side = int(w * safe["side"])
    bottom = int(h * safe["bottom"])
    top = int(h * safe["top"])
    return {
        "title": {"size": unit * 0.085, "color": white, "anchor": "middle", "margin": 0, "side": side, "box": False},
        "end": {"size": unit * 0.07, "color": white, "anchor": "middle", "margin": 0, "side": side, "box": False},
        "section": {"size": unit * 0.055, "color": accent, "anchor": "top", "margin": top + int(unit * 0.02),
                    "side": side, "box": False},
        "lower": {"size": unit * 0.045, "color": white, "anchor": "bottom-left", "margin": bottom, "side": side,
                  "box": False},
        "free": {"size": unit * 0.05, "color": white, "anchor": "bottom", "margin": bottom, "side": side, "box": False},
        "caption": {"size": unit * (0.058 if w < h else 0.05), "color": (255, 255, 255), "anchor": "bottom",
                    "margin": bottom + (int(h * 0.06) if w < h else 0), "side": side, "box": True},
    }


def draw_event(img: Image.Image, text: str, st: dict, alpha: float) -> None:
    """Dessine un texte dans l'image (contour et ombre, ou fond pour les sous-titres)."""
    w, h = img.size
    size = max(10, int(st["size"]))
    font = _font(size)
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    lines = _wrap(d, text, font, w - 2 * st["side"])
    line_h = int(size * 1.22)
    block_h = line_h * len(lines)
    widths = [d.textlength(x, font=font) for x in lines]
    if st["anchor"] == "middle":
        y0 = (h - block_h) // 2
    elif st["anchor"] == "top":
        y0 = st["margin"]
    else:
        y0 = h - st["margin"] - block_h
    stroke = 0 if st["box"] else max(1, size // 18)
    a = int(255 * max(0.0, min(1.0, alpha)))
    for k, (line, lw) in enumerate(zip(lines, widths)):
        x = st["side"] if st["anchor"] == "bottom-left" else int((w - lw) / 2)
        y = y0 + k * line_h
        if st["box"]:
            pad = int(size * 0.28)
            d.rounded_rectangle((x - pad, y - pad // 2, x + lw + pad, y + line_h - pad // 4),
                                radius=pad, fill=(0, 0, 0, int(a * 0.62)))
        else:
            off = max(1, size // 20)
            d.text((x + off, y + off), line, font=font, fill=(0, 0, 0, int(a * 0.45)))
        d.text((x, y), line, font=font, fill=(*st["color"], a), stroke_width=stroke,
               stroke_fill=(0, 0, 0, a))
    img.alpha_composite(layer)


def build_overlay(events: list[dict], w: int, h: int, total: float, outdir: Path) -> Path | None:
    """Crée les images et la liste « concat ». Chaque événement : text, start, end, style (dict), fade (s).

    Renvoie le chemin de la liste, ou None s'il n'y a aucun texte.
    """
    events = [e for e in events if e["text"].strip() and e["end"] > e["start"] and e["start"] < total]
    if not events:
        return None
    outdir.mkdir(parents=True, exist_ok=True)
    cuts = {0.0, total}
    for e in events:
        e["end"] = min(e["end"], total)
        cuts.update((e["start"], e["end"]))
        f = min(e.get("fade", 0.0), (e["end"] - e["start"]) / 3)
        e["fade"] = f
        if f > 0:
            for k in range(1, FADE_STEPS):
                cuts.add(e["start"] + f * k / FADE_STEPS)
                cuts.add(e["end"] - f * k / FADE_STEPS)
    times = sorted(t for t in cuts if 0 <= t <= total)
    entries: list[tuple[str, float]] = []
    blank = outdir / "vide.png"
    Image.new("RGBA", (w, h), (0, 0, 0, 0)).save(blank, compress_level=1)
    cache: dict[tuple, Path] = {}
    for a, b in zip(times, times[1:]):
        if b - a < 1e-4:
            continue
        mid = (a + b) / 2
        visible = []
        for i, e in enumerate(events):
            if e["start"] <= mid < e["end"]:
                f = e["fade"]
                alpha = 1.0
                if f > 0:
                    alpha = min(1.0, (mid - e["start"]) / f, (e["end"] - mid) / f)
                    alpha = round(alpha * FADE_STEPS) / FADE_STEPS
                visible.append((i, alpha))
        key = tuple(visible)
        if not visible:
            path = blank
        elif key in cache:
            path = cache[key]
        else:
            img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            for i, alpha in visible:
                draw_event(img, events[i]["text"], events[i]["style"], alpha)
            path = outdir / f"t{len(cache):04d}.png"
            img.save(path, compress_level=1)
            cache[key] = path
        entries.append((path.name, b - a))
    lst = outdir / "textes.txt"
    body = ["ffconcat version 1.0"]
    for name, dur in entries:
        body += [f"file '{name}'", f"duration {dur:.4f}"]
    body.append(f"file '{entries[-1][0]}'")  # la dernière durée n'est prise en compte que si l'image est répétée
    lst.write_text("\n".join(body) + "\n", encoding="utf-8")
    return lst
