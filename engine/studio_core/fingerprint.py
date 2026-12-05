"""Empreinte d'un fichier original, calculée en lecture seule.

Sert à vérifier qu'un original n'a pas changé et à le retrouver s'il a été
déplacé. On hache la taille + les 4 premiers et 4 derniers Mo : rapide même
sur des fichiers de plusieurs dizaines de Go, et suffisamment discriminant
pour des rushs vidéo.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

CHUNK = 4 * 1024 * 1024


def quick_fingerprint(path: Path) -> str:
    size = path.stat().st_size
    h = hashlib.sha256()
    h.update(str(size).encode())
    with open(path, "rb") as f:  # lecture seule
        h.update(f.read(CHUNK))
        if size > 2 * CHUNK:
            f.seek(size - CHUNK)
            h.update(f.read(CHUNK))
    return f"q1:{size}:{h.hexdigest()[:32]}"


def full_sha256(path: Path) -> str:
    """Hash complet (utilisé par les tests de non-modification des originaux)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()
