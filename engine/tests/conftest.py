"""Rushs synthétiques générés par FFmpeg (aucun vrai rush n'est nécessaire)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

FFMPEG = shutil.which("ffmpeg")


def _ff(*args: str) -> None:
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


def build_fixtures(root: Path) -> dict[str, Path]:
    root.mkdir(parents=True, exist_ok=True)
    (root / "jour1").mkdir(exist_ok=True)
    (root / "jour1" / "sous-dossier").mkdir(exist_ok=True)
    (root / "copies").mkdir(exist_ok=True)
    f = {
        "landscape": root / "jour1" / "arrivee_1080p30.mp4",
        "portrait": root / "jour1" / "selfie_portrait.mov",
        "hdr": root / "jour1" / "sous-dossier" / "ceremonie_hlg_10bit.mov",
        "pal": root / "jour1" / "ambiance_25fps.mp4",
        "audio": root / "jour1" / "voix_off.wav",
        "corrupt": root / "jour1" / "casse.mp4",
        "text": root / "jour1" / "notes.txt",
        "duplicate": root / "copies" / "arrivee_copie.mp4",
    }
    _ff("-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=4",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(f["landscape"]))
    _ff("-display_rotation", "90", "-i", str(f["landscape"]), "-c", "copy", str(f["portrait"]))
    _ff("-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=2",
        "-c:v", "libx265", "-preset", "ultrafast", "-x265-params", "log-level=error",
        "-pix_fmt", "yuv420p10le", "-color_trc", "arib-std-b67", "-color_primaries", "bt2020",
        "-colorspace", "bt2020nc", "-tag:v", "hvc1", str(f["hdr"]))
    _ff("-f", "lavfi", "-i", "testsrc=size=1280x720:rate=25:duration=3",
        "-f", "lavfi", "-i", "anoisesrc=duration=3:amplitude=0.2",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(f["pal"]))
    _ff("-f", "lavfi", "-i", "sine=frequency=220:duration=3", "-ar", "48000", str(f["audio"]))
    f["corrupt"].write_bytes(os.urandom(200_000))
    f["text"].write_text("pas un média")
    shutil.copy2(f["landscape"], f["duplicate"])
    return f


@pytest.fixture(scope="session")
def fixtures_dir(tmp_path_factory) -> tuple[Path, dict[str, Path]]:
    if FFMPEG is None:
        pytest.skip("ffmpeg absent")
    root = tmp_path_factory.mktemp("rushs")
    return root, build_fixtures(root)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """Dossiers de données isolés pour chaque test."""
    monkeypatch.setenv("MAVS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("MAVS_PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setenv("MAVS_UI_DIR", str(tmp_path / "no-ui"))
    from studio_core.config import get_settings
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


# ---------------------------------------------------------------- Phase 2
class FakeTranscriber:
    """Remplace Whisper dans les tests (le vrai modèle se télécharge sur le Mac)."""
    name = "fake"
    model = "fake"

    SEGMENTS = [
        {"start": 0.0, "end": 1.6, "text": " Euh bonjour bonjour tout le monde.", "avg_logprob": -0.2,
         "no_speech_prob": 0.01, "compression_ratio": 1.1,
         "words": [{"word": " Euh", "start": 0.0, "end": 0.3, "probability": 0.9},
                   {"word": " bonjour", "start": 0.35, "end": 0.7, "probability": 0.95},
                   {"word": " bonjour", "start": 0.75, "end": 1.1, "probability": 0.95},
                   {"word": " tout", "start": 1.1, "end": 1.25, "probability": 0.99},
                   {"word": " le", "start": 1.25, "end": 1.35, "probability": 0.99},
                   {"word": " monde.", "start": 1.35, "end": 1.6, "probability": 0.99}]},
        {"start": 2.5, "end": 3.5, "text": " C'est la remise des diplômes.", "avg_logprob": -0.3,
         "no_speech_prob": 0.02, "compression_ratio": 1.2,
         "words": [{"word": " C'est", "start": 2.5, "end": 2.7, "probability": 0.9},
                   {"word": " la", "start": 2.7, "end": 2.8, "probability": 0.9},
                   {"word": " remise", "start": 2.8, "end": 3.0, "probability": 0.9},
                   {"word": " des", "start": 3.0, "end": 3.1, "probability": 0.9},
                   {"word": " diplômes.", "start": 3.1, "end": 3.5, "probability": 0.9}]},
        {"start": 3.5, "end": 4.0, "text": " Sous-titrage ST' 501", "avg_logprob": -0.4,
         "no_speech_prob": 0.3, "compression_ratio": 1.0, "words": []},
    ]

    def transcribe(self, audio, on_progress, check):
        check()
        on_progress(1.0)
        return {"segments": [dict(s) for s in self.SEGMENTS], "language": "fr"}


@pytest.fixture(autouse=True)
def fake_transcriber():
    from studio_core import transcribe
    transcribe.set_backend_factory(FakeTranscriber)
    yield FakeTranscriber
    transcribe.set_backend_factory(None)
