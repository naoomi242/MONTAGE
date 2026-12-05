"""Projets : dossier autonome <nom>.mavs contenant project.json, project.db et caches.

Règle absolue : les fichiers originaux sont seulement RÉFÉRENCÉS. Le moteur
n'écrit jamais en dehors du dossier du projet (voir `Project.output_path`).
"""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path

from . import __version__
from .config import PROJECT_SUFFIX
from .db import Database

PROJECT_SCHEMA = "mavs.project/1"
CACHE_DIRS = ("cache/proxies", "cache/posters", "cache/strips", "cache/waveforms", "cache/keyframes", "timelines", "exports", "logs", "tmp")


class ProjectError(RuntimeError):
    pass


class UnsafePathError(ProjectError):
    pass


def _slug(name: str) -> str:
    s = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "", name).strip().strip(".")
    return s[:80] or "Projet"


class Project:
    def __init__(self, root: Path):
        self.root = root.resolve()
        meta_path = self.root / "project.json"
        if not meta_path.exists():
            raise ProjectError(f"Pas de project.json dans {self.root}")
        self.meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if self.meta.get("schema") != PROJECT_SCHEMA:
            raise ProjectError(f"Format de projet inconnu : {self.meta.get('schema')}")
        for d in CACHE_DIRS:
            (self.root / d).mkdir(parents=True, exist_ok=True)
        self.db = Database(self.root / "project.db")
        self._meta_lock = threading.Lock()

    # --- identité -------------------------------------------------------
    @property
    def id(self) -> str:
        return self.meta["id"]

    @property
    def name(self) -> str:
        return self.meta["name"]

    def summary(self) -> dict:
        counts = self.db.query_one(
            "SELECT COUNT(*) AS n, COALESCE(SUM(CASE WHEN status!='ok' THEN 1 ELSE 0 END),0) AS problems FROM media"
        ) or {"n": 0, "problems": 0}
        return {
            "id": self.id,
            "name": self.name,
            "path": str(self.root),
            "created_at": self.meta["created_at"],
            "updated_at": self.meta["updated_at"],
            "media_count": counts["n"],
            "media_problems": counts["problems"],
        }

    def touch(self) -> None:
        """Sauvegarde automatique des métadonnées (écriture atomique)."""
        with self._meta_lock:
            self.meta["updated_at"] = time.time()
            _atomic_write_json(self.root / "project.json", self.meta)

    def rename(self, name: str) -> None:
        with self._meta_lock:
            self.meta["name"] = name.strip() or self.meta["name"]
        self.touch()

    # --- sécurité des chemins --------------------------------------------
    def output_path(self, relative: str) -> Path:
        """Chemin d'écriture autorisé : forcément à l'intérieur du projet."""
        p = (self.root / relative).resolve()
        if p != self.root and self.root not in p.parents:
            raise UnsafePathError(f"Écriture refusée hors du projet : {p}")
        return p

    def proxy_path(self, media_id: str, kind: str) -> Path:
        ext = {"video": "mp4", "audio": "m4a", "image": "jpg"}[kind]
        return self.output_path(f"cache/proxies/{media_id}.{ext}")

    def poster_path(self, media_id: str) -> Path:
        return self.output_path(f"cache/posters/{media_id}.jpg")

    def strip_path(self, media_id: str) -> Path:
        return self.output_path(f"cache/strips/{media_id}.jpg")

    def waveform_path(self, media_id: str) -> Path:
        return self.output_path(f"cache/waveforms/{media_id}.json")

    def keyframe_dir(self, media_id: str) -> Path:
        return self.output_path(f"cache/keyframes/{media_id}")

    def close(self) -> None:
        self.db.close()


def _atomic_write_json(path: Path, data: object) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def create_project(parent: Path, name: str) -> Path:
    parent.mkdir(parents=True, exist_ok=True)
    base = _slug(name)
    root = parent / f"{base}{PROJECT_SUFFIX}"
    i = 2
    while root.exists():
        root = parent / f"{base} {i}{PROJECT_SUFFIX}"
        i += 1
    root.mkdir()
    now = time.time()
    _atomic_write_json(
        root / "project.json",
        {
            "schema": PROJECT_SCHEMA,
            "id": uuid.uuid4().hex,
            "name": name.strip() or base,
            "created_at": now,
            "updated_at": now,
            "app_version": __version__,
            "settings": {"language": "fr"},
        },
    )
    return root


class Registry:
    """Liste des projets récents, stockée dans le dossier de données de l'app."""

    def __init__(self, data_dir: Path):
        data_dir.mkdir(parents=True, exist_ok=True)
        self.path = data_dir / "recent_projects.json"
        self._lock = threading.Lock()

    def _load(self) -> list[dict]:
        if not self.path.exists():
            return []
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return []

    def remember(self, project: Project) -> None:
        with self._lock:
            items = [i for i in self._load() if i.get("path") != str(project.root)]
            items.insert(0, {"id": project.id, "name": project.name, "path": str(project.root), "opened_at": time.time()})
            _atomic_write_json(self.path, items[:50])

    def forget(self, path: str) -> None:
        with self._lock:
            _atomic_write_json(self.path, [i for i in self._load() if i.get("path") != path])

    def list(self) -> list[dict]:
        out = []
        for item in self._load():
            item = dict(item)
            item["exists"] = (Path(item["path"]) / "project.json").exists()
            out.append(item)
        return out
