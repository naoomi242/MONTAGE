"""Moteur pour le test e2e : identique au vrai, sauf Whisper remplacé par une
transcription fixe (le modèle ne peut pas être téléchargé dans l'environnement de test)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "engine" / "tests"))

from conftest import FakeTranscriber  # noqa: E402
from studio_core import transcribe  # noqa: E402
from studio_core.__main__ import main  # noqa: E402

transcribe.set_backend_factory(FakeTranscriber)
main()
