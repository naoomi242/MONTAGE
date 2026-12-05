"""Tests de bout en bout du moteur via son API, sur rushs synthétiques."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from studio_core.app import create_app
from studio_core.fingerprint import full_sha256
from studio_core.project import Project, UnsafePathError


def snapshot(root: Path) -> dict[str, tuple[int, float, str]]:
    """Empreinte complète de chaque fichier d'un dossier (taille, mtime, sha256)."""
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            st = p.stat()
            out[str(p.relative_to(root))] = (st.st_size, st.st_mtime, full_sha256(p))
    return out


def ffprobe_json(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def wait_idle(client: TestClient, pid: str, timeout: float = 180) -> list[dict]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        jobs = client.get(f"/api/projects/{pid}/jobs").json()
        if jobs and all(j["status"] not in ("pending", "running") for j in jobs):
            return jobs
        time.sleep(0.2)
    raise AssertionError("Les tâches ne se sont pas terminées à temps")


@pytest.fixture()
def client(env):
    with TestClient(create_app()) as c:
        yield c


def test_full_import_flow(client, fixtures_dir):
    root, f = fixtures_dir
    before = snapshot(root)

    assert client.get("/api/health").json()["ok"]
    proj = client.post("/api/projects", json={"name": "Graduation Recap"}).json()
    pid = proj["id"]
    assert proj["path"].endswith("Graduation Recap.mavs")

    r = client.post(f"/api/projects/{pid}/import", json={"paths": [str(root)]})
    assert r.status_code == 200
    jobs = wait_idle(client, pid)
    errors = [j for j in jobs if j["status"] == "error"]
    assert not errors, errors

    media = client.get(f"/api/projects/{pid}/media").json()
    names = sorted(m["filename"] for m in media)
    # 5 médias valides ; doublon, fichier corrompu et .txt écartés
    assert names == sorted(["arrivee_1080p30.mp4", "selfie_portrait.mov", "ceremonie_hlg_10bit.mov",
                            "ambiance_25fps.mp4", "voix_off.wav"]) or names == sorted(
        ["arrivee_copie.mp4", "selfie_portrait.mov", "ceremonie_hlg_10bit.mov", "ambiance_25fps.mp4", "voix_off.wav"])
    import_job = next(j for j in jobs if j["type"] == "import")
    assert "5 importé(s), 1 déjà présent(s), 1 illisible(s)" in import_job["message"]

    project_root = Path(proj["path"])
    by_name = {m["filename"]: m for m in media}
    for m in media:
        assets = m["assets"]
        assert assets["proxy"] == "done", m
        if m["kind"] == "video":
            assert assets["poster"] == "done" and assets["strip"] == "done"
        if m["info"]["has_audio"]:
            assert assets["waveform"] == "done"

    # Proxies : lisibles, bonnes dimensions, H.264
    land = next(m for n, m in by_name.items() if n.startswith("arrivee"))
    pj = ffprobe_json(project_root / "cache/proxies" / f"{land['id']}.mp4")
    v = next(s for s in pj["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"]) == (1280, 720) and v["codec_name"] == "h264"
    assert any(s["codec_type"] == "audio" for s in pj["streams"])
    assert abs(float(pj["format"]["duration"]) - land["info"]["duration"]) < 0.15

    port = by_name["selfie_portrait.mov"]
    pv = next(s for s in ffprobe_json(project_root / "cache/proxies" / f"{port['id']}.mp4")["streams"]
              if s["codec_type"] == "video")
    assert (pv["width"], pv["height"]) == (720, 1280)  # rotation appliquée, petit côté = 720

    hdr = by_name["ceremonie_hlg_10bit.mov"]
    hv = next(s for s in ffprobe_json(project_root / "cache/proxies" / f"{hdr['id']}.mp4")["streams"]
              if s["codec_type"] == "video")
    assert hv["pix_fmt"] == "yuv420p" and hv["height"] == 720

    wav = by_name["voix_off.wav"]
    wf = client.get(f"/api/projects/{pid}/media/{wav['id']}/waveform").json()
    assert wf["rate"] == 50 and 140 <= len(wf["peaks"]) <= 160 and 28 <= max(wf["peaks"]) <= 36  # sine FFmpeg = amplitude 1/8

    # Lecture partielle (Range) indispensable pour le lecteur vidéo
    r = client.get(f"/api/projects/{pid}/media/{land['id']}/proxy", headers={"Range": "bytes=0-1023"})
    assert r.status_code == 206 and len(r.content) == 1024
    assert client.get(f"/api/projects/{pid}/media/{land['id']}/poster").headers["content-type"] == "image/jpeg"

    # Aucun fichier temporaire laissé, aucun original modifié, rien écrit à côté des rushs
    assert not list(project_root.rglob("*.part*"))
    assert snapshot(root) == before


def test_resume_after_crash(client, fixtures_dir, env):
    root, f = fixtures_dir
    pid = client.post("/api/projects", json={"name": "Reprise"}).json()["id"]
    client.post(f"/api/projects/{pid}/import", json={"paths": [str(f["landscape"])]})
    wait_idle(client, pid)
    state = client.app.state.studio
    project = state.projects[pid]
    media_id = project.db.query_one("SELECT id FROM media")["id"]
    proxy = project.proxy_path(media_id, "video")
    proxy.unlink()
    # Simule un crash pendant la génération du proxy : tâche restée « running », fichier partiel
    project.db.execute("UPDATE jobs SET status='running', progress=0.4 WHERE type='proxy'")
    project.db.execute("UPDATE media SET proxy_state='running'")
    (proxy.parent / f".{media_id}.part.mp4").write_bytes(b"incomplet")
    path = project.root
    state.close(pid)

    reopened = client.post("/api/projects/open", json={"path": str(path)}).json()
    jobs = wait_idle(client, reopened["id"])
    assert all(j["status"] == "done" for j in jobs)
    assert proxy.exists() and ffprobe_json(proxy)["format"]["duration"]
    log = client.get(f"/api/projects/{reopened['id']}/log").json()
    assert any(e["action"] == "jobs.resume" for e in log)


def test_missing_original_and_relink(client, fixtures_dir, tmp_path):
    _root, f = fixtures_dir
    work = tmp_path / "rushs_a_deplacer"
    work.mkdir()
    src = work / "clip.mp4"
    shutil.copy2(f["pal"], src)
    pid = client.post("/api/projects", json={"name": "Reliaison"}).json()["id"]
    client.post(f"/api/projects/{pid}/import", json={"paths": [str(src)]})
    wait_idle(client, pid)
    path = client.get(f"/api/projects/{pid}").json()["path"]
    client.post(f"/api/projects/{pid}/close")

    moved_dir = tmp_path / "disque_externe" / "rushs"
    moved_dir.mkdir(parents=True)
    shutil.move(str(src), moved_dir / "clip_renomme.mp4")

    pid = client.post("/api/projects/open", json={"path": path}).json()["id"]
    m = client.get(f"/api/projects/{pid}/media").json()[0]
    assert m["status"] == "missing"
    # Un mauvais fichier est refusé
    r = client.post(f"/api/projects/{pid}/media/{m['id']}/relink", json={"path": str(f["landscape"])})
    assert r.status_code == 400
    r = client.post(f"/api/projects/{pid}/relink-search", json={"path": str(tmp_path / "disque_externe")}).json()
    assert r == {"relinked": 1, "still_missing": 0}
    m = client.get(f"/api/projects/{pid}/media").json()[0]
    assert m["status"] == "ok" and m["filename"] == "clip_renomme.mp4"


def test_remove_media_keeps_original(client, fixtures_dir):
    _root, f = fixtures_dir
    digest = full_sha256(f["audio"])
    pid = client.post("/api/projects", json={"name": "Suppression"}).json()["id"]
    client.post(f"/api/projects/{pid}/import", json={"paths": [str(f["audio"])]})
    wait_idle(client, pid)
    mid = client.get(f"/api/projects/{pid}/media").json()[0]["id"]
    assert client.delete(f"/api/projects/{pid}/media/{mid}").json() == {"ok": True, "original_kept": True}
    assert client.get(f"/api/projects/{pid}/media").json() == []
    assert f["audio"].exists() and full_sha256(f["audio"]) == digest


def test_cancel_and_retry(client, fixtures_dir):
    _root, f = fixtures_dir
    pid = client.post("/api/projects", json={"name": "Annulation"}).json()["id"]
    state = client.app.state.studio
    project = state.projects[pid]
    jid = state.runner.enqueue(project, "import", payload={"paths": [str(f["landscape"])]}, priority=99)
    # On annule tout de suite : selon le timing, la tâche est annulée avant ou pendant son exécution
    client.post(f"/api/projects/{pid}/jobs/{jid}/cancel")
    wait_idle(client, pid)
    job = next(j for j in client.get(f"/api/projects/{pid}/jobs").json() if j["id"] == jid)
    if job["status"] == "cancelled":
        assert client.post(f"/api/projects/{pid}/jobs/{jid}/retry").json()["ok"]
        wait_idle(client, pid)
    assert len(client.get(f"/api/projects/{pid}/media").json()) == 1


def test_project_persistence_and_recent(client, fixtures_dir):
    _root, f = fixtures_dir
    proj = client.post("/api/projects", json={"name": "Persistance"}).json()
    client.post(f"/api/projects/{proj['id']}/import", json={"paths": [str(f["pal"])]})
    wait_idle(client, proj["id"])
    client.patch(f"/api/projects/{proj['id']}", json={"name": "Persistance renommée"})
    client.post(f"/api/projects/{proj['id']}/close")
    recent = client.get("/api/projects").json()["recent"]
    assert recent[0]["name"] == "Persistance renommée" and recent[0]["exists"]
    again = client.post("/api/projects/open", json={"path": proj["path"]}).json()
    assert again["id"] == proj["id"] and again["media_count"] == 1


def test_output_path_guard(client):
    proj = client.post("/api/projects", json={"name": "Garde"}).json()
    project: Project = client.app.state.studio.projects[proj["id"]]
    with pytest.raises(UnsafePathError):
        project.output_path("../../evil.mp4")
    with pytest.raises(UnsafePathError):
        project.output_path("/tmp/evil.mp4")


def test_fs_browser_and_host_guard(client, fixtures_dir):
    root, _f = fixtures_dir
    listing = client.get("/api/fs/list", params={"path": str(root / "jour1")}).json()
    names = [e["name"] for e in listing["entries"]]
    assert "sous-dossier" in names and "arrivee_1080p30.mp4" in names and "notes.txt" not in names
    r = client.get("/api/health", headers={"host": "evil.example.com"})
    assert r.status_code == 400


def test_graceful_shutdown_during_proxy_resumes(env, tmp_path):
    """Fermer l'app pendant un proxy : la tâche repart à la réouverture (pas « annulée »)."""
    long_clip = tmp_path / "long.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=40",
                    "-c:v", "libx264", "-preset", "ultrafast", str(long_clip)], check=True)
    with TestClient(create_app()) as c:
        proj = c.post("/api/projects", json={"name": "Arrêt"}).json()
        c.post(f"/api/projects/{proj['id']}/import", json={"paths": [str(long_clip)]})
        deadline = time.time() + 60
        while time.time() < deadline:
            jobs = c.get(f"/api/projects/{proj['id']}/jobs").json()
            proxy_job = next((j for j in jobs if j["type"] == "proxy"), None)
            if proxy_job and proxy_job["status"] == "running" and proxy_job["progress"] > 0.05:
                break
            time.sleep(0.05)
        else:
            pytest.skip("proxy trop rapide pour tester l'interruption sur cette machine")
    # Application fermée pendant l'encodage
    with TestClient(create_app()) as c:
        pid = c.post("/api/projects/open", json={"path": proj["path"]}).json()["id"]
        jobs = wait_idle(c, pid)
        proxy_job = next(j for j in jobs if j["type"] == "proxy")
        assert proxy_job["status"] == "done" and proxy_job["attempts"] >= 2
        m = c.get(f"/api/projects/{pid}/media").json()[0]
        assert m["assets"]["proxy"] == "done"
        out = Path(proj["path"]) / "cache/proxies" / f"{m['id']}.mp4"
        assert abs(float(ffprobe_json(out)["format"]["duration"]) - 40) < 0.2


def test_marks_persist(client, fixtures_dir):
    _root, f = fixtures_dir
    proj = client.post("/api/projects", json={"name": "Repères"}).json()
    client.post(f"/api/projects/{proj['id']}/import", json={"paths": [str(f["pal"])]})
    wait_idle(client, proj["id"])
    mid = client.get(f"/api/projects/{proj['id']}/media").json()[0]["id"]
    assert client.put(f"/api/projects/{proj['id']}/media/{mid}/marks", json={"mark_in": 2, "mark_out": 1}).status_code == 400
    assert client.put(f"/api/projects/{proj['id']}/media/{mid}/marks", json={"mark_in": 0.5, "mark_out": 99}).json() == {"in": 0.5, "out": 3.0}
    client.post(f"/api/projects/{proj['id']}/close")
    pid = client.post("/api/projects/open", json={"path": proj["path"]}).json()["id"]
    assert client.get(f"/api/projects/{pid}/media/{mid}").json()["marks"] == {"in": 0.5, "out": 3.0}
