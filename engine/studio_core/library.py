"""Bibliothèque média : import (par référence), vérification et reliaison des originaux."""

from __future__ import annotations

import json
import shutil
import os
import time
import uuid
from pathlib import Path

from .config import PROJECT_SUFFIX, get_settings
from .fingerprint import quick_fingerprint
from .jobs import JobContext, JobRunner
from .probe import SUPPORTED_EXTS, ProbeError, probe
from .project import Project

MAX_FILES_PER_IMPORT = 5000


def _is_ignored(p: Path) -> bool:
    name = p.name
    return name.startswith(".") or name.startswith("._")


def collect_files(paths: list[str], recursive: bool = True) -> list[Path]:
    out: list[Path] = []
    seen: set[Path] = set()
    for raw in paths:
        p = Path(raw).expanduser()
        if not p.exists():
            continue
        if p.is_file():
            cands = [p]
        elif recursive:
            cands = []
            for dirpath, dirnames, filenames in os.walk(p):
                dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and not d.endswith(PROJECT_SUFFIX))
                cands.extend(Path(dirpath) / f for f in sorted(filenames))
        else:
            cands = sorted(c for c in p.iterdir() if c.is_file())
        for c in cands:
            if _is_ignored(c) or c.suffix.lower() not in SUPPORTED_EXTS:
                continue
            r = c.resolve()
            if r not in seen:
                seen.add(r)
                out.append(r)
        if len(out) > MAX_FILES_PER_IMPORT:
            break
    return out[:MAX_FILES_PER_IMPORT]


def import_job(ctx: JobContext) -> None:
    project = ctx.project
    payload = ctx.payload
    files = collect_files(payload.get("paths", []), payload.get("recursive", True))
    s = get_settings()
    added = dup = failed = 0
    for i, f in enumerate(files):
        ctx.check_cancelled()
        ctx.progress(i / max(1, len(files)), f"Analyse de {f.name}")
        if project.root in f.parents:
            continue  # jamais importer un fichier du projet lui-même
        try:
            st = f.stat()
            fp = quick_fingerprint(f)
            existing = project.db.query_one("SELECT id, path, status FROM media WHERE fingerprint=?", (fp,))
            if existing:
                dup += 1
                if existing["status"] != "ok" and existing["path"] != str(f):
                    _relink(project, ctx.runner, existing["id"], f, st.st_mtime)
                continue
            info = probe(f, s.ffprobe)
        except (ProbeError, OSError) as exc:
            failed += 1
            project.db.log("media.import", f"Ignoré : {f.name} — {exc}", level="warning", path=str(f))
            continue
        media_id = uuid.uuid4().hex[:16]
        na = "n/a"
        project.db.execute(
            "INSERT INTO media(id, path, filename, kind, fingerprint, size_bytes, mtime, info_json, status,"
            " proxy_state, poster_state, strip_state, waveform_state, analysis_state, transcript_state, imported_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                media_id, str(f), f.name, info.kind, fp, st.st_size, st.st_mtime, info.model_dump_json(), "ok",
                "pending",
                na if info.kind == "audio" else "pending",
                "pending" if info.kind == "video" else na,
                "pending" if info.has_audio else na,
                na if info.kind == "image" else "pending",
                "pending" if info.has_audio else na,
                time.time(),
            ),
        )
        added += 1
        _enqueue_derivatives(project, ctx.runner, media_id, info.kind, info.has_audio)
        ctx.runner.bus.publish("media", project_id=project.id, media_id=media_id)
    msg = f"{added} importé(s), {dup} déjà présent(s), {failed} illisible(s)"
    project.db.log("media.import", msg, added=added, duplicates=dup, failed=failed, files=len(files))
    project.touch()
    ctx.progress(1.0, msg)


def _enqueue_derivatives(project: Project, runner: JobRunner, media_id: str, kind: str, has_audio: bool) -> None:
    if kind != "audio":
        runner.enqueue(project, "poster", media_id, priority=1)
    if has_audio:
        runner.enqueue(project, "waveform", media_id, priority=3)
    runner.enqueue(project, "proxy", media_id, priority=4)
    if kind == "audio":
        runner.enqueue(project, "analyze", media_id, priority=7)  # vidéo : lancée après le proxy
    if has_audio:
        runner.enqueue(project, "transcribe", media_id, priority=8)


def enqueue_analysis(project: Project, runner: JobRunner, media_id: str | None = None) -> dict:
    """(Re)lance l'analyse et la transcription des médias qui ne l'ont pas encore.

    Sert aussi aux projets créés avant la Phase 2. Ne double jamais une tâche en attente.
    """
    busy = {(r["type"], r["media_id"]) for r in project.db.query(
        "SELECT type, media_id FROM jobs WHERE status IN ('pending','running')")}
    todo = ("pending", "error", "cancelled", "unavailable")
    sql = "SELECT * FROM media WHERE status='ok'" + (" AND id=?" if media_id else "")
    counts = {"analyze": 0, "transcribe": 0}
    for row in project.db.query(sql, (media_id,) if media_id else ()):
        info = json.loads(row["info_json"])
        mid = row["id"]
        if row["kind"] == "image":
            continue
        ready = row["kind"] == "audio" or row["proxy_state"] == "done"
        if ready and row["analysis_state"] in todo and ("analyze", mid) not in busy:
            runner.enqueue(project, "analyze", mid, priority=7)
            counts["analyze"] += 1
        elif row["kind"] == "video" and row["proxy_state"] in ("error", "cancelled") and ("proxy", mid) not in busy:
            runner.enqueue(project, "proxy", mid, priority=4)  # l'analyse suivra le proxy
            counts["analyze"] += 1
        if (row["kind"] == "video" and row["analysis_state"] == "done" and row.get("vision_state", "pending") in todo
                and ("describe", mid) not in busy and ("analyze", mid) not in busy):
            runner.enqueue(project, "describe", mid, priority=9)
            counts["analyze"] += 1
        if info.get("has_audio") and row["transcript_state"] in todo and ("transcribe", mid) not in busy:
            runner.enqueue(project, "transcribe", mid, priority=8)
            counts["transcribe"] += 1
    return counts


def verify_media(project: Project) -> dict:
    """À l'ouverture : chaque original est-il toujours là et inchangé ?

    On compare taille + date de modification ; l'empreinte n'est recalculée que si
    elles diffèrent (évite de relire des Go à chaque ouverture).
    """
    counts = {"ok": 0, "missing": 0, "changed": 0}
    for row in project.db.query("SELECT id, path, size_bytes, mtime, fingerprint, status FROM media"):
        p = Path(row["path"])
        status = "ok"
        if not p.exists():
            status = "missing"
        else:
            st = p.stat()
            if st.st_size != row["size_bytes"] or abs(st.st_mtime - row["mtime"]) > 1e-3:
                status = "ok" if quick_fingerprint(p) == row["fingerprint"] else "changed"
                if status == "ok":
                    project.db.execute("UPDATE media SET mtime=? WHERE id=?", (st.st_mtime, row["id"]))
        if status != row["status"]:
            project.db.execute("UPDATE media SET status=? WHERE id=?", (status, row["id"]))
            project.db.log("media.verify", f"{p.name} : {status}", media_id=row["id"], status=status)
        counts[status] += 1
    return counts


def _relink(project: Project, runner: JobRunner, media_id: str, new_path: Path, mtime: float) -> None:
    project.db.execute("UPDATE media SET path=?, filename=?, mtime=?, status='ok' WHERE id=?",
                       (str(new_path), new_path.name, mtime, media_id))
    project.db.log("media.relink", f"Relié à {new_path}", media_id=media_id, path=str(new_path))
    row = project.db.query_one("SELECT * FROM media WHERE id=?", (media_id,))
    if row:
        for col, job in (("proxy_state", "proxy"), ("poster_state", "poster"), ("waveform_state", "waveform")):
            if row[col] in ("error", "pending"):
                runner.enqueue(project, job, media_id, priority=4)
        enqueue_analysis(project, runner, media_id)
    runner.bus.publish("media", project_id=project.id, media_id=media_id)


def relink(project: Project, runner: JobRunner, media_id: str, new_path: str) -> dict:
    row = project.db.query_one("SELECT * FROM media WHERE id=?", (media_id,))
    if row is None:
        raise KeyError(media_id)
    p = Path(new_path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(str(p))
    if quick_fingerprint(p) != row["fingerprint"]:
        raise ValueError("Ce fichier n'est pas le même que l'original (empreinte différente).")
    _relink(project, runner, media_id, p, p.stat().st_mtime)
    return {"relinked": 1}


def relink_search(project: Project, runner: JobRunner, folder: str) -> dict:
    """Cherche dans un dossier les originaux manquants (même taille puis même empreinte)."""
    missing = project.db.query("SELECT id, size_bytes, fingerprint FROM media WHERE status!='ok'")
    by_size: dict[int, list[dict]] = {}
    for m in missing:
        by_size.setdefault(m["size_bytes"], []).append(m)
    found = 0
    if by_size:
        for f in collect_files([folder], recursive=True):
            cands = by_size.get(f.stat().st_size)
            if not cands:
                continue
            fp = quick_fingerprint(f)
            for m in cands:
                if m["fingerprint"] == fp:
                    _relink(project, runner, m["id"], f, f.stat().st_mtime)
                    cands.remove(m)
                    found += 1
                    break
    return {"relinked": found, "still_missing": len(missing) - found}


def remove_media(project: Project, media_id: str) -> None:
    """Retire le média du PROJET. L'original n'est jamais supprimé ; seuls les caches le sont."""
    row = project.db.query_one("SELECT kind FROM media WHERE id=?", (media_id,))
    if row is None:
        raise KeyError(media_id)
    project.db.execute("UPDATE jobs SET status='cancelled' WHERE media_id=? AND status='pending'", (media_id,))
    project.db.execute("DELETE FROM media WHERE id=?", (media_id,))
    for table in ("shots", "audio_analysis", "transcripts"):
        project.db.execute(f"DELETE FROM {table} WHERE media_id=?", (media_id,))
    kdir = project.keyframe_dir(media_id)
    if kdir.is_dir():
        shutil.rmtree(kdir, ignore_errors=True)
    for p in (project.proxy_path(media_id, row["kind"]), project.poster_path(media_id),
              project.strip_path(media_id), project.waveform_path(media_id)):
        p.unlink(missing_ok=True)
    project.db.log("media.remove", "Média retiré du projet (original conservé)", media_id=media_id)


def public_media(row: dict) -> dict:
    info = json.loads(row["info_json"])
    return {
        "id": row["id"],
        "path": row["path"],
        "filename": row["filename"],
        "kind": row["kind"],
        "status": row["status"],
        "size_bytes": row["size_bytes"],
        "imported_at": row["imported_at"],
        "info": info,
        "marks": json.loads(row.get("marks_json") or "{}"),
        "assets": {
            "proxy": row["proxy_state"],
            "poster": row["poster_state"],
            "strip": row["strip_state"],
            "waveform": row["waveform_state"],
            "analysis": row.get("analysis_state", "pending"),
            "transcript": row.get("transcript_state", "pending"),
            "vision": row.get("vision_state", "pending") if row["kind"] == "video" else "n/a",
        },
    }


def register(runner: JobRunner) -> None:
    runner.register("import", import_job)


def set_marks(project: Project, media_id: str, mark_in: float | None, mark_out: float | None) -> dict:
    """Points d'entrée/sortie d'un rush (métadonnée du projet, l'original n'est pas touché)."""
    row = project.db.query_one("SELECT info_json FROM media WHERE id=?", (media_id,))
    if row is None:
        raise KeyError(media_id)
    duration = json.loads(row["info_json"]).get("duration") or 0
    def clamp(v: float | None) -> float | None:
        return None if v is None else round(max(0.0, min(float(v), duration)), 3)
    marks = {"in": clamp(mark_in), "out": clamp(mark_out)}
    if marks["in"] is not None and marks["out"] is not None and marks["out"] <= marks["in"]:
        raise ValueError("Le point de sortie doit être après le point d'entrée.")
    project.db.execute("UPDATE media SET marks_json=? WHERE id=?", (json.dumps(marks), media_id))
    project.touch()
    return marks
