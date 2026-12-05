"""Profils de direction artistique (DA) et apprentissage des préférences.

Stockés dans le dossier de données de l'app (profiles.json), communs à tous les projets.
L'apprentissage est simple et transparent : chaque correction faite dans l'éditeur
(plan supprimé, plan raccourci/rallongé, intensité changée) met à jour des
compteurs visibles dans l'interface, que le monteur automatique utilise ensuite.
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path

from .config import get_settings

LOOKS = {
    "naturel": "Naturel",
    "chaud": "Chaud",
    "froid": "Froid",
    "cinema": "Cinéma (contraste doux, teinte orange/bleu)",
    "vif": "Vif (couleurs saturées)",
    "pastel": "Pastel",
    "noir_et_blanc": "Noir et blanc",
}
TRANSITIONS = {
    "cut": "Coupe franche",
    "fade": "Fondu enchaîné",
    "fadeblack": "Fondu au noir",
    "flash": "Flash blanc",
    "zoom": "Zoom",
    "whip": "Filé (whip pan)",
    "slide": "Glissé",
    "circle": "Cercle",
}
INTENSITIES = {"minimal": "Minimal", "balanced": "Équilibré", "creative": "Créatif"}

DEFAULTS = [
    {"id": "naturel", "name": "Naturel et élégant", "look": "naturel", "grain": 0, "vignette": 0.0,
     "font": "Avenir Next", "title_color": "#FFFFFF", "accent_color": "#F5C542", "intensity": "balanced",
     "transitions": ["cut", "fade", "fadeblack"], "captions": True, "keywords": ["souvenir", "émotion"]},
    {"id": "cinema", "name": "Cinéma chaleureux", "look": "cinema", "grain": 6, "vignette": 0.35,
     "font": "Didot", "title_color": "#F3E6D0", "accent_color": "#E0A458", "intensity": "minimal",
     "transitions": ["cut", "fade", "fadeblack"], "captions": False, "keywords": ["cinématique", "émotion"]},
    {"id": "energique", "name": "Énergique réseaux sociaux", "look": "vif", "grain": 0, "vignette": 0.0,
     "font": "Futura", "title_color": "#FFFFFF", "accent_color": "#7C5CFF", "intensity": "creative",
     "transitions": ["cut", "flash", "zoom", "whip", "slide"], "captions": True,
     "keywords": ["dynamique", "tendance", "beat"]},
]
LEARNED_EMPTY = {"deleted_flags": {}, "deleted_categories": {}, "kept_categories": {}, "length_factor": 1.0,
                 "length_samples": 0, "edits": 0}

_lock = threading.Lock()


def _path() -> Path:
    return get_settings().data_dir / "profiles.json"


def _load() -> dict:
    p = _path()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    data = {"profiles": [dict(d, learned=json.loads(json.dumps(LEARNED_EMPTY)), builtin=True) for d in DEFAULTS],
            "default": "naturel"}
    _save(data)
    return data


def _save(data: dict) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def list_profiles() -> dict:
    with _lock:
        return _load()


def get(pid: str | None) -> dict:
    with _lock:
        data = _load()
        pid = pid or data.get("default")
        for p in data["profiles"]:
            if p["id"] == pid:
                return p
        return data["profiles"][0]


ALLOWED = {"name", "look", "grain", "vignette", "font", "title_color", "accent_color", "intensity", "transitions",
           "captions", "keywords"}


def _validate(fields: dict) -> dict:
    out = {k: v for k, v in fields.items() if k in ALLOWED}
    if "look" in out and out["look"] not in LOOKS:
        raise ValueError("Look inconnu")
    if "intensity" in out and out["intensity"] not in INTENSITIES:
        raise ValueError("Intensité inconnue")
    if "transitions" in out:
        out["transitions"] = [t for t in out["transitions"] if t in TRANSITIONS] or ["cut"]
    if "grain" in out:
        out["grain"] = max(0, min(20, int(out["grain"])))
    if "vignette" in out:
        out["vignette"] = max(0.0, min(1.0, float(out["vignette"])))
    if "name" in out:
        out["name"] = str(out["name"]).strip()[:60] or "Profil"
    return out


def save_profile(pid: str | None, fields: dict) -> dict:
    with _lock:
        data = _load()
        clean = _validate(fields)
        if pid:
            for p in data["profiles"]:
                if p["id"] == pid:
                    p.update(clean)
                    _save(data)
                    return p
            raise KeyError(pid)
        base = dict(DEFAULTS[0])
        base.update(clean)
        base.update(id=uuid.uuid4().hex[:10], learned=json.loads(json.dumps(LEARNED_EMPTY)), builtin=False,
                    created_at=time.time())
        data["profiles"].append(base)
        _save(data)
        return base


def delete_profile(pid: str) -> None:
    with _lock:
        data = _load()
        data["profiles"] = [p for p in data["profiles"] if p["id"] != pid or p.get("builtin")]
        _save(data)


def set_default(pid: str) -> None:
    with _lock:
        data = _load()
        if not any(p["id"] == pid for p in data["profiles"]):
            raise KeyError(pid)
        data["default"] = pid
        _save(data)


def reset_learning(pid: str) -> None:
    with _lock:
        data = _load()
        for p in data["profiles"]:
            if p["id"] == pid:
                p["learned"] = json.loads(json.dumps(LEARNED_EMPTY))
        _save(data)


def learn(pid: str | None, event: str, **info) -> None:
    """Enregistre une correction de l'utilisateur pour ce profil."""
    with _lock:
        data = _load()
        pid = pid or data.get("default")
        prof = next((p for p in data["profiles"] if p["id"] == pid), None)
        if prof is None:
            return
        L = prof.setdefault("learned", json.loads(json.dumps(LEARNED_EMPTY)))
        L["edits"] = L.get("edits", 0) + 1
        if event == "delete":
            for f in info.get("flags", []):
                L["deleted_flags"][f] = L["deleted_flags"].get(f, 0) + 1
            cat = info.get("category")
            if cat:
                L["deleted_categories"][cat] = L["deleted_categories"].get(cat, 0) + 1
        elif event == "keep":
            cat = info.get("category")
            if cat:
                L["kept_categories"][cat] = L["kept_categories"].get(cat, 0) + 1
        elif event == "length":
            ratio = max(0.4, min(2.5, float(info.get("ratio", 1.0))))
            n = L.get("length_samples", 0)
            L["length_factor"] = round((L.get("length_factor", 1.0) * n + ratio) / (n + 1), 3)
            L["length_samples"] = min(n + 1, 30)  # les corrections récentes gardent du poids
        _save(data)


def preference_penalty(prof: dict, flags: list[str], category: str | None) -> float:
    """Malus (0-30) à appliquer au score d'un plan d'après les corrections passées."""
    L = prof.get("learned") or {}
    pen = 0.0
    total = max(1, L.get("edits", 0))
    for f in flags:
        pen += 25 * L.get("deleted_flags", {}).get(f, 0) / total
    if category:
        d = L.get("deleted_categories", {}).get(category, 0)
        k = L.get("kept_categories", {}).get(category, 0)
        pen += 20 * (d - k) / total
    return max(-15.0, min(30.0, pen))
