"""API locale du moteur (FastAPI). N'écoute que sur 127.0.0.1."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__, analysis, library, media_tasks, render, transcribe, vision
from .config import PROJECT_SUFFIX, get_settings
from .events import EventBus
from .jobs import JobRunner, public_job
from .probe import SUPPORTED_EXTS
from .project import Project, ProjectError, Registry, create_project

log = logging.getLogger("studio")



class CreateProject(BaseModel):
    name: str
    parent: str | None = None


class OpenProject(BaseModel):
    path: str


class Rename(BaseModel):
    name: str


class ImportBody(BaseModel):
    paths: list[str]
    recursive: bool = True


class RelinkBody(BaseModel):
    path: str


class MarksBody(BaseModel):
    mark_in: float | None = None
    mark_out: float | None = None


class State:
    def __init__(self) -> None:
        s = get_settings()
        self.settings = s
        self.bus = EventBus()
        self.runner = JobRunner(s.workers, self.bus)
        media_tasks.register(self.runner)
        library.register(self.runner)
        analysis.register(self.runner)
        transcribe.register(self.runner)
        vision.register(self.runner)
        render.register(self.runner)
        self.registry = Registry(s.data_dir)
        self.projects: dict[str, Project] = {}
        self.lock = threading.Lock()

    def open(self, path: Path) -> Project:
        root = path.expanduser().resolve()
        with self.lock:
            for p in self.projects.values():
                if p.root == root:
                    return p
            project = Project(root)
            self.projects[project.id] = project
        counts = library.verify_media(project)
        project.db.log("project.open", f"Projet ouvert ({counts['missing']} original(aux) manquant(s))", **counts)
        self.runner.attach(project)
        self.registry.remember(project)
        return project

    def get(self, project_id: str) -> Project:
        p = self.projects.get(project_id)
        if p is None:
            raise HTTPException(404, "Projet non ouvert")
        return p

    def close(self, project_id: str) -> None:
        with self.lock:
            p = self.projects.pop(project_id, None)
        if p:
            self.runner.detach(project_id)
            p.close()


def create_app() -> FastAPI:
    state = State()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        state.bus.bind_loop(asyncio.get_running_loop())
        state.runner.start()
        log.info("Moteur démarré (données : %s)", state.settings.data_dir)
        yield
        state.runner.stop()
        for pid in list(state.projects):
            state.close(pid)

    app = FastAPI(title="MY AI VIDEO STUDIO — moteur", version=__version__, lifespan=lifespan)
    app.state.studio = state
    # Protection contre le « DNS rebinding » : seules les requêtes adressées à localhost passent.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
        allow_methods=["*"], allow_headers=["*"],
    )

    # ---------------------------------------------------------------- santé
    @app.get("/api/health")
    def health():
        from .ffmpeg import capabilities
        s = state.settings
        return {"ok": True, "version": __version__, "ffmpeg": s.ffmpeg, "capabilities": capabilities(s.ffmpeg),
                "data_dir": str(s.data_dir), "projects_dir": str(s.projects_dir)}

    # ------------------------------------------------------------- projets



    @app.get("/api/projects")
    def list_projects():
        recent = state.registry.list()
        open_ids = set(state.projects)
        for r in recent:
            r["open"] = r["id"] in open_ids
        return {"recent": recent, "default_parent": str(state.settings.projects_dir)}

    @app.post("/api/projects")
    def new_project(body: CreateProject):
        if not body.name.strip():
            raise HTTPException(400, "Le nom du projet est vide")
        parent = Path(body.parent).expanduser() if body.parent else state.settings.projects_dir
        root = create_project(parent, body.name)
        project = state.open(root)
        project.db.log("project.create", f"Projet créé : {project.name}")
        return project.summary()

    @app.post("/api/projects/open")
    def open_project(body: OpenProject):
        path = Path(body.path)
        if path.name == "project.json":
            path = path.parent
        try:
            return state.open(path).summary()
        except (ProjectError, FileNotFoundError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/projects/{pid}")
    def get_project(pid: str):
        return state.get(pid).summary()

    @app.patch("/api/projects/{pid}")
    def rename_project(pid: str, body: Rename):
        p = state.get(pid)
        p.rename(body.name)
        state.registry.remember(p)
        return p.summary()

    @app.post("/api/projects/{pid}/close")
    def close_project(pid: str):
        state.close(pid)
        return {"ok": True}

    @app.post("/api/projects/forget")
    def forget_project(body: OpenProject):
        state.registry.forget(body.path)
        return {"ok": True}

    @app.get("/api/projects/{pid}/log")
    def project_log(pid: str, limit: int = 200):
        p = state.get(pid)
        return p.db.query("SELECT id, ts, level, action, message FROM oplog ORDER BY id DESC LIMIT ?", (min(limit, 2000),))

    # --------------------------------------------------------------- médias


    @app.post("/api/projects/{pid}/import")
    def import_media(pid: str, body: ImportBody):
        p = state.get(pid)
        if not body.paths:
            raise HTTPException(400, "Aucun chemin fourni")
        missing = [x for x in body.paths if not Path(x).expanduser().exists()]
        if missing:
            raise HTTPException(400, f"Introuvable : {', '.join(missing[:3])}")
        job_id = state.runner.enqueue(p, "import", payload=body.model_dump(), priority=0)
        return {"job_id": job_id}

    @app.get("/api/projects/{pid}/media")
    def list_media(pid: str):
        p = state.get(pid)
        return [library.public_media(r) for r in p.db.query("SELECT * FROM media ORDER BY imported_at, filename")]

    def _media_row(p: Project, mid: str) -> dict:
        row = p.db.query_one("SELECT * FROM media WHERE id=?", (mid,))
        if row is None:
            raise HTTPException(404, "Média inconnu")
        return row

    @app.get("/api/projects/{pid}/media/{mid}")
    def get_media(pid: str, mid: str):
        return library.public_media(_media_row(state.get(pid), mid))

    @app.delete("/api/projects/{pid}/media/{mid}")
    def delete_media(pid: str, mid: str):
        p = state.get(pid)
        try:
            library.remove_media(p, mid)
        except KeyError:
            raise HTTPException(404, "Média inconnu")
        state.bus.publish("media_removed", project_id=pid, media_id=mid)
        return {"ok": True, "original_kept": True}

    @app.post("/api/projects/{pid}/media/{mid}/relink")
    def relink_media(pid: str, mid: str, body: RelinkBody):
        p = state.get(pid)
        try:
            return library.relink(p, state.runner, mid, body.path)
        except KeyError:
            raise HTTPException(404, "Média inconnu")
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(400, str(exc))

    @app.put("/api/projects/{pid}/media/{mid}/marks")
    def put_marks(pid: str, mid: str, body: MarksBody):
        p = state.get(pid)
        try:
            marks = library.set_marks(p, mid, body.mark_in, body.mark_out)
        except KeyError:
            raise HTTPException(404, "Média inconnu")
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        state.bus.publish("media", project_id=pid, media_id=mid)
        return marks

    @app.post("/api/projects/{pid}/relink-search")
    def relink_search(pid: str, body: RelinkBody):
        p = state.get(pid)
        if not Path(body.path).expanduser().is_dir():
            raise HTTPException(400, "Dossier introuvable")
        return library.relink_search(p, state.runner, body.path)

    def _asset(path: Path, media_type: str | None = None):
        if not path.exists():
            raise HTTPException(404, "Pas encore généré")
        return FileResponse(path, media_type=media_type, headers={"Cache-Control": "no-cache"})

    @app.get("/api/projects/{pid}/media/{mid}/proxy")
    def proxy(pid: str, mid: str):
        p = state.get(pid)
        row = _media_row(p, mid)
        media_type = {"video": "video/mp4", "audio": "audio/mp4", "image": "image/jpeg"}[row["kind"]]
        return _asset(p.proxy_path(mid, row["kind"]), media_type)

    @app.get("/api/projects/{pid}/media/{mid}/poster")
    def poster(pid: str, mid: str):
        return _asset(state.get(pid).poster_path(mid), "image/jpeg")

    @app.get("/api/projects/{pid}/media/{mid}/strip")
    def strip(pid: str, mid: str):
        return _asset(state.get(pid).strip_path(mid), "image/jpeg")

    @app.get("/api/projects/{pid}/media/{mid}/waveform")
    def waveform(pid: str, mid: str):
        return _asset(state.get(pid).waveform_path(mid), "application/json")

    # ------------------------------------------------------------- analyse
    @app.get("/api/projects/{pid}/media/{mid}/analysis")
    def media_analysis(pid: str, mid: str):
        p = state.get(pid)
        row = _media_row(p, mid)
        shots = [analysis.public_shot(r) for r in
                 p.db.query("SELECT * FROM shots WHERE media_id=? ORDER BY idx", (mid,))]
        audio = p.db.query_one("SELECT * FROM audio_analysis WHERE media_id=?", (mid,))
        tr = p.db.query_one("SELECT * FROM transcripts WHERE media_id=?", (mid,))
        return {
            "state": row["analysis_state"], "transcript_state": row["transcript_state"],
            "shots": shots,
            "silences": json.loads(audio["silences_json"]) if audio else [],
            "loudness": json.loads(audio["loudness_json"]) if audio else {},
            "transcript": transcribe.public_transcript(tr),
            "flag_labels": analysis.FLAG_LABELS,
        }

    @app.get("/api/projects/{pid}/media/{mid}/keyframes/{name}")
    def keyframe(pid: str, mid: str, name: str):
        if not re.fullmatch(r"\d{4}_\d\.jpg", name):
            raise HTTPException(404, "Image inconnue")
        return _asset(state.get(pid).keyframe_dir(mid) / name, "image/jpeg")

    @app.post("/api/projects/{pid}/analyze")
    def analyze_all(pid: str):
        p = state.get(pid)
        counts = library.enqueue_analysis(p, state.runner)
        p.db.log("media.analyze", f"Analyse demandée : {counts['analyze']} rush(s), "
                 f"{counts['transcribe']} transcription(s)", **counts)
        return counts

    @app.get("/api/projects/{pid}/shots")
    def all_shots(pid: str):
        p = state.get(pid)
        return [analysis.public_shot(r) | {"media_id": r["media_id"]}
                for r in p.db.query("SELECT * FROM shots ORDER BY media_id, idx")]

    @app.get("/api/projects/{pid}/search")
    def search(pid: str, q: str):
        return transcribe.search(state.get(pid), q)

    @app.get("/api/transcription")
    def transcription_status():
        return transcribe.backend_status()

    # --------------------------------------------------------------- tâches
    @app.get("/api/projects/{pid}/jobs")
    def list_jobs(pid: str, active_only: bool = False):
        p = state.get(pid)
        where = "WHERE status IN ('pending','running','error')" if active_only else ""
        rows = p.db.query(f"SELECT * FROM jobs {where} ORDER BY created_at DESC LIMIT 500")
        return [public_job(r) for r in rows]

    @app.post("/api/projects/{pid}/jobs/{jid}/cancel")
    def cancel_job(pid: str, jid: str):
        return {"ok": state.runner.cancel(state.get(pid), jid)}

    @app.post("/api/projects/{pid}/jobs/{jid}/retry")
    def retry_job(pid: str, jid: str):
        return {"ok": state.runner.retry(state.get(pid), jid)}

    from . import routes_edit
    routes_edit.install(app, state)

    # ------------------------------------------------ navigateur de fichiers
    @app.get("/api/fs/list")
    def fs_list(path: str | None = None):
        """Explorateur de dossiers pour choisir les rushs (lecture seule, local)."""
        base = Path(path).expanduser() if path else Path.home()
        try:
            base = base.resolve()
            entries = []
            for e in sorted(base.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
                if e.name.startswith("."):
                    continue
                is_dir = e.is_dir()
                is_project = is_dir and e.name.endswith(PROJECT_SUFFIX)
                if not is_dir and e.suffix.lower() not in SUPPORTED_EXTS:
                    continue
                try:
                    size = None if is_dir else e.stat().st_size
                except OSError:
                    continue
                entries.append({"name": e.name, "path": str(e), "dir": is_dir, "project": is_project, "size": size})
        except (PermissionError, FileNotFoundError, NotADirectoryError) as exc:
            raise HTTPException(400, f"Dossier inaccessible : {exc}")
        shortcuts = [{"name": n, "path": str(Path.home() / n)} for n in ("Movies", "Desktop", "Downloads", "Pictures")
                     if (Path.home() / n).is_dir()]
        if Path("/Volumes").is_dir():  # disques externes sur macOS
            shortcuts += [{"name": v.name, "path": str(v)} for v in Path("/Volumes").iterdir() if v.is_dir()]
        return {"path": str(base), "parent": str(base.parent) if base.parent != base else None,
                "entries": entries, "home": str(Path.home()), "shortcuts": shortcuts}

    # ------------------------------------------------------------ événements
    @app.websocket("/api/events")
    async def events(ws: WebSocket):
        await ws.accept()
        q = state.bus.subscribe()
        try:
            while True:
                msg = await q.get()
                await ws.send_json(msg)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            state.bus.unsubscribe(q)

    # ------------------------------------------------- interface (mode web)
    ui = state.settings.ui_dir
    if ui and (ui / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=ui / "assets"), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            if full_path.startswith("api/"):
                return JSONResponse({"detail": "Not Found"}, status_code=404)
            candidate = (ui / full_path).resolve()
            if full_path and ui in candidate.parents and candidate.is_file():
                return FileResponse(candidate)
            # Jamais de cache pour la page : après une mise à jour, le navigateur charge la nouvelle interface.
            return FileResponse(ui / "index.html", headers={"Cache-Control": "no-store"})

    return app
