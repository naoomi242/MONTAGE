"""Phase 2a : plans, qualité, doublons, silences, transcription (rushs synthétiques)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from studio_core import analysis, transcribe
from studio_core.app import create_app
from studio_core.fingerprint import full_sha256
from studio_core.probe import probe

from conftest import FFMPEG
from test_engine import wait_idle


def _ff(*args: str) -> None:
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def cut_clips(tmp_path_factory):
    """Un rush de 6 plans : net, flou, sombre, tremblé, panoramique, puis le 1er plan rejoué."""
    if FFMPEG is None:
        pytest.skip("ffmpeg absent")
    d = tmp_path_factory.mktemp("plans")
    enc = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-r", "30"]
    parts = {
        "net": ["-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=3"],
        "flou": ["-f", "lavfi", "-i", "mandelbrot=s=1280x720:r=30", "-t", "3", "-vf", "gblur=sigma=12"],
        "sombre": ["-f", "lavfi", "-i", "smptehdbars=s=1280x720:r=30:d=3", "-vf", "eq=brightness=-0.75"],
        "tremble": ["-f", "lavfi", "-i", "cellauto=s=1400x800:r=30:rule=110", "-t", "3",
                    "-vf", "crop=1280:720:x='60+50*random(1)':y='40+35*random(2)'"],
        "pano": ["-f", "lavfi", "-i", "smptebars=s=2400x720:r=30", "-t", "3",
                 "-vf", "noise=alls=8:allf=t,crop=1280:720:x='t*120':y=0"],
    }
    for name, args in parts.items():
        _ff(*args, *enc, str(d / f"{name}.mp4"))
    order = ["net", "flou", "sombre", "tremble", "pano", "net"]
    (d / "list.txt").write_text("".join(f"file {n}.mp4\n" for n in order))
    clip = d / "remise_diplomes.mp4"
    _ff("-f", "concat", "-i", str(d / "list.txt"),
        "-f", "lavfi", "-i", "sine=frequency=300:duration=18",
        "-filter_complex", "[1:a]volume=enable='between(t,6,12)':volume=0[a]",
        "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-shortest", str(clip))
    return d, clip


def test_shots_and_quality_flags(cut_clips, tmp_path):
    _d, clip = cut_clips
    info = probe(clip, "ffprobe")
    shots = analysis.detect_shots(clip, info.duration)
    assert len(shots) == 6, shots
    for (a, _b), expected in zip(shots, [0, 3, 6, 9, 12, 15]):
        assert abs(a - expected) < 0.15
    stats = analysis.analyze_frames(clip, info, shots, tmp_path / "kf")
    flags = [analysis.flags_for(s.metrics(), s.end - s.start) for s in stats]
    assert "flou" not in flags[0] and "sombre" not in flags[0] and "tremble" not in flags[0]
    assert "flou" in flags[1]
    assert "sombre" in flags[2]
    assert "tremble" in flags[3]
    assert "mouvement" in flags[4] and "tremble" not in flags[4], stats[4].metrics()
    assert flags[5] == flags[0]
    # 3 images-clés par plan, bien écrites
    for s in stats:
        assert len(s.keyframes) == 3
        assert all((tmp_path / "kf" / k).stat().st_size > 1000 for k in s.keyframes)
    # le dernier plan rejoue le premier : même empreinte visuelle
    assert analysis.hamming(analysis.dhash(stats[0].mid_gray), analysis.dhash(stats[5].mid_gray)) <= 6
    assert analysis.hamming(analysis.dhash(stats[0].mid_gray), analysis.dhash(stats[1].mid_gray)) > 6


def test_silences(cut_clips):
    _d, clip = cut_clips
    sil = analysis.detect_silences(clip, 18.0)
    assert len(sil) == 1 and abs(sil[0][0] - 6) < 0.2 and abs(sil[0][1] - 12) < 0.2, sil


def test_transcript_cleanup_and_markers():
    from conftest import FakeTranscriber
    segs = transcribe.clean_segments(FakeTranscriber.SEGMENTS)
    assert len(segs) == 2  # « Sous-titrage ST' 501 » (hallucination) écarté
    markers = transcribe.find_markers(segs)
    kinds = [(m["type"], m["text"]) for m in markers]
    assert ("hesitation", "Euh") in kinds
    assert ("repetition", "bonjour bonjour") in kinds
    assert any(k == "pause" for k, _ in kinds)  # 0,9 s de blanc entre « monde » et « C'est »
    # segments sans parole écartés
    assert transcribe.clean_segments([{"start": 0, "end": 2, "text": "Bonjour", "no_speech_prob": 0.9,
                                       "avg_logprob": -1.5, "words": []}]) == []


def test_analysis_via_api(env, cut_clips, fixtures_dir):
    d, clip = cut_clips
    root, f = fixtures_dir
    copy = d / "copie" / "plan_net.mp4"
    copy.parent.mkdir(exist_ok=True)
    _ff("-i", str(d / "net.mp4"), "-c", "copy", str(copy))
    before = {p: full_sha256(p) for p in (clip, copy, f["audio"])}

    with TestClient(create_app()) as client:
        assert client.get("/api/transcription").json()["available"]
        pid = client.post("/api/projects", json={"name": "Analyse"}).json()["id"]
        client.post(f"/api/projects/{pid}/import", json={"paths": [str(clip), str(copy), str(f["audio"])]})
        jobs = wait_idle(client, pid)
        assert not [j for j in jobs if j["status"] == "error"], jobs
        media = {m["filename"]: m for m in client.get(f"/api/projects/{pid}/media").json()}
        main = media["remise_diplomes.mp4"]
        assert main["assets"]["analysis"] == "done" and main["assets"]["transcript"] == "done"
        assert media["plan_net.mp4"]["assets"]["transcript"] == "n/a"

        a = client.get(f"/api/projects/{pid}/media/{main['id']}/analysis").json()
        assert len(a["shots"]) == 6
        assert "flou" in a["shots"][1]["flags"] and "sombre" in a["shots"][2]["flags"]
        # doublons : le 1er et le dernier plan du rush, et le rush « plan_net » importé à part
        g = a["shots"][0]["dup_group"]
        assert g and a["shots"][5]["dup_group"] == g and "doublon" in a["shots"][0]["flags"]
        other = client.get(f"/api/projects/{pid}/media/{media['plan_net.mp4']['id']}/analysis").json()
        assert other["shots"][0]["dup_group"] == g
        assert len(a["silences"]) == 1
        kf = a["shots"][0]["keyframes"][1]["file"]
        r = client.get(f"/api/projects/{pid}/media/{main['id']}/keyframes/{kf}")
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
        assert client.get(f"/api/projects/{pid}/media/{main['id']}/keyframes/..%2Fproject.db").status_code == 404

        t = a["transcript"]
        assert "remise des diplômes" in t["text"] and "Sous-titrage" not in t["text"]
        assert {m["type"] for m in t["markers"]} >= {"hesitation", "repetition", "pause"}

        # recherche dans ce qui est dit, sans accents ni majuscules
        hits = client.get(f"/api/projects/{pid}/search", params={"q": "DIPLOMES remise"}).json()
        assert len(hits) == 2 and {h["filename"] for h in hits} == {"remise_diplomes.mp4", "voix_off.wav"}
        assert hits[0]["start"] == 2.5
        assert client.get(f"/api/projects/{pid}/search", params={"q": "zèbre"}).json() == []

        # projet d'avant la Phase 2 : « Analyser le projet » relance ce qui manque, sans doublon
        p = client.app.state.studio.get(pid)
        p.db.execute("UPDATE media SET analysis_state='pending', transcript_state='pending' WHERE id=?", (main["id"],))
        counts = client.post(f"/api/projects/{pid}/analyze").json()
        assert counts == {"analyze": 1, "transcribe": 1}
        wait_idle(client, pid)
        assert client.post(f"/api/projects/{pid}/analyze").json() == {"analyze": 0, "transcribe": 0}

        # retirer un média efface son analyse, jamais l'original
        kdir = p.keyframe_dir(main["id"])
        assert any(kdir.iterdir())
        client.delete(f"/api/projects/{pid}/media/{main['id']}")
        assert not kdir.exists()
        assert p.db.query("SELECT * FROM shots WHERE media_id=?", (main["id"],)) == []
        assert p.db.query_one("SELECT * FROM transcripts WHERE media_id=?", (main["id"],)) is None

    assert before == {p: full_sha256(p) for p in before}


def test_no_transcription_engine(env, fixtures_dir, monkeypatch):
    """Sans moteur installé : état « indisponible », pas d'erreur, le reste fonctionne."""
    _root, f = fixtures_dir
    transcribe.set_backend_factory(None)
    monkeypatch.setattr(transcribe, "backend_status", lambda: {"available": False, "engine": None, "model": None})
    with TestClient(create_app()) as client:
        pid = client.post("/api/projects", json={"name": "Sans whisper"}).json()["id"]
        client.post(f"/api/projects/{pid}/import", json={"paths": [str(f["audio"])]})
        jobs = wait_idle(client, pid)
        assert not [j for j in jobs if j["status"] == "error"]
        m = client.get(f"/api/projects/{pid}/media").json()[0]
        assert m["assets"]["transcript"] == "unavailable" and m["assets"]["analysis"] == "done"
