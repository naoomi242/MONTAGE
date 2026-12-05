"""File de tâches persistante.

Les tâches sont stockées dans la base du projet : si l'application est fermée
ou plante, les tâches « running » repassent en « pending » à la réouverture du
projet et reprennent. Chaque tâche écrit dans un fichier temporaire puis le
renomme : un résultat partiel n'est jamais pris pour un résultat terminé.
"""

from __future__ import annotations

import json
import logging
import subprocess
import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from typing import Callable

from .events import EventBus
from .project import Project

log = logging.getLogger("studio.jobs")

MAX_ATTEMPTS = 2


class JobCancelled(Exception):
    pass


@dataclass
class JobContext:
    project: Project
    job: dict
    runner: "JobRunner"
    _cancel: threading.Event = field(default_factory=threading.Event)
    _proc: subprocess.Popen | None = None
    _last_emit: float = 0.0
    interrupted: bool = False

    @property
    def payload(self) -> dict:
        return json.loads(self.job.get("payload_json") or "{}")

    def progress(self, value: float, message: str | None = None) -> None:
        value = max(0.0, min(1.0, value))
        now = time.monotonic()
        if now - self._last_emit < 0.25 and value < 1.0:
            return
        self._last_emit = now
        self.project.db.execute(
            "UPDATE jobs SET progress=?, message=COALESCE(?, message) WHERE id=?",
            (value, message, self.job["id"]),
        )
        self.runner.emit_job(self.project, self.job["id"])

    def check_cancelled(self) -> None:
        if self._cancel.is_set():
            raise JobCancelled()

    def attach_process(self, proc: subprocess.Popen | None) -> None:
        self._proc = proc
        if proc is not None and self._cancel.is_set():
            proc.kill()

    def cancel(self) -> None:
        self._cancel.set()
        if self._proc is not None and self._proc.poll() is None:
            self._proc.kill()


Handler = Callable[[JobContext], None]


class JobRunner:
    def __init__(self, workers: int, bus: EventBus):
        self.workers = workers
        self.bus = bus
        self.handlers: dict[str, Handler] = {}
        self._projects: dict[str, Project] = {}
        self._active: dict[str, JobContext] = {}
        self._cv = threading.Condition()
        self._stop = False
        self._threads: list[threading.Thread] = []

    # --- cycle de vie -----------------------------------------------------
    def register(self, job_type: str, handler: Handler) -> None:
        self.handlers[job_type] = handler

    def start(self) -> None:
        for i in range(self.workers):
            t = threading.Thread(target=self._loop, name=f"job-worker-{i}", daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self, timeout: float = 5.0) -> None:
        with self._cv:
            self._stop = True
            for ctx in self._active.values():
                ctx.interrupted = True  # arrêt de l'app : la tâche reprendra, elle n'est pas annulée
                ctx.cancel()
            self._cv.notify_all()
        for t in self._threads:
            t.join(timeout)

    def attach(self, project: Project) -> None:
        """Projet ouvert : ses tâches interrompues reprennent."""
        resumed = project.db.execute(
            "UPDATE jobs SET status='pending', message='Reprise après interruption' WHERE status='running'"
        ).rowcount
        if resumed:
            project.db.log("jobs.resume", f"{resumed} tâche(s) reprise(s) après interruption", count=resumed)
        with self._cv:
            self._projects[project.id] = project
            self._cv.notify_all()

    def detach(self, project_id: str) -> None:
        with self._cv:
            self._projects.pop(project_id, None)
            for ctx in list(self._active.values()):
                if ctx.project.id == project_id:
                    ctx.interrupted = True
                    ctx.cancel()

    # --- API --------------------------------------------------------------
    def enqueue(self, project: Project, job_type: str, media_id: str | None = None,
                payload: dict | None = None, priority: int = 5) -> str:
        if job_type not in self.handlers:
            raise ValueError(f"Type de tâche inconnu : {job_type}")
        job_id = uuid.uuid4().hex
        project.db.execute(
            "INSERT INTO jobs(id, type, media_id, payload_json, status, priority, created_at) VALUES (?,?,?,?,?,?,?)",
            (job_id, job_type, media_id, json.dumps(payload or {}), "pending", priority, time.time()),
        )
        self.emit_job(project, job_id)
        with self._cv:
            self._cv.notify()
        return job_id

    def cancel(self, project: Project, job_id: str) -> bool:
        cur = project.db.execute(
            "UPDATE jobs SET status='cancelled', finished_at=? WHERE id=? AND status IN ('pending','running')",
            (time.time(), job_id),
        )
        with self._cv:
            ctx = self._active.get(job_id)
            if ctx:
                ctx.cancel()
        self.emit_job(project, job_id)
        return cur.rowcount > 0

    def retry(self, project: Project, job_id: str) -> bool:
        cur = project.db.execute(
            "UPDATE jobs SET status='pending', progress=0, error=NULL, attempts=0, message=NULL, finished_at=NULL "
            "WHERE id=? AND status IN ('error','cancelled')",
            (job_id,),
        )
        self.emit_job(project, job_id)
        with self._cv:
            self._cv.notify()
        return cur.rowcount > 0

    def emit_job(self, project: Project, job_id: str) -> None:
        row = project.db.query_one("SELECT * FROM jobs WHERE id=?", (job_id,))
        if row:
            self.bus.publish("job", project_id=project.id, job=public_job(row))

    def wait_idle(self, project: Project, timeout: float = 120.0) -> bool:
        """Utilisé par les tests et les scripts : attend la fin de toutes les tâches."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            row = project.db.query_one(
                "SELECT COUNT(*) AS n FROM jobs WHERE status IN ('pending','running')"
            )
            if row and row["n"] == 0:
                return True
            time.sleep(0.1)
        return False

    # --- boucle des workers ----------------------------------------------
    def _claim(self) -> JobContext | None:
        for project in list(self._projects.values()):
            with project.db.transaction() as db:
                row = db.query_one(
                    "SELECT * FROM jobs WHERE status='pending' ORDER BY priority, created_at LIMIT 1"
                )
                if not row:
                    continue
                db.execute(
                    "UPDATE jobs SET status='running', started_at=?, attempts=attempts+1, error=NULL WHERE id=?",
                    (time.time(), row["id"]),
                )
                row["status"] = "running"
            return JobContext(project=project, job=row, runner=self)
        return None

    def _loop(self) -> None:
        while True:
            with self._cv:
                if self._stop:
                    return
                ctx = self._claim()
                if ctx is None:
                    self._cv.wait(timeout=1.0)
                    continue
                self._active[ctx.job["id"]] = ctx
            self.emit_job(ctx.project, ctx.job["id"])
            self._run(ctx)
            with self._cv:
                self._active.pop(ctx.job["id"], None)

    def _run(self, ctx: JobContext) -> None:
        project, job = ctx.project, ctx.job
        handler = self.handlers.get(job["type"])
        try:
            if handler is None:
                raise RuntimeError(f"Aucun gestionnaire pour {job['type']}")
            handler(ctx)
            ctx.check_cancelled()
            project.db.execute(
                "UPDATE jobs SET status='done', progress=1, finished_at=? WHERE id=? AND status='running'",
                (time.time(), job["id"]),
            )
        except Exception as exc:  # noqa: BLE001 — toute erreur est enregistrée
            if ctx.interrupted:
                project.db.execute(
                    "UPDATE jobs SET status='pending', progress=0, message='Interrompue, reprendra' WHERE id=?",
                    (job["id"],),
                )
            elif isinstance(exc, JobCancelled) or ctx._cancel.is_set():
                project.db.execute(
                    "UPDATE jobs SET status='cancelled', finished_at=? WHERE id=?", (time.time(), job["id"])
                )
            else:
                attempts = (job.get("attempts") or 0) + 1
                status = "pending" if attempts < MAX_ATTEMPTS and _is_transient(exc) else "error"
                msg = str(exc) or exc.__class__.__name__
                log.error("Tâche %s (%s) en échec : %s", job["id"], job["type"], msg)
                project.db.execute(
                    "UPDATE jobs SET status=?, error=?, finished_at=? WHERE id=?",
                    (status, msg[:2000], time.time(), job["id"]),
                )
                project.db.log(
                    f"job.{job['type']}", f"Échec : {msg[:300]}", level="error",
                    job_id=job["id"], media_id=job.get("media_id"), trace=traceback.format_exc()[-4000:],
                )
        self.emit_job(project, job["id"])


def _is_transient(exc: Exception) -> bool:
    return isinstance(exc, (OSError, subprocess.TimeoutExpired)) and not isinstance(exc, FileNotFoundError)


def public_job(row: dict) -> dict:
    keys = ("id", "type", "media_id", "status", "progress", "message", "error", "attempts",
            "created_at", "started_at", "finished_at")
    return {k: row.get(k) for k in keys}
