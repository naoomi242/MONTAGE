"""Configuration du moteur : emplacements des données et des outils externes."""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

APP_NAME = "MyAIVideoStudio"
PROJECT_SUFFIX = ".mavs"


def _default_data_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    xdg = os.environ.get("XDG_DATA_HOME")
    return (Path(xdg) if xdg else Path.home() / ".local" / "share") / APP_NAME


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    projects_dir: Path
    ffmpeg: str
    ffprobe: str
    host: str
    port: int
    workers: int
    ui_dir: Path | None


class ToolMissingError(RuntimeError):
    pass


def _find_tool(name: str, env_var: str) -> str:
    explicit = os.environ.get(env_var)
    if explicit:
        return explicit
    found = shutil.which(name)
    if not found:
        # Emplacements Homebrew usuels (Apple Silicon puis Intel)
        for candidate in (f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}"):
            if Path(candidate).exists():
                return candidate
        raise ToolMissingError(
            f"{name} introuvable. Sur macOS : `brew install ffmpeg`. "
            f"Ou indique son chemin avec la variable {env_var}."
        )
    return found


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    data_dir = Path(os.environ.get("MAVS_DATA_DIR", _default_data_dir())).expanduser()
    projects_dir = Path(
        os.environ.get("MAVS_PROJECTS_DIR", Path.home() / "Movies" / APP_NAME)
        if sys.platform == "darwin"
        else os.environ.get("MAVS_PROJECTS_DIR", data_dir / "projects")
    ).expanduser()
    ui_env = os.environ.get("MAVS_UI_DIR")
    default_ui = Path(__file__).resolve().parents[2] / "apps" / "desktop" / "dist"
    ui_dir = Path(ui_env) if ui_env else (default_ui if default_ui.exists() else None)
    return Settings(
        data_dir=data_dir,
        projects_dir=projects_dir,
        ffmpeg=_find_tool("ffmpeg", "MAVS_FFMPEG"),
        ffprobe=_find_tool("ffprobe", "MAVS_FFPROBE"),
        host=os.environ.get("MAVS_HOST", "127.0.0.1"),
        port=int(os.environ.get("MAVS_PORT", "8765")),
        workers=max(1, int(os.environ.get("MAVS_WORKERS", str(min(2, os.cpu_count() or 1))))),
        ui_dir=ui_dir,
    )
