"""Transcription locale mot à mot (Phase 2a).

Moteurs, par ordre de préférence, tous gratuits et 100 % locaux :
  1. mlx-whisper  (Mac Apple Silicon : utilise la puce M, rapide)
  2. faster-whisper (autres machines, sur le processeur ; extra « whisper-cpu »)

Seul le MODÈLE est téléchargé (une fois, depuis HuggingFace) ; le son des rushs
ne quitte jamais la machine. Le texte produit sert à chercher « ce qui est dit »
et à repérer hésitations, répétitions et pauses — rien n'est coupé
automatiquement.
"""

from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import threading
import time
import unicodedata
from pathlib import Path
from typing import Callable, Protocol

import numpy as np

from .config import get_settings
from .jobs import JobCancelled, JobContext, JobRunner
from .probe import MediaInfo

SAMPLE_RATE = 16000
LANGUAGE = os.environ.get("MAVS_WHISPER_LANG", "fr")
MLX_MODEL = os.environ.get("MAVS_WHISPER_MODEL", "mlx-community/whisper-large-v3-turbo")
CPU_MODEL = os.environ.get("MAVS_WHISPER_CPU_MODEL", "large-v3-turbo")

# Amorce : incite Whisper à écrire les « euh » au lieu de les gommer.
INITIAL_PROMPT = "Euh, alors… bon, ben, voilà. Hum, en fait, on est là, euh, c'est ça."

FILLER_RE = re.compile(r"^(euh+|heu+|hum+|hm+|mmh+|mh+|bah|ben|beh|euhm)$", re.I)
PAUSE_MIN = 0.7  # secondes de blanc entre deux mots => pause
# Phrases fantômes typiques de Whisper sur du silence ou de la musique (en français).
HALLUCINATIONS = re.compile(
    r"(sous-titr|merci d'avoir regard|abonnez-vous|amara\.org|soustitreur|"
    r"merci de votre attention\W*$|^\W*merci\W*$|^\W*\.+\W*$)", re.I)

_lock = threading.Lock()   # un seul modèle en mémoire à la fois (16 Go de RAM)


class Backend(Protocol):
    name: str
    model: str

    def transcribe(self, audio: np.ndarray, on_progress: Callable[[float], None],
                   check: Callable[[], None]) -> dict: ...


# ------------------------------------------------------------ moteurs
class MLXBackend:
    name = "mlx-whisper"

    def __init__(self) -> None:
        import mlx_whisper  # noqa: F401  (vérifie la présence)
        self.model = MLX_MODEL

    def transcribe(self, audio, on_progress, check):
        import mlx_whisper
        # mlx-whisper ne donne pas d'avancement : on découpe en tranches de 10 min.
        chunk = 600 * SAMPLE_RATE
        out = {"segments": [], "language": LANGUAGE}
        for start in range(0, max(len(audio), 1), chunk):
            check()
            res = mlx_whisper.transcribe(
                audio[start:start + chunk], path_or_hf_repo=self.model, language=LANGUAGE,
                word_timestamps=True, condition_on_previous_text=False,
                initial_prompt=INITIAL_PROMPT, verbose=None, hallucination_silence_threshold=2.0,
            )
            off = start / SAMPLE_RATE
            for seg in res.get("segments", []):
                out["segments"].append(_shift(seg, off))
            on_progress(min(1.0, (start + chunk) / max(len(audio), 1)))
        return out


class FasterWhisperBackend:
    name = "faster-whisper"

    def __init__(self) -> None:
        from faster_whisper import WhisperModel
        self.model = CPU_MODEL
        self._m = WhisperModel(self.model, device="cpu", compute_type="int8")

    def transcribe(self, audio, on_progress, check):
        total = len(audio) / SAMPLE_RATE or 1
        segs, _info = self._m.transcribe(
            audio, language=LANGUAGE, word_timestamps=True, condition_on_previous_text=False,
            initial_prompt=INITIAL_PROMPT, vad_filter=False,
        )
        out = []
        for s in segs:
            check()
            out.append({
                "start": s.start, "end": s.end, "text": s.text, "avg_logprob": s.avg_logprob,
                "no_speech_prob": s.no_speech_prob, "compression_ratio": s.compression_ratio,
                "words": [{"word": w.word, "start": w.start, "end": w.end, "probability": w.probability}
                          for w in (s.words or [])],
            })
            on_progress(min(1.0, s.end / total))
        return {"segments": out, "language": LANGUAGE}


def _shift(seg: dict, off: float) -> dict:
    seg = dict(seg)
    seg["start"] = seg.get("start", 0) + off
    seg["end"] = seg.get("end", 0) + off
    seg["words"] = [{**w, "start": w["start"] + off, "end": w["end"] + off} for w in seg.get("words", [])]
    return seg


_backend: Backend | None = None
_backend_factory: Callable[[], Backend] | None = None  # remplaçable dans les tests


def set_backend_factory(factory: Callable[[], Backend] | None) -> None:
    global _backend, _backend_factory
    _backend, _backend_factory = None, factory


def get_backend() -> Backend | None:
    """Le meilleur moteur disponible sur cette machine, ou None."""
    global _backend
    if _backend is not None:
        return _backend
    if _backend_factory is not None:
        _backend = _backend_factory()
        return _backend
    candidates = []
    if platform.system() == "Darwin" and platform.machine() == "arm64":
        candidates.append(MLXBackend)
    candidates.append(FasterWhisperBackend)
    for cls in candidates:
        try:
            _backend = cls()
            return _backend
        except ImportError:
            continue
    return None


def backend_status() -> dict:
    """Pour l'interface : quel moteur sera utilisé (sans charger le modèle)."""
    import importlib.util
    mlx = platform.system() == "Darwin" and platform.machine() == "arm64" and importlib.util.find_spec("mlx_whisper")
    if _backend_factory is not None:
        return {"available": True, "engine": "test", "model": "test"}
    if mlx:
        return {"available": True, "engine": "mlx-whisper", "model": MLX_MODEL, "downloaded": _hf_cached(MLX_MODEL)}
    if importlib.util.find_spec("faster_whisper"):
        return {"available": True, "engine": "faster-whisper", "model": CPU_MODEL,
                "downloaded": _hf_cached(f"Systran/faster-whisper-{CPU_MODEL}") or _hf_cached(f"mobiuslabsgmbh/faster-whisper-{CPU_MODEL}")}
    return {"available": False, "engine": None, "model": None}


def _hf_cached(repo: str) -> bool:
    base = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub"
    return (base / ("models--" + repo.replace("/", "--"))).exists()


# ------------------------------------------------------- post-traitement
def _norm(word: str) -> str:
    w = unicodedata.normalize("NFKD", word.lower())
    w = "".join(c for c in w if not unicodedata.combining(c))
    return re.sub(r"[^\w']+", "", w)


def clean_segments(raw: list[dict]) -> list[dict]:
    """Écarte les segments douteux (hallucinations, silence) et normalise les mots."""
    out = []
    for seg in raw:
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        if seg.get("no_speech_prob", 0) > 0.6 and seg.get("avg_logprob", 0) < -1.0:
            continue
        if seg.get("compression_ratio", 0) > 2.4:  # boucle « la la la la… »
            continue
        if HALLUCINATIONS.search(text):
            continue
        words = []
        for w in seg.get("words", []):
            token = (w.get("word") or "").strip()
            if not token:
                continue
            words.append({"w": token, "s": round(float(w["start"]), 3), "e": round(float(w["end"]), 3),
                          "p": round(float(w.get("probability", 1.0)), 3)})
        out.append({"start": round(float(seg["start"]), 3), "end": round(float(seg["end"]), 3),
                    "text": text, "words": words})
    return out


def find_markers(segments: list[dict]) -> list[dict]:
    """Hésitations, répétitions et pauses — à titre indicatif, rien n'est coupé."""
    markers = []
    prev = None
    for seg in segments:
        for w in seg["words"]:
            n = _norm(w["w"])
            if FILLER_RE.match(n):
                markers.append({"type": "hesitation", "start": w["s"], "end": w["e"], "text": w["w"]})
            elif prev is not None and n and n == _norm(prev["w"]) and w["s"] - prev["e"] < 1.0:
                markers.append({"type": "repetition", "start": prev["s"], "end": w["e"],
                                "text": f"{prev['w']} {w['w']}"})
            if prev is not None and w["s"] - prev["e"] >= PAUSE_MIN:
                markers.append({"type": "pause", "start": prev["e"], "end": w["s"],
                                "text": f"{w['s'] - prev['e']:.1f} s"})
            prev = w
    markers.sort(key=lambda m: m["start"])
    return markers


def load_audio(path: Path, ctx: JobContext | None = None) -> np.ndarray:
    s = get_settings()
    proc = subprocess.Popen(
        [s.ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0", "-vn",
         "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "pipe:1"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if ctx is not None:
        ctx.attach_process(proc)
    try:
        data, err = proc.communicate()
    finally:
        if ctx is not None:
            ctx.attach_process(None)
    if proc.returncode != 0:
        raise RuntimeError(f"Lecture du son impossible : {err.decode(errors='replace')[-300:]}")
    return np.frombuffer(data, np.float32).copy()


# -------------------------------------------------------------- tâche
def _set_state(ctx: JobContext, state: str) -> None:
    ctx.project.db.execute("UPDATE media SET transcript_state=? WHERE id=?", (state, ctx.job["media_id"]))
    ctx.runner.bus.publish("media", project_id=ctx.project.id, media_id=ctx.job["media_id"])


def transcribe_job(ctx: JobContext) -> None:
    project = ctx.project
    mid = ctx.job["media_id"]
    row = project.db.query_one("SELECT * FROM media WHERE id=?", (mid,))
    if row is None:
        raise RuntimeError("Média supprimé du projet")
    info = MediaInfo.model_validate_json(row["info_json"])
    if not info.has_audio:
        _set_state(ctx, "none")
        return
    status = backend_status()
    if not status["available"]:
        _set_state(ctx, "unavailable")
        project.db.log("media.transcribe", "Aucun moteur de transcription installé", level="warning", media_id=mid)
        return
    src = Path(row["path"])
    if not src.exists():
        raise FileNotFoundError(f"Original introuvable : {src}")
    _set_state(ctx, "running")
    try:
        ctx.progress(0.01, "Lecture du son")
        audio = load_audio(src, ctx)
        ctx.check_cancelled()
        if len(audio) < SAMPLE_RATE // 2:  # moins d'une demi-seconde de son
            project.db.execute("DELETE FROM transcripts WHERE media_id=?", (mid,))
            _set_state(ctx, "done")
            return
        if status.get("downloaded") is False:
            ctx.progress(0.02, "Téléchargement du modèle Whisper (≈1,6 Go, une seule fois)…")
        else:
            ctx.progress(0.02, "Chargement du modèle Whisper")
        with _lock:
            ctx.check_cancelled()
            backend = get_backend()
            if backend is None:
                _set_state(ctx, "unavailable")
                return
            ctx.progress(0.05, "Transcription en cours")
            t0 = time.monotonic()
            raw = backend.transcribe(audio, lambda p: ctx.progress(0.05 + 0.93 * p, "Transcription en cours"),
                                     ctx.check_cancelled)
        segments = clean_segments(raw.get("segments", []))
        text = " ".join(s["text"] for s in segments)
        project.db.execute(
            "INSERT OR REPLACE INTO transcripts(media_id, language, model, text, segments_json, created_at)"
            " VALUES (?,?,?,?,?,?)",
            (mid, raw.get("language") or LANGUAGE, f"{backend.name}:{backend.model}", text,
             json.dumps(segments, ensure_ascii=False), time.time()))
        words = sum(len(s["words"]) for s in segments)
        project.db.log("media.transcribe", f"{row['filename']} : {words} mot(s) transcrit(s) en "
                       f"{time.monotonic() - t0:.0f} s", media_id=mid, words=words, engine=backend.name)
    except Exception as exc:
        _set_state(ctx, "pending" if ctx.interrupted else
                   ("cancelled" if isinstance(exc, JobCancelled) or ctx._cancel.is_set() else "error"))
        raise
    _set_state(ctx, "done")
    # la parole compte dans le score des plans : on le recalcule (sans refaire la description IA)
    m = project.db.query_one("SELECT vision_state FROM media WHERE id=?", (mid,))
    if m and m["vision_state"] == "done":
        ctx.runner.enqueue(project, "describe", mid, payload={"rescore": True}, priority=9)


def public_transcript(row: dict | None) -> dict | None:
    if row is None:
        return None
    segments = json.loads(row["segments_json"])
    return {"language": row["language"], "model": row["model"], "text": row["text"],
            "segments": segments, "markers": find_markers(segments), "created_at": row["created_at"]}


def search(project, query: str, limit: int = 100) -> list[dict]:
    """Recherche dans ce qui est dit (insensible aux accents et à la casse)."""
    terms = [_norm(t) for t in query.split() if _norm(t)]
    if not terms:
        return []
    hits = []
    rows = project.db.query(
        "SELECT t.media_id, t.segments_json, m.filename FROM transcripts t JOIN media m ON m.id=t.media_id")
    for r in rows:
        for seg in json.loads(r["segments_json"]):
            norm_words = [_norm(w["w"]) for w in seg["words"]] or [_norm(w) for w in seg["text"].split()]
            if all(any(t in w for w in norm_words) for t in terms):
                hits.append({"media_id": r["media_id"], "filename": r["filename"],
                             "start": seg["start"], "end": seg["end"], "text": seg["text"]})
                if len(hits) >= limit:
                    return hits
    return hits


def register(runner: JobRunner) -> None:
    runner.register("transcribe", transcribe_job)
