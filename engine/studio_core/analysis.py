"""Analyse technique des rushs (Phase 2a) : plans, images-clés, qualité, doublons, silences.

Tout est calculé localement, sur le PROXY 720p (rapide) pour l'image et sur
l'ORIGINAL pour le son. Rien n'est envoyé sur Internet.

Les seuils sont des valeurs de départ raisonnables ; ils seront ajustés sur de
vrais rushs (voir `THRESHOLDS`).
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from .config import get_settings
from .jobs import JobCancelled, JobContext, JobRunner
from .probe import MediaInfo

logging.getLogger("pyscenedetect").setLevel(logging.WARNING)

ANALYSIS_FPS = 10          # images analysées par seconde
ANALYSIS_WIDTH = 320       # largeur des images analysées / des images-clés
KEYFRAME_POSITIONS = (0.2, 0.5, 0.8)
MIN_SHOT_SECONDS = 0.6

THRESHOLDS = {
    "blur": 45.0,          # netteté (variance du laplacien) en dessous => flou
    "dark": 45.0,          # luminosité moyenne (0-255) en dessous => sombre
    "bright": 215.0,       # au-dessus => surexposé
    "clipped": 0.25,       # part de pixels brûlés au-dessus => surexposé
    "motion": 1.5,         # déplacement moyen (px/image à 320 px) au-dessus => mouvement de caméra
    "shake": 1.2,          # irrégularité du mouvement au-dessus => tremblé
    "static": 0.4,         # changement d'image en dessous => plan fixe
    "dup_hamming": 6,      # distance entre empreintes en dessous => doublon
    "silence_db": -35,     # niveau en dessous => silence
    "silence_min": 0.6,    # durée minimale d'un silence (s)
}

FLAG_LABELS = {
    "flou": "Flou",
    "sombre": "Sombre",
    "surexpose": "Surexposé",
    "mouvement": "Mouvement de caméra",
    "tremble": "Tremblé",
    "fixe": "Plan fixe",
    "doublon": "Doublon",
    "court": "Très court",
}


# ---------------------------------------------------------------- plans
def detect_shots(video: Path, duration: float, ctx: JobContext | None = None) -> list[tuple[float, float]]:
    """Découpe en plans (PySceneDetect, détecteur adaptatif)."""
    from scenedetect import AdaptiveDetector, SceneManager, open_video

    stream = open_video(str(video))
    fps = float(stream.frame_rate or 30)
    manager = SceneManager()
    manager.add_detector(AdaptiveDetector(min_scene_len=max(2, int(MIN_SHOT_SECONDS * fps))))
    step = 20.0
    t = 0.0
    while t < duration + step:
        if ctx is not None:
            ctx.check_cancelled()
            ctx.progress(0.45 * min(1.0, t / max(duration, 0.1)), "Détection des plans")
        t += step
        manager.detect_scenes(stream, end_time=t)
        if stream.position.seconds >= duration - 1e-3 and t >= duration:
            break
    scenes = manager.get_scene_list(start_in_scene=True)
    shots = [(round(a.seconds, 3), round(b.seconds, 3)) for a, b in scenes]
    if not shots:
        shots = [(0.0, round(duration, 3))]
    # le dernier plan va jusqu'à la fin réelle
    shots[-1] = (shots[-1][0], round(max(shots[-1][1], duration), 3))
    return shots


# --------------------------------------------------------- qualité d'image
@dataclass
class ShotStats:
    start: float
    end: float
    sharp: list[float] = field(default_factory=list)
    luma: list[float] = field(default_factory=list)
    clipped: list[float] = field(default_factory=list)
    shifts: list[tuple[float, float]] = field(default_factory=list)
    diffs: list[float] = field(default_factory=list)
    keyframes: list[str] = field(default_factory=list)
    key_times: list[float] = field(default_factory=list)
    mid_gray: np.ndarray | None = None

    def metrics(self) -> dict:
        def med(v: list[float]) -> float:
            return float(np.median(v)) if v else 0.0
        mags = [float(np.hypot(*s)) for s in self.shifts]
        jitter = 0.0
        if len(self.shifts) >= 3:
            arr = np.array(self.shifts)
            jitter = float(np.mean(np.linalg.norm(np.diff(arr, axis=0), axis=1)))
        return {
            "sharpness": round(med(self.sharp), 1),
            "brightness": round(med(self.luma), 1),
            "clipped": round(med(self.clipped), 3),
            "motion": round(float(np.mean(mags)) if mags else 0.0, 2),
            "shake": round(jitter, 2),
            "change": round(med(self.diffs), 2),
        }


def frame_reader(video: Path, info: MediaInfo, ctx: JobContext | None):
    """Images à 10 i/s, 320 px de large, décodées par FFmpeg (un seul passage)."""
    s = get_settings()
    w = ANALYSIS_WIDTH
    dw, dh = info.display_width or 16, info.display_height or 9
    h = int(round(w * dh / dw / 2) * 2)
    cmd = [s.ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-i", str(video), "-an",
           "-vf", f"fps={ANALYSIS_FPS},scale={w}:{h}", "-pix_fmt", "bgr24", "-f", "rawvideo", "pipe:1"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if ctx is not None:
        ctx.attach_process(proc)
    size = w * h * 3
    n = 0
    assert proc.stdout is not None
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            yield n / ANALYSIS_FPS, np.frombuffer(buf, np.uint8).reshape(h, w, 3)
            n += 1
    finally:
        proc.stdout.close()
        proc.wait()
        if ctx is not None:
            ctx.attach_process(None)


def analyze_frames(video: Path, info: MediaInfo, shots: list[tuple[float, float]], keyframe_dir: Path,
                   ctx: JobContext | None = None) -> list[ShotStats]:
    stats = [ShotStats(a, b) for a, b in shots]
    targets = []  # (temps, index plan, n° image-clé)
    for i, st in enumerate(stats):
        for k, pos in enumerate(KEYFRAME_POSITIONS):
            targets.append((st.start + (st.end - st.start) * pos, i, k))
    targets.sort()
    keyframe_dir.mkdir(parents=True, exist_ok=True)
    ti = 0
    si = 0
    prev_gray: np.ndarray | None = None
    prev_shot = -1
    duration = info.duration or 1
    for t, frame in frame_reader(video, info, ctx):
        while si < len(stats) - 1 and t >= stats[si].end:
            si += 1
        st = stats[si]
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        st.sharp.append(float(cv2.Laplacian(gray, cv2.CV_64F).var()))
        st.luma.append(float(gray.mean()))
        st.clipped.append(float((gray > 250).mean()))
        if prev_gray is not None and prev_shot == si:
            a = np.float32(prev_gray)
            b = np.float32(gray)
            (dx, dy), _resp = cv2.phaseCorrelate(a, b)
            st.shifts.append((float(dx), float(dy)))
            st.diffs.append(float(cv2.absdiff(prev_gray, gray).mean()))
        prev_gray, prev_shot = gray, si
        # images-clés : première image analysée après chaque instant cible
        while ti < len(targets) and targets[ti][0] <= t + 0.5 / ANALYSIS_FPS:
            _tt, i, k = targets[ti]
            if i <= si:
                name = f"{i:04d}_{k}.jpg"
                cv2.imwrite(str(keyframe_dir / name), frame, [cv2.IMWRITE_JPEG_QUALITY, 82])
                stats[i].keyframes.append(name)
                stats[i].key_times.append(round(t, 3))
                if k == 1:
                    stats[i].mid_gray = gray
            ti += 1
        if ctx is not None and int(t * ANALYSIS_FPS) % 25 == 0:
            ctx.check_cancelled()
            ctx.progress(0.45 + 0.45 * min(1.0, t / duration), "Analyse de la qualité")
    for st in stats:  # plans très courts sans image clé intermédiaire
        if st.mid_gray is None and st.keyframes:
            img = cv2.imread(str(keyframe_dir / st.keyframes[0]))
            if img is not None:
                st.mid_gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return stats


def flags_for(m: dict, duration: float) -> list[str]:
    T = THRESHOLDS
    flags = []
    if m["sharpness"] < T["blur"] and m["brightness"] > 20:
        flags.append("flou")
    if m["brightness"] < T["dark"]:
        flags.append("sombre")
    if m["brightness"] > T["bright"] or m["clipped"] > T["clipped"]:
        flags.append("surexpose")
    if m["shake"] > T["shake"]:
        flags.append("tremble")
    elif m["motion"] > T["motion"]:
        flags.append("mouvement")
    elif m["change"] < T["static"]:
        flags.append("fixe")
    if duration < 1.0:
        flags.append("court")
    return flags


def dhash(gray: np.ndarray) -> str:
    small = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    return f"{int(''.join('1' if b else '0' for b in bits), 2):016x}"


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


# --------------------------------------------------------------- son
def detect_silences(path: Path, duration: float) -> list[tuple[float, float]]:
    s = get_settings()
    T = THRESHOLDS
    out = subprocess.run(
        [s.ffmpeg, "-hide_banner", "-nostdin", "-i", str(path), "-map", "0:a:0", "-vn",
         "-af", f"silencedetect=n={T['silence_db']}dB:d={T['silence_min']}", "-f", "null", "-"],
        capture_output=True, text=True, errors="replace",
    )
    silences, start = [], None
    for line in out.stderr.splitlines():
        m = re.search(r"silence_start: (-?[\d.]+)", line)
        if m:
            start = max(0.0, float(m.group(1)))
        m = re.search(r"silence_end: ([\d.]+)", line)
        if m and start is not None:
            silences.append((round(start, 3), round(float(m.group(1)), 3)))
            start = None
    if start is not None:
        silences.append((round(start, 3), round(duration, 3)))
    return silences


# ------------------------------------------------------------ tâches
def _set_state(ctx: JobContext, column: str, state: str) -> None:
    assert column in {"analysis_state", "transcript_state"}
    ctx.project.db.execute(f"UPDATE media SET {column}=? WHERE id=?", (state, ctx.job["media_id"]))
    ctx.runner.bus.publish("media", project_id=ctx.project.id, media_id=ctx.job["media_id"])


def analyze_job(ctx: JobContext) -> None:
    project = ctx.project
    mid = ctx.job["media_id"]
    row = project.db.query_one("SELECT * FROM media WHERE id=?", (mid,))
    if row is None:
        raise RuntimeError("Média supprimé du projet")
    info = MediaInfo.model_validate_json(row["info_json"])
    if info.kind == "image":
        _set_state(ctx, "analysis_state", "n/a")
        return
    _set_state(ctx, "analysis_state", "running")
    try:
        duration = info.duration or 0
        if info.kind == "video":
            proxy = project.proxy_path(mid, "video")
            if not proxy.exists():
                raise RuntimeError("Proxy absent : l'analyse attend la préparation du rush")
            shots = detect_shots(proxy, duration, ctx)
            kdir = project.keyframe_dir(mid)
            for old in kdir.glob("*.jpg") if kdir.exists() else []:
                old.unlink()
            stats = analyze_frames(proxy, info, shots, kdir, ctx)
            rows = []
            for i, st in enumerate(stats):
                m = st.metrics()
                rows.append((
                    f"{mid}_{i:04d}", mid, i, st.start, st.end, json.dumps(m),
                    json.dumps(flags_for(m, st.end - st.start)),
                    json.dumps([{"file": f, "t": t} for f, t in zip(st.keyframes, st.key_times)]),
                    dhash(st.mid_gray) if st.mid_gray is not None else None,
                ))
            with project.db.transaction() as db:
                db.execute("DELETE FROM shots WHERE media_id=?", (mid,))
                for r in rows:
                    db.execute(
                        "INSERT INTO shots(id, media_id, idx, start, end, metrics_json, flags_json, keyframes_json, dhash)"
                        " VALUES (?,?,?,?,?,?,?,?,?)", r)
            update_duplicates(project)
            ctx.runner.enqueue(project, "describe", mid, priority=9)
        if info.has_audio:
            ctx.progress(0.92, "Détection des silences")
            src = Path(row["path"])
            silences = detect_silences(src, duration) if src.exists() else []
            silent = sum(b - a for a, b in silences)
            project.db.execute(
                "INSERT OR REPLACE INTO audio_analysis(media_id, silences_json, loudness_json) VALUES (?,?,?)",
                (mid, json.dumps(silences), json.dumps({"silence_ratio": round(silent / duration, 3) if duration else 0})),
            )
        n = project.db.query_one("SELECT COUNT(*) AS n FROM shots WHERE media_id=?", (mid,))["n"]
        project.db.log("media.analyze", f"{row['filename']} : {n} plan(s) analysé(s)", media_id=mid, shots=n)
    except Exception as exc:
        _set_state(ctx, "analysis_state", "pending" if ctx.interrupted else
                   ("cancelled" if isinstance(exc, JobCancelled) or ctx._cancel.is_set() else "error"))
        raise
    _set_state(ctx, "analysis_state", "done")


def update_duplicates(project) -> None:
    """Regroupe les plans visuellement quasi identiques (tous rushs confondus)."""
    rows = project.db.query("SELECT id, dhash FROM shots WHERE dhash IS NOT NULL ORDER BY media_id, idx")
    parent = {r["id"]: r["id"] for r in rows}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            if hamming(rows[i]["dhash"], rows[j]["dhash"]) <= THRESHOLDS["dup_hamming"]:
                parent[find(rows[j]["id"])] = find(rows[i]["id"])
    groups: dict[str, list[str]] = {}
    for r in rows:
        groups.setdefault(find(r["id"]), []).append(r["id"])
    with project.db.transaction() as db:
        db.execute("UPDATE shots SET dup_group=NULL")
        for root, members in groups.items():
            if len(members) > 1:
                for m in members:
                    db.execute("UPDATE shots SET dup_group=? WHERE id=?", (root, m))


def public_shot(row: dict) -> dict:
    flags = json.loads(row["flags_json"])
    if row.get("dup_group"):
        flags = [*flags, "doublon"]
    return {
        "id": row["id"], "idx": row["idx"], "start": row["start"], "end": row["end"],
        "metrics": json.loads(row["metrics_json"]), "flags": flags,
        "keyframes": json.loads(row["keyframes_json"]), "dup_group": row.get("dup_group"),
        "faces": json.loads(row.get("faces_json") or "[]"), "description": row.get("description"),
        "tags": json.loads(row.get("tags_json") or "[]"), "category": row.get("category"),
        "category_source": row.get("category_source"), "score": row.get("score"),
    }


def register(runner: JobRunner) -> None:
    runner.register("analyze", analyze_job)
