"""Phases 3 à 7 : montage automatique, rendu réel, chat, versions, musique, export, tendances, profils."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from studio_core import llm, music, profiles, trends, vision
from studio_core import timeline as T
from studio_core.app import create_app
from studio_core.fingerprint import full_sha256

from conftest import FFMPEG
from test_analysis import cut_clips  # noqa: F401  (fixture)
from test_engine import wait_idle


def _ff(*args: str) -> None:
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def beat_track(tmp_path_factory):
    d = tmp_path_factory.mktemp("musique")
    p = d / "beat_120.wav"
    _ff("-f", "lavfi", "-i", "aevalsrc='0.9*sin(2*PI*55*t)*exp(-18*mod(t,0.5))+0.2*random(0)*exp(-60*mod(t,0.5))':s=44100:d=40",
        str(p))
    return p


def ffprobe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


# ------------------------------------------------------------------ unitaires
def test_beat_detection(beat_track, env):
    a = music.analyze_file(beat_track)
    assert abs(a["bpm"] - 120) < 2, a["bpm"]
    beats = np.array(a["beats"])
    assert len(beats) > 60
    # chaque temps détecté tombe à moins de 40 ms d'un vrai temps (multiples de 0,5 s)
    err = np.abs(beats - np.round(beats * 2) / 2)
    assert np.median(err) < 0.04, np.median(err)


def test_face_detector_no_false_positive():
    img = np.zeros((360, 640, 3), np.uint8)
    img[:] = (40, 120, 200)
    assert vision.detect_faces(img) == []


def _tl_with(n=5):
    tl = T.empty("Test")
    for i in range(n):
        tl["clips"].append({"id": f"c{i}", "media_id": "m", "src_in": i * 2.0, "src_out": i * 2.0 + 2, "speed": 1.0,
                            "volume": 1.0, "transition": {"type": "cut"}, "zoom": None, "focus": None,
                            "locked": False, "role": "b-roll"})
    return tl


MEDIA = {"m": {"duration": 30.0}}


def test_timeline_ops_and_locks():
    tl = _tl_with()
    new = T.apply_ops(tl, [{"op": "delete_clip", "clip_id": "c1"}, {"op": "move_clip", "clip_id": "c4", "to_index": 0},
                           {"op": "split_clip", "clip_id": "c0", "src_time": 1.0},
                           {"op": "set_clip", "clip_id": "c2", "fields": {"transition": {"type": "fade", "duration": 0.5}}}],
                      MEDIA)
    assert [c["id"] for c in new["clips"]][:2] == ["c4", "c0"]
    assert len(new["clips"]) == 5 and tl["clips"][0]["id"] == "c0"  # l'original n'est pas modifié
    assert abs(T.total_duration(new) - (8 - 0.5)) < 1e-6
    locked = T.apply_ops(tl, [{"op": "lock", "clip_ids": ["c2"]}], MEDIA)
    for op in ({"op": "delete_clip", "clip_id": "c2"}, {"op": "trim_clip", "clip_id": "c2", "src_in": 4.5},
               {"op": "move_clip", "clip_id": "c2", "to_index": 0}):
        with pytest.raises(T.LockedError):
            T.apply_ops(locked, [op], MEDIA)
    with pytest.raises(T.TimelineError):
        T.apply_ops(tl, [{"op": "trim_clip", "clip_id": "c0", "src_in": 1.0, "src_out": 1.1}], MEDIA)
    with pytest.raises(T.TimelineError):
        T.apply_ops(tl, [{"op": "add_clip", "media_id": "inconnu", "src_in": 0, "src_out": 1}], MEDIA)
    assert any("supprimé" in d for d in T.diff(tl, new))


def test_trend_requires_source(env):
    with pytest.raises(trends.TrendError):
        trends.add({"platform": "tiktok", "title": "Transition miroir", "source_url": ""})
    with pytest.raises(trends.TrendError):
        trends.add({"platform": "tiktok", "title": "Transition miroir", "source_url": "pas-un-lien"})
    t = trends.add({"platform": "tiktok", "title": "Transition miroir dynamique", "kind": "effet",
                    "source_url": "https://www.tiktok.com/@exemple/video/123", "tags": ["transition", "beat"]})
    assert t["observed_on"] and t["source_url"].startswith("https://")
    with pytest.raises(trends.TrendError):  # pas de doublon
        trends.add({"platform": "tiktok", "title": "x", "source_url": "https://www.tiktok.com/@exemple/video/123"})
    assert all(x["source_url"] for x in trends.list_trends())
    c = trends.compatibility(t, profiles.get("energique"))
    assert c["score"] > trends.compatibility(t, profiles.get("cinema"))["score"]


def test_profiles_learning(env):
    p = profiles.save_profile(None, {"name": "Mon style", "look": "chaud", "intensity": "creative"})
    profiles.learn(p["id"], "delete", flags=["fixe"], category="décor")
    profiles.learn(p["id"], "length", ratio=0.5)
    got = profiles.get(p["id"])
    assert got["learned"]["deleted_flags"]["fixe"] == 1 and got["learned"]["length_factor"] < 1
    assert profiles.preference_penalty(got, ["fixe"], "décor") > 0
    with pytest.raises(ValueError):
        profiles.save_profile(p["id"], {"look": "inexistant"})


class FakeLLM:
    def __init__(self, reply):
        self.reply = reply

    def models(self):
        return [llm.TEXT_MODEL]

    def chat(self, model, messages, schema=None, timeout=0):
        return self.reply(messages) if callable(self.reply) else self.reply


# --------------------------------------------------------------- bout en bout
@pytest.fixture()
def studio(env, cut_clips, beat_track):  # noqa: F811
    d, clip = cut_clips
    extra = d / "plan_supp.mp4"
    _ff("-f", "lavfi", "-i", "testsrc=s=1280x720:r=30:d=4", "-f", "lavfi", "-i", "sine=frequency=500:duration=4",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(extra))
    before = {p: full_sha256(p) for p in (clip, extra, beat_track)}
    with TestClient(create_app()) as client:
        pid = client.post("/api/projects", json={"name": "Graduation Recap"}).json()["id"]
        client.post(f"/api/projects/{pid}/import", json={"paths": [str(clip), str(extra)]})
        wait_idle(client, pid)
        client.post("/api/music/add", json={"paths": [str(beat_track.parent)]})
        for _ in range(100):
            if client.get("/api/music").json()["tracks"] and not client.get("/api/music").json()["busy"]:
                break
            import time
            time.sleep(0.1)
        yield client, pid
    assert before == {p: full_sha256(p) for p in before}, "un original a été modifié"


def _auto(client, pid, **kw):
    body = {"name": "Recap", "target": 14, "intensity": "balanced", "ratio": "16:9", "title": "Promo 2026", **kw}
    r = client.post(f"/api/projects/{pid}/timelines/auto", json=body)
    assert r.status_code == 200, r.text
    jobs = wait_idle(client, pid, timeout=300)
    assert not [j for j in jobs if j["status"] == "error"], [j for j in jobs if j["status"] == "error"]
    tls = client.get(f"/api/projects/{pid}/timelines").json()
    return tls[-1]["id"]


def test_auto_edit_preview_export(studio):
    client, pid = studio
    tid = _auto(client, pid)
    d = client.get(f"/api/projects/{pid}/timelines/{tid}").json()
    tl = d["timeline"]
    assert tl["clips"] and tl["music"] and tl["music"]["title"] == "beat_120"
    assert any(x["style"] == "title" and x["text"] == "Promo 2026" for x in tl["texts"])
    # chaque plan renvoie à un vrai passage d'un rush
    media = d["media"]
    for c in tl["clips"]:
        assert c["media_id"] in media and 0 <= c["src_in"] < c["src_out"] <= media[c["media_id"]]["duration"] + 0.05
    # pas de plan flou / sombre / tremblé quand il y a mieux
    p = client.app.state.studio.get(pid)
    for c in tl["clips"]:
        sh = p.db.query_one("SELECT flags_json FROM shots WHERE id=?", (c["shot_id"],))
        if sh:
            assert not set(json.loads(sh["flags_json"])) & {"flou", "sombre", "tremble"} or len(tl["clips"]) <= 3
    # l'aperçu a été rendu automatiquement
    assert d["preview"], "aperçu absent"
    r = client.get(f"/api/projects/{pid}/timelines/{tid}/preview.mp4", params={"version": 1})
    assert r.status_code == 200 and len(r.content) > 10_000

    r = client.post(f"/api/projects/{pid}/timelines/{tid}/export", json={"presets": ["youtube", "tiktok"]})
    assert r.status_code == 200
    client.post(f"/api/projects/{pid}/timelines/{tid}/export", json={"presets": ["square"], "with_music": False})
    wait_idle(client, pid, timeout=600)
    exps = {e["preset"]: e for e in client.get(f"/api/projects/{pid}/exports").json()}
    for preset, (w, h) in {"youtube": (1920, 1080), "tiktok": (1080, 1920), "square": (1080, 1080)}.items():
        e = exps[preset]
        assert e["status"] == "done" and e["exists"], e
        info = ffprobe(Path(e["path"]))
        v = next(s for s in info["streams"] if s["codec_type"] == "video")
        assert (v["width"], v["height"]) == (w, h)
        assert any(s["codec_type"] == "audio" for s in info["streams"])
        assert abs(float(info["format"]["duration"]) - d["duration"]) < 0.15
        failed = [c for c in e["qc"]["checks"] if not c["ok"] and not c["warn"]]
        assert not failed, failed
        assert Path(e["path"]).parent.name == "exports"
    assert exps["square"]["with_music"] is False and "sans-musique" in exps["square"]["path"]
    r = client.get(f"/api/projects/{pid}/exports/{exps['youtube']['id']}/file")
    assert r.status_code == 200 and r.content[4:8] == b"ftyp"


def test_render_is_deterministic(studio):
    client, pid = studio
    tid = _auto(client, pid, target=8, music_mode="none", title="")
    from studio_core import render
    p = client.app.state.studio.get(pid)
    tl, _ = T.Store(p).get(tid)
    a = render.render(p, tl, "preview", p.output_path("tmp/a.mp4"))
    b = render.render(p, tl, "preview", p.output_path("tmp/b.mp4"))
    fa = subprocess.run(["ffmpeg", "-v", "error", "-i", a["path"], "-map", "0:v", "-f", "framemd5", "-"], capture_output=True, text=True).stdout
    fb = subprocess.run(["ffmpeg", "-v", "error", "-i", b["path"], "-map", "0:v", "-f", "framemd5", "-"], capture_output=True, text=True).stdout
    assert fa and fa == fb


def test_chat_versions_locks(studio):
    client, pid = studio
    tid = _auto(client, pid, intensity="minimal")
    url = f"/api/projects/{pid}/timelines/{tid}"
    v1 = client.get(url).json()
    n0 = len(v1["timeline"]["clips"])
    assert n0 >= 3

    def say(text):
        r = client.post(f"{url}/chat", json={"text": text}).json()
        return r

    r = say("verrouille le plan 1")
    assert r["ok"] and any("verrouillé" in c for c in r["changes"])
    locked = client.get(url).json()["timeline"]["clips"][0]
    r = say("supprime le plan 1")
    assert not r["ok"] and "verrouillé" in r["reply"]
    r = say("plus dynamique")
    assert r["ok"], r
    tl = client.get(url).json()["timeline"]
    assert tl["intensity"] == "balanced" and locked in tl["clips"]  # plan verrouillé intact
    r = say("supprime le dernier plan")
    assert r["ok"]
    r = say('ajoute le titre "Bravo à tous"')
    assert r["ok"] and any("Bravo" in x["text"] for x in client.get(url).json()["timeline"]["texts"])
    r = say("passe en noir et blanc")
    assert r["ok"] and client.get(url).json()["timeline"]["look"] == "noir_et_blanc"
    r = say("sans musique")
    assert r["ok"] and client.get(url).json()["timeline"]["music"] is None
    r = say("fondu entre tous les plans")
    assert r["ok"]
    r = say("fais quelque chose d'incompréhensible xyz")
    assert not r["ok"] and "Exemples" in r["reply"]

    # annuler / rétablir / restaurer
    head = client.get(url).json()["meta"]["head"]
    assert client.post(f"{url}/undo").json()["version"] == head - 1
    assert client.post(f"{url}/redo").json()["version"] == head
    p = client.app.state.studio.get(pid)
    st = T.Store(p)
    v = client.post(f"{url}/restore", json={"n": 1}).json()["version"]
    assert st.raw_json(tid, v) == st.raw_json(tid, 1)  # identique octet par octet
    client.post(f"{url}/label", json={"n": 1, "label": "Première version IA"})
    assert client.get(url).json()["versions"][0]["label"] == "Première version IA"

    # 100 opérations puis 100 annulations : retour exact au point de départ
    start = st.raw_json(tid, client.get(url).json()["meta"]["head"])
    for i in range(50):
        c = client.get(url).json()["timeline"]["clips"][-1]
        client.post(f"{url}/ops", json={"ops": [{"op": "set_clip", "clip_id": c["id"], "fields": {"volume": round(0.5 + i / 100, 2)}}]})
        client.post(f"{url}/ops", json={"ops": [{"op": "move_clip", "clip_id": c["id"], "to_index": 1}]})
    for _ in range(100):
        client.post(f"{url}/undo")
    head = client.get(url).json()["meta"]["head"]
    assert st.raw_json(tid, head) == start

    # variante 9:16 indépendante
    nid = client.post(f"{url}/variant", json={"ratio": "9:16"}).json()["timeline_id"]
    client.post(f"/api/projects/{pid}/timelines/{nid}/chat", json={"text": "supprime le plan 2"})
    assert len(client.get(f"/api/projects/{pid}/timelines/{nid}").json()["timeline"]["clips"]) == \
        len(client.get(url).json()["timeline"]["clips"]) - 1
    # apprentissage : la suppression a été enregistrée dans le profil
    prof = profiles.get(client.get(url).json()["timeline"]["profile_id"])
    assert prof["learned"]["edits"] >= 1


def test_ai_plan_validated(studio, monkeypatch):
    client, pid = studio
    p = client.app.state.studio.get(pid)
    shots = [r["id"] for r in p.db.query("SELECT id FROM shots ORDER BY media_id, idx")]
    reply = json.dumps({"titre": "Le grand jour", "plans": [
        {"id": "INVENTE_123", "section": "intro"},
        *[{"id": s, "section": sec, "raison": "test"} for s, sec in zip(shots, ["intro", "build", "climax", "outro"])]]})
    llm.set_client(FakeLLM(reply))
    try:
        tid = _auto(client, pid, title="")
        tl = client.get(f"/api/projects/{pid}/timelines/{tid}").json()["timeline"]
        assert any("IA locale" in n for n in tl["notes"])
        assert all(c["shot_id"] in shots for c in tl["clips"])  # l'identifiant inventé est ignoré
        assert tl["texts"][0]["text"] == "Le grand jour"
        # chat libre via l'IA : opérations vérifiées
        first = tl["clips"][0]["id"]
        llm.set_client(FakeLLM(json.dumps({"reponse": "Je retire le premier plan.",
                                           "operations": [{"op": "delete_clip", "clip_id": first},
                                                          {"op": "rm_rf", "path": "/"}]})))
        r = client.post(f"/api/projects/{pid}/timelines/{tid}/chat", json={"text": "vire l'ouverture qui est moche"}).json()
        assert r["ok"] and r["source"] == "ia"
        assert first not in [c["id"] for c in client.get(f"/api/projects/{pid}/timelines/{tid}").json()["timeline"]["clips"]]
    finally:
        llm.set_client(None)


def test_no_shots_no_timeline(env):
    with TestClient(create_app()) as client:
        pid = client.post("/api/projects", json={"name": "Vide"}).json()["id"]
        r = client.post(f"/api/projects/{pid}/timelines/auto", json={"name": "x"})
        assert r.status_code == 400 and "analys" in r.json()["detail"]


def test_text_overlay_without_libass(tmp_path):
    """Les textes sont dessinés par Pillow et superposés par « overlay » : aucun besoin de libass
    (absent du FFmpeg de Homebrew)."""
    from studio_core import text_render as TR
    from studio_core import render as R
    assert "subtitles" not in Path(R.__file__).read_text() and "drawtext" not in Path(R.__file__).read_text()
    st = TR.styles(640, 360, R.SAFE["default"], "#FFFFFF", "#F5C542")
    ev = [{"text": "Promo 2026", "start": 0.5, "end": 2.0, "style": st["title"], "fade": 0.3},
          {"text": "Et voilà les diplômés, félicitations à toutes et à tous !", "start": 1.0, "end": 3.0,
           "style": st["caption"], "fade": 0.0}]
    lst = TR.build_overlay(ev, 640, 360, 4.0, tmp_path / "t")
    out = tmp_path / "o.mp4"
    _ff("-f", "lavfi", "-i", "color=c=black:s=640x360:r=30:d=4", "-f", "concat", "-safe", "0", "-i", str(lst),
        "-filter_complex", "[1:v]fps=30,format=rgba,setpts=PTS-STARTPTS[t];[0:v][t]overlay=0:0:eof_action=pass,"
        "format=yuv420p[v]", "-map", "[v]", "-t", "4", str(out))

    def frame(t):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(out), "-frames:v", "1", "-f", "rawvideo",
                              "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.uint8).reshape(360, 640)

    f_title, f_cap, f_none = frame(1.5), frame(2.5), frame(3.6)
    assert f_title[150:210].max() > 200          # titre au centre
    assert f_cap[150:210].max() < 60 and f_cap[250:340].max() > 200   # titre parti, sous-titre en bas
    assert f_none.max() < 40                     # plus rien après la fin
