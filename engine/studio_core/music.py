"""AI Music Finder : bibliothèque musicale locale, analyse du tempo et des temps forts.

Le logiciel ne télécharge AUCUNE musique : tu ajoutes tes propres fichiers (musiques
libres de droits téléchargées depuis la YouTube Audio Library, Pixabay Music, Free
Music Archive…, ou achetées). Chaque morceau garde sa source et sa licence, que tu
renseignes. L'analyse (tempo, temps, énergie) est faite localement.

Détection des temps : enveloppe d'attaques (flux spectral) + autocorrélation pour le
tempo + programmation dynamique pour placer les temps (méthode d'Ellis, 2007).
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path

import numpy as np

from .config import get_settings
from .probe import AUDIO_EXTS, VIDEO_EXTS, ProbeError, probe

SR = 22050
HOP = 512
_lock = threading.Lock()

# Tempo visé selon l'intensité du montage (BPM)
TEMPO_TARGET = {"minimal": (60, 100), "balanced": (90, 125), "creative": (115, 175)}


def _path() -> Path:
    return get_settings().data_dir / "music" / "library.json"


def _load() -> dict:
    p = _path()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"tracks": [], "history": []}


def _save(data: dict) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def public(t: dict) -> dict:
    return {k: v for k, v in t.items() if k != "beats"} | {"n_beats": len(t.get("beats") or []),
                                                          "exists": Path(t["path"]).exists()}


def list_tracks() -> list[dict]:
    with _lock:
        return [public(t) for t in _load()["tracks"]]


def get_track(tid: str) -> dict | None:
    with _lock:
        return next((t for t in _load()["tracks"] if t["id"] == tid), None)


def update_track(tid: str, fields: dict) -> dict:
    with _lock:
        data = _load()
        for t in data["tracks"]:
            if t["id"] == tid:
                for k in ("title", "artist", "license", "source_url", "favorite", "mood"):
                    if k in fields:
                        t[k] = fields[k]
                _save(data)
                return public(t)
    raise KeyError(tid)


def remove_track(tid: str) -> None:
    with _lock:
        data = _load()
        data["tracks"] = [t for t in data["tracks"] if t["id"] != tid]
        _save(data)


def mark_used(tid: str) -> None:
    with _lock:
        data = _load()
        for t in data["tracks"]:
            if t["id"] == tid:
                t["last_used"] = time.time()
                t["uses"] = t.get("uses", 0) + 1
        data["history"] = ([{"id": tid, "at": time.time()}] + data.get("history", []))[:50]
        _save(data)


# ------------------------------------------------------------- analyse
def decode(path: Path, seconds: float | None = None) -> np.ndarray:
    s = get_settings()
    cmd = [s.ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0", "-vn",
           "-ac", "1", "-ar", str(SR)]
    if seconds:
        cmd += ["-t", str(seconds)]
    out = subprocess.run(cmd + ["-f", "f32le", "pipe:1"], capture_output=True, check=True)
    return np.frombuffer(out.stdout, np.float32)


def onset_envelope(y: np.ndarray) -> np.ndarray:
    n_fft = 2048
    if len(y) < n_fft:
        return np.zeros(1)
    frames = 1 + (len(y) - n_fft) // HOP
    idx = np.arange(n_fft)[None, :] + HOP * np.arange(frames)[:, None]
    win = np.hanning(n_fft).astype(np.float32)
    spec = np.abs(np.fft.rfft(y[idx] * win, axis=1))
    logspec = np.log1p(100 * spec)
    flux = np.maximum(0, np.diff(logspec, axis=0)).sum(axis=1)
    flux = np.concatenate([[0], flux])
    flux -= np.convolve(flux, np.ones(16) / 16, mode="same")  # retire la tendance lente
    flux = np.maximum(flux, 0)
    return flux / (flux.max() + 1e-9)


def estimate_tempo(env: np.ndarray) -> float:
    fps = SR / HOP
    env = env - env.mean()
    ac = np.correlate(env, env, mode="full")[len(env) - 1:]
    bpms = np.arange(60, 181)
    lags = fps * 60 / bpms
    # poids log-normal centré sur 120 BPM (préférence perceptive)
    prior = np.exp(-0.5 * (np.log2(bpms / 120) / 0.9) ** 2)
    score = np.array([np.interp(l, np.arange(len(ac)), ac) + 0.5 * np.interp(2 * l, np.arange(len(ac)), ac)
                      for l in lags]) * prior
    best = bpms[int(np.argmax(score))]
    # affine à 0,5 BPM près
    fine = np.arange(best - 2, best + 2.01, 0.25)
    fscore = [np.interp(fps * 60 / b, np.arange(len(ac)), ac) for b in fine]
    return float(fine[int(np.argmax(fscore))])


def track_beats(env: np.ndarray, bpm: float, tightness: float = 100) -> np.ndarray:
    fps = SR / HOP
    period = fps * 60 / bpm
    n = len(env)
    score = env.astype(float).copy()
    back = np.full(n, -1)
    lo, hi = int(round(period / 2)), int(round(period * 2))
    window = np.arange(-hi, -lo + 1)
    txcost = -tightness * (np.log(-window / period) ** 2)
    for i in range(n):
        j = i + window
        ok = j >= 0
        if not ok.any():
            continue
        cand = score[j[ok]] + txcost[ok]
        k = int(np.argmax(cand))
        if cand[k] > 0:
            score[i] += cand[k]
            back[i] = j[ok][k]
    # dernier temps : maximum local dans la dernière période
    tail = score[max(0, n - int(period)):]
    i = n - len(tail) + int(np.argmax(tail))
    beats = []
    while i >= 0:
        beats.append(i)
        i = back[i]
    # temps au centre de la fenêtre d'analyse (2048 échantillons)
    return np.array(beats[::-1]) / fps + 1024 / SR


def analyze_file(path: Path) -> dict:
    y = decode(path)
    dur = len(y) / SR
    env = onset_envelope(y)
    bpm = estimate_tempo(env) if len(env) > 50 else 0.0
    beats = track_beats(env, bpm).round(3).tolist() if bpm else []
    if len(beats) > 8:  # tempo final d'après l'écart médian réel entre les temps
        b = np.asarray(beats)
        period = float(np.polyfit(np.arange(len(b)), b, 1)[0])  # pente : précis malgré la quantification
        if period > 0:
            bpm = 60.0 / period
    rms = float(np.sqrt(np.mean(y ** 2))) if len(y) else 0.0
    # énergie par tranche de 1 s (pour éviter de démarrer dans un passage calme)
    sec = np.array([np.sqrt(np.mean(y[i:i + SR] ** 2)) for i in range(0, len(y), SR)]) if len(y) else np.zeros(1)
    energy = float(min(1.0, rms * 6))
    return {"duration": round(dur, 2), "bpm": round(bpm, 1), "beats": beats, "energy": round(energy, 3),
            "loud_curve": (sec / (sec.max() + 1e-9)).round(2).tolist()}


def add_paths(paths: list[str], on_progress=None) -> dict:
    """Ajoute des fichiers audio (ou les sons de vidéos) à la bibliothèque, par référence."""
    files: list[Path] = []
    for raw in paths:
        p = Path(raw).expanduser()
        if p.is_dir():
            files += sorted(f for f in p.rglob("*") if f.is_file() and f.suffix.lower() in AUDIO_EXTS
                            and not f.name.startswith("."))
        elif p.is_file():
            files.append(p)
    added = skipped = failed = 0
    with _lock:
        known = {t["path"] for t in _load()["tracks"]}
    for i, f in enumerate(files):
        if on_progress:
            on_progress(i / max(1, len(files)), f.name)
        if str(f) in known:
            skipped += 1
            continue
        if f.suffix.lower() not in AUDIO_EXTS | VIDEO_EXTS:
            failed += 1
            continue
        try:
            info = probe(f, get_settings().ffprobe)
            if not info.has_audio:
                raise ProbeError("pas de son")
            a = analyze_file(f)
        except (ProbeError, subprocess.CalledProcessError, OSError):
            failed += 1
            continue
        track = {"id": uuid.uuid4().hex[:10], "path": str(f), "title": f.stem, "artist": "", "license": "",
                 "source_url": "", "favorite": False, "added_at": time.time(), "uses": 0, "mood": "", **a}
        with _lock:
            data = _load()
            data["tracks"].append(track)
            _save(data)
        added += 1
    return {"added": added, "skipped": skipped, "failed": failed}


# ---------------------------------------------------------- suggestions
def suggest(intensity: str, duration: float, limit: int = 5, exclude: set[str] | None = None) -> list[dict]:
    """Classe les morceaux pour un montage : tempo adapté, assez long, énergie, favoris, peu réutilisés."""
    lo, hi = TEMPO_TARGET.get(intensity, TEMPO_TARGET["balanced"])
    want_energy = {"minimal": 0.35, "balanced": 0.55, "creative": 0.8}.get(intensity, 0.55)
    out = []
    for t in _load()["tracks"]:
        if exclude and t["id"] in exclude or not Path(t["path"]).exists():
            continue
        bpm = t.get("bpm") or 0
        reasons = []
        s = 50.0
        if lo <= bpm <= hi or lo <= bpm * 2 <= hi or lo <= bpm / 2 <= hi:
            s += 25
            reasons.append(f"tempo {bpm:.0f} BPM adapté")
        else:
            s -= min(25, min(abs(bpm - lo), abs(bpm - hi)) / 2)
            reasons.append(f"tempo {bpm:.0f} BPM")
        if t["duration"] >= duration:
            s += 15
            reasons.append("assez longue")
        else:
            s -= 20 * (1 - t["duration"] / max(duration, 1))
            reasons.append(f"plus courte que le montage ({t['duration']:.0f} s)")
        s -= 30 * abs(t.get("energy", 0.5) - want_energy)
        if t.get("favorite"):
            s += 10
            reasons.append("favorite")
        s -= min(10, 3 * t.get("uses", 0))
        if not t.get("license"):
            reasons.append("licence non renseignée")
        out.append({**public(t), "score": round(s, 1), "reasons": reasons})
    out.sort(key=lambda x: -x["score"])
    return out[:limit]


def best_start(track: dict, duration: float) -> float:
    """Décalage de départ : sur un temps, en évitant une intro trop calme si le morceau est long."""
    beats = track.get("beats") or []
    curve = track.get("loud_curve") or []
    if track["duration"] <= duration + 2 or not beats or not curve:
        return 0.0
    room = track["duration"] - duration
    best, best_e = 0.0, -1.0
    for b in beats:
        if b > room:
            break
        if b > 30:
            break
        e = float(np.mean(curve[int(b):int(b) + 4])) if int(b) < len(curve) else 0
        if e > best_e + 0.15:
            best, best_e = b, e
    return round(best, 3)


def music_for_timeline(track: dict, duration: float, volume: float = 0.8) -> dict:
    offset = best_start(track, duration)
    return {"track_id": track["id"], "path": track["path"], "title": track["title"], "offset": offset,
            "volume": volume, "duck": True, "bpm": track.get("bpm"), "snap": True,
            "beats": [round(b - offset, 3) for b in track.get("beats", []) if offset <= b <= offset + duration + 5],
            "license": track.get("license", ""), "duration": track["duration"]}
