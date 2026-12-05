"""Routes de l'API : montage, rendu, export, musique, tendances, profils, IA locale."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import chat, director, llm, music, profiles, render, trends, vision
from . import timeline as T
from .jobs import JobContext


class AutoEditBody(BaseModel):
    name: str = "Montage"
    target: float = 90
    intensity: str | None = None
    ratio: str = "16:9"
    profile_id: str | None = None
    music_mode: str = "auto"
    track_id: str | None = None
    title: str | None = None
    brief: str | None = None
    use_ai: bool = True


class OpsBody(BaseModel):
    ops: list[dict]
    message: str = "Modification"


class ChatBody(BaseModel):
    text: str


class NBody(BaseModel):
    n: int
    label: str | None = None


class VariantBody(BaseModel):
    ratio: str
    name: str | None = None


class ExportBody(BaseModel):
    presets: list[str]
    with_music: bool = True
    version: int | None = None


class PathsBody(BaseModel):
    paths: list[str]


class AnyBody(BaseModel):
    model_config = {"extra": "allow"}


class ModelBody(BaseModel):
    model: str


class YtBody(BaseModel):
    key: str | None = None
    region: str = "FR"


def autoedit_job(ctx: JobContext) -> None:
    ctx.progress(0.05, "Choix des plans et construction du récit")
    opts = dict(ctx.payload)
    tl = director.build(ctx.project, opts)
    store = T.Store(ctx.project)
    tid = store.create(tl, "Montage automatique", author="ia")
    if tl.get("music"):
        music.mark_used(tl["music"]["track_id"])
    ctx.project.db.execute("UPDATE jobs SET payload_json=? WHERE id=?",
                           (json.dumps({**opts, "timeline_id": tid}), ctx.job["id"]))
    ctx.runner.bus.publish("timeline", project_id=ctx.project.id, timeline_id=tid)
    ctx.runner.enqueue(ctx.project, "preview", payload={"timeline_id": tid, "version": 1}, priority=2)
    ctx.progress(1.0, f"Montage « {tl['name']} » prêt : {len(tl['clips'])} plans")


def install(app: FastAPI, state: Any) -> None:
    runner = state.runner
    runner.register("autoedit", autoedit_job)

    def P(pid: str):
        return state.get(pid)

    def store(pid: str) -> T.Store:
        return T.Store(P(pid))

    def _get(pid: str, tid: str, n: int | None = None):
        try:
            return store(pid).get(tid, n)
        except KeyError:
            raise HTTPException(404, "Montage introuvable")

    def full(pid: str, tid: str, n: int | None = None) -> dict:
        tl, meta = _get(pid, tid, n)
        st = store(pid)
        p = P(pid)
        prev = render.preview_path(p, tid, meta["version"])
        mm = st.media_map()
        return {"timeline": tl, "meta": {k: meta[k] for k in ("id", "name", "head", "version", "parent_id", "variant",
                                                               "message", "label")},
                "layout": T.layout(tl), "duration": T.total_duration(tl), "versions": st.versions(tid),
                "max_version": max((v["n"] for v in st.versions(tid)), default=1),
                "preview": prev.exists(), "media": {k: {"filename": v["filename"], "duration": v["duration"]}
                                                    for k, v in mm.items()}}

    def publish(pid: str, tid: str) -> None:
        state.bus.publish("timeline", project_id=pid, timeline_id=tid)

    # ------------------------------------------------------------ IA locale
    @app.get("/api/ai/status")
    def ai_status():
        return llm.status()

    @app.post("/api/ai/pull")
    def ai_pull(body: ModelBody):
        if not llm.status()["ollama"]:
            raise HTTPException(400, "Ollama n'est pas lancé sur ce Mac (voir les instructions).")
        try:
            return {"started": llm.start_pull(body.model, state.bus.publish)}
        except ValueError as exc:
            raise HTTPException(400, str(exc))

    # ------------------------------------------------------------- profils
    @app.get("/api/profiles")
    def get_profiles():
        return {**profiles.list_profiles(), "looks": profiles.LOOKS, "transitions": profiles.TRANSITIONS,
                "intensities": profiles.INTENSITIES}

    @app.post("/api/profiles")
    def new_profile(body: AnyBody):
        try:
            return profiles.save_profile(None, body.model_dump())
        except ValueError as exc:
            raise HTTPException(400, str(exc))

    @app.patch("/api/profiles/{prid}")
    def edit_profile(prid: str, body: AnyBody):
        try:
            return profiles.save_profile(prid, body.model_dump())
        except KeyError:
            raise HTTPException(404, "Profil introuvable")
        except ValueError as exc:
            raise HTTPException(400, str(exc))

    @app.delete("/api/profiles/{prid}")
    def del_profile(prid: str):
        profiles.delete_profile(prid)
        return {"ok": True}

    @app.post("/api/profiles/{prid}/default")
    def default_profile(prid: str):
        try:
            profiles.set_default(prid)
        except KeyError:
            raise HTTPException(404, "Profil introuvable")
        return {"ok": True}

    @app.post("/api/profiles/{prid}/reset-learning")
    def reset_learning(prid: str):
        profiles.reset_learning(prid)
        return {"ok": True}

    # ------------------------------------------------------------- musique
    music_busy = threading.Lock()

    @app.get("/api/music")
    def music_list():
        return {"tracks": music.list_tracks(), "busy": music_busy.locked()}

    @app.post("/api/music/add")
    def music_add(body: PathsBody):
        if music_busy.locked():
            raise HTTPException(409, "Une analyse de musiques est déjà en cours")

        def run():
            with music_busy:
                state.bus.publish("music", state="running", message="Analyse des musiques…")
                res = music.add_paths(body.paths, lambda p, n: state.bus.publish(
                    "music", state="running", progress=p, message=f"Analyse : {n}"))
                state.bus.publish("music", state="done", **res)
        threading.Thread(target=run, daemon=True).start()
        return {"started": True}

    @app.patch("/api/music/{mid}")
    def music_edit(mid: str, body: AnyBody):
        try:
            return music.update_track(mid, body.model_dump())
        except KeyError:
            raise HTTPException(404, "Morceau introuvable")

    @app.delete("/api/music/{mid}")
    def music_del(mid: str):
        music.remove_track(mid)
        return {"ok": True}

    @app.get("/api/music/{mid}/audio")
    def music_audio(mid: str):
        t = music.get_track(mid)
        if t is None or not Path(t["path"]).exists():
            raise HTTPException(404, "Fichier introuvable")
        return FileResponse(t["path"])

    @app.get("/api/music/suggest")
    def music_suggest(intensity: str = "balanced", duration: float = 90, limit: int = 5):
        return music.suggest(intensity, duration, limit)

    # ----------------------------------------------------------- tendances
    @app.get("/api/trends")
    def trends_list(profile_id: str | None = None):
        prof = profiles.get(profile_id)
        items = [t | {"compat": trends.compatibility(t, prof)} for t in trends.list_trends()]
        return {"trends": items, "settings": trends.settings(), "platforms": trends.PLATFORMS, "kinds": trends.KINDS}

    @app.post("/api/trends")
    def trends_add(body: AnyBody):
        try:
            return trends.add(body.model_dump())
        except trends.TrendError as exc:
            raise HTTPException(400, str(exc))

    @app.delete("/api/trends/{tid}")
    def trends_del(tid: str):
        trends.delete(tid)
        return {"ok": True}

    @app.put("/api/trends/settings")
    def trends_settings(body: YtBody):
        trends.set_youtube_key(body.key, body.region)
        return trends.settings()

    @app.post("/api/trends/youtube")
    def trends_yt():
        try:
            return trends.fetch_youtube()
        except trends.TrendError as exc:
            raise HTTPException(400, str(exc))

    # ------------------------------------------------------------ recherche
    @app.get("/api/projects/{pid}/search/shots")
    def search_shots(pid: str, q: str):
        return vision.search_shots(P(pid), q)

    # ------------------------------------------------------------- montages
    @app.get("/api/presets")
    def presets():
        return {k: {"label": v["label"], "ratio": v["ratio"]} for k, v in render.PRESETS.items()}

    @app.get("/api/projects/{pid}/timelines")
    def timelines(pid: str):
        return store(pid).list()

    @app.post("/api/projects/{pid}/timelines/auto")
    def auto(pid: str, body: AutoEditBody):
        if body.ratio not in T.FORMATS:
            raise HTTPException(400, "Format inconnu")
        if body.intensity and body.intensity not in ("minimal", "balanced", "creative"):
            raise HTTPException(400, "Intensité inconnue")
        p = P(pid)
        if not p.db.query_one("SELECT 1 FROM shots LIMIT 1"):
            raise HTTPException(400, "Aucun plan analysé : importe des vidéos et attends la fin de l'analyse.")
        jid = runner.enqueue(p, "autoedit", payload=body.model_dump(), priority=1)
        return {"job_id": jid}

    @app.get("/api/projects/{pid}/timelines/{tid}")
    def timeline_get(pid: str, tid: str, version: int | None = None):
        return full(pid, tid, version)

    @app.delete("/api/projects/{pid}/timelines/{tid}")
    def timeline_del(pid: str, tid: str):
        _get(pid, tid)
        store(pid).delete(tid)
        publish(pid, tid)
        return {"ok": True}

    @app.post("/api/projects/{pid}/timelines/{tid}/ops")
    def timeline_ops(pid: str, tid: str, body: OpsBody):
        p = P(pid)
        tl, _meta = _get(pid, tid)
        if any(o.get("op") == "replace_all" for o in body.ops):
            raise HTTPException(400, "Opération réservée")
        try:
            _new, changes, n = store(pid).commit(tid, body.ops, body.message)
        except T.LockedError as exc:
            raise HTTPException(409, str(exc))
        except (T.TimelineError, KeyError, TypeError, ValueError) as exc:
            raise HTTPException(400, f"Modification impossible : {exc}")
        chat.learn_from_ops(p, tl, body.ops)
        publish(pid, tid)
        return {"version": n, "changes": changes}

    @app.post("/api/projects/{pid}/timelines/{tid}/undo")
    def timeline_undo(pid: str, tid: str):
        try:
            n = store(pid).undo(tid)
        except T.TimelineError as exc:
            raise HTTPException(400, str(exc))
        publish(pid, tid)
        return {"version": n}

    @app.post("/api/projects/{pid}/timelines/{tid}/redo")
    def timeline_redo(pid: str, tid: str):
        try:
            n = store(pid).redo(tid)
        except T.TimelineError as exc:
            raise HTTPException(400, str(exc))
        publish(pid, tid)
        return {"version": n}

    @app.post("/api/projects/{pid}/timelines/{tid}/restore")
    def timeline_restore(pid: str, tid: str, body: NBody):
        _get(pid, tid, body.n)
        n = store(pid).restore(tid, body.n)
        publish(pid, tid)
        return {"version": n}

    @app.post("/api/projects/{pid}/timelines/{tid}/label")
    def timeline_label(pid: str, tid: str, body: NBody):
        _get(pid, tid, body.n)
        store(pid).label(tid, body.n, body.label)
        publish(pid, tid)
        return {"ok": True}

    @app.post("/api/projects/{pid}/timelines/{tid}/music")
    def timeline_music(pid: str, tid: str, body: dict):
        tl, _meta = _get(pid, tid)
        tr = music.get_track(str(body.get("track_id") or ""))
        if not tr:
            raise HTTPException(404, "Morceau introuvable")
        vol = (tl.get("music") or {}).get("volume", 0.75)
        m = music.music_for_timeline(tr, T.total_duration(tl), volume=vol)
        try:
            _new, changes, n = store(pid).commit(tid, [{"op": "set_music", "music": m}], f"Musique : {tr['title']}")
        except (T.TimelineError, T.LockedError) as exc:
            raise HTTPException(400, str(exc))
        music.mark_used(tr["id"])
        publish(pid, tid)
        return {"version": n, "changes": changes}

    @app.post("/api/projects/{pid}/timelines/{tid}/chat")
    def timeline_chat(pid: str, tid: str, body: ChatBody):
        _get(pid, tid)
        res = chat.handle(P(pid), store(pid), tid, body.text.strip())
        if res.get("ok"):
            publish(pid, tid)
        return res

    @app.post("/api/projects/{pid}/timelines/{tid}/variant")
    def timeline_variant(pid: str, tid: str, body: VariantBody):
        if body.ratio not in T.FORMATS:
            raise HTTPException(400, "Format inconnu")
        tl, _meta = _get(pid, tid)
        new = json.loads(json.dumps(tl))
        w, h = T.FORMATS[body.ratio]
        new["format"] = {**new["format"], "ratio": body.ratio, "width": w, "height": h}
        new["name"] = body.name or f"{tl['name']} ({body.ratio})"
        nid = store(pid).create(new, f"Variante {body.ratio} de « {tl['name']} »", author="toi",
                                parent_id=tid, variant=body.ratio)
        P(pid).db.execute("UPDATE timelines SET head=1 WHERE id=?", (nid,))
        publish(pid, nid)
        return {"timeline_id": nid}

    @app.post("/api/projects/{pid}/timelines/{tid}/preview")
    def timeline_preview(pid: str, tid: str, version: int | None = None):
        _tl, meta = _get(pid, tid, version)
        p = P(pid)
        if render.preview_path(p, tid, meta["version"]).exists():
            return {"ready": True}
        busy = p.db.query_one("SELECT id FROM jobs WHERE type='preview' AND status IN ('pending','running') "
                              "AND payload_json LIKE ?", (f'%"{tid}"%"version": {meta["version"]}%',))
        if busy:
            return {"job_id": busy["id"]}
        return {"job_id": runner.enqueue(p, "preview", payload={"timeline_id": tid, "version": meta["version"]},
                                         priority=2)}

    @app.get("/api/projects/{pid}/timelines/{tid}/preview.mp4")
    def timeline_preview_file(pid: str, tid: str, version: int):
        path = render.preview_path(P(pid), tid, version)
        if not path.exists():
            raise HTTPException(404, "Aperçu pas encore rendu")
        return FileResponse(path, media_type="video/mp4", headers={"Cache-Control": "no-cache"})

    @app.post("/api/projects/{pid}/timelines/{tid}/export")
    def timeline_export(pid: str, tid: str, body: ExportBody):
        _tl, meta = _get(pid, tid, body.version)
        p = P(pid)
        bad = [x for x in body.presets if x not in render.PRESETS]
        if bad or not body.presets:
            raise HTTPException(400, f"Format d'export inconnu : {bad}")
        ids = []
        for preset in body.presets:
            eid = uuid.uuid4().hex[:12]
            p.db.execute("INSERT INTO exports(id, timeline_id, version, preset, with_music, status, created_at)"
                         " VALUES (?,?,?,?,?,?,?)", (eid, tid, meta["version"], preset, int(body.with_music),
                                                     "pending", time.time()))
            jid = runner.enqueue(p, "export", payload={"timeline_id": tid, "version": meta["version"],
                                                       "preset": preset, "with_music": body.with_music,
                                                       "export_id": eid}, priority=3)
            p.db.execute("UPDATE exports SET job_id=? WHERE id=?", (jid, eid))
            ids.append(eid)
        return {"export_ids": ids}

    @app.get("/api/projects/{pid}/exports")
    def exports_list(pid: str):
        p = P(pid)
        names = {r["id"]: r["name"] for r in p.db.query("SELECT id, name FROM timelines")}
        out = []
        for r in p.db.query("SELECT * FROM exports ORDER BY created_at DESC"):
            res = json.loads(r["qc_json"] or "{}")
            out.append({"id": r["id"], "timeline_id": r["timeline_id"], "timeline": names.get(r["timeline_id"], "?"),
                        "version": r["version"], "preset": r["preset"],
                        "label": render.PRESETS.get(r["preset"], {}).get("label", r["preset"]),
                        "with_music": bool(r["with_music"]), "status": r["status"], "path": r["path"],
                        "exists": bool(r["path"]) and Path(r["path"]).exists(), "qc": res.get("qc"),
                        "size": Path(r["path"]).stat().st_size if r["path"] and Path(r["path"]).exists() else None,
                        "job_id": r["job_id"], "created_at": r["created_at"]})
        return out

    def _export(pid: str, eid: str) -> Path:
        r = P(pid).db.query_one("SELECT path FROM exports WHERE id=?", (eid,))
        if r is None or not r["path"] or not Path(r["path"]).exists():
            raise HTTPException(404, "Fichier exporté introuvable")
        return Path(r["path"])

    @app.get("/api/projects/{pid}/exports/{eid}/file")
    def export_file(pid: str, eid: str):
        path = _export(pid, eid)
        return FileResponse(path, filename=path.name)

    @app.post("/api/projects/{pid}/exports/{eid}/reveal")
    def export_reveal(pid: str, eid: str):
        path = _export(pid, eid)
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(path)])
            return {"ok": True}
        return {"ok": False, "path": str(path)}

    @app.delete("/api/projects/{pid}/exports/{eid}")
    def export_delete(pid: str, eid: str):
        p = P(pid)
        r = p.db.query_one("SELECT path FROM exports WHERE id=?", (eid,))
        if r and r["path"] and p.root in Path(r["path"]).resolve().parents:
            Path(r["path"]).unlink(missing_ok=True)  # fichier produit par le logiciel, jamais un original
        p.db.execute("DELETE FROM exports WHERE id=?", (eid,))
        return {"ok": True}
