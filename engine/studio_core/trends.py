"""Veille des tendances (TikTok / YouTube / Instagram) — toujours avec une source vérifiable.

- Ajout manuel : lien obligatoire (http/https) + plateforme ; une fiche sans source est refusée.
- YouTube : récupération automatique des vidéos populaires en France via l'API YouTube
  Data v3 (gratuite, mais demande une clé personnelle créée dans Google Cloud ; quota
  gratuit de 10 000 unités/jour, une récupération en coûte 1).
- TikTok n'offre pas d'API publique gratuite des tendances : ajout manuel uniquement.
Les données restent sur le Mac (trends.json dans le dossier de données).
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from .config import get_settings

PLATFORMS = {"tiktok": "TikTok", "youtube": "YouTube", "instagram": "Instagram", "autre": "Autre"}
KINDS = {"format": "Format / concept", "son": "Son / musique", "montage": "Style de montage", "effet": "Effet",
         "hashtag": "Hashtag", "autre": "Autre"}
_lock = threading.Lock()


class TrendError(ValueError):
    pass


def _file(name: str) -> Path:
    return get_settings().data_dir / name


def _load(name: str, default):
    p = _file(name)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return default


def _save(name: str, data) -> None:
    p = _file(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def _valid_url(u: str) -> bool:
    try:
        p = urllib.parse.urlparse(u)
    except ValueError:
        return False
    return p.scheme in ("http", "https") and bool(p.netloc) and "." in p.netloc


def list_trends() -> list[dict]:
    with _lock:
        return sorted(_load("trends.json", []), key=lambda t: -t["captured_at"])


def add(fields: dict) -> dict:
    url = str(fields.get("source_url", "")).strip()
    if not _valid_url(url):
        raise TrendError("Une tendance doit avoir une source : un lien http(s) valide vers la vidéo ou la page.")
    platform = fields.get("platform", "autre")
    if platform not in PLATFORMS:
        raise TrendError("Plateforme inconnue")
    title = str(fields.get("title", "")).strip()
    if not title:
        raise TrendError("Donne un titre à la tendance")
    t = {"id": uuid.uuid4().hex[:10], "platform": platform, "kind": fields.get("kind", "autre") if fields.get("kind") in KINDS else "autre",
         "title": title[:160], "source_url": url, "notes": str(fields.get("notes", ""))[:1000],
         "tags": [str(x).strip()[:30] for x in fields.get("tags", []) if str(x).strip()][:12],
         "observed_on": str(fields.get("observed_on") or time.strftime("%Y-%m-%d")),
         "captured_at": time.time(), "origin": fields.get("origin", "manuel"), "stats": fields.get("stats") or {}}
    with _lock:
        data = _load("trends.json", [])
        if any(x["source_url"] == url for x in data):
            raise TrendError("Cette source est déjà enregistrée")
        data.append(t)
        _save("trends.json", data)
    return t


def delete(tid: str) -> None:
    with _lock:
        _save("trends.json", [t for t in _load("trends.json", []) if t["id"] != tid])


def settings() -> dict:
    s = _load("settings.json", {})
    return {"youtube_key_set": bool(s.get("youtube_api_key")), "region": s.get("youtube_region", "FR")}


def set_youtube_key(key: str | None, region: str = "FR") -> None:
    with _lock:
        s = _load("settings.json", {})
        if key is not None:
            s["youtube_api_key"] = key.strip()
        s["youtube_region"] = (region or "FR").upper()[:2]
        _save("settings.json", s)


_opener = urllib.request.build_opener()


def fetch_youtube(limit: int = 25) -> dict:
    s = _load("settings.json", {})
    key = s.get("youtube_api_key")
    if not key:
        raise TrendError("Ajoute d'abord ta clé API YouTube (gratuite) dans les réglages des tendances.")
    q = urllib.parse.urlencode({"part": "snippet,statistics,contentDetails", "chart": "mostPopular",
                                "regionCode": s.get("youtube_region", "FR"), "maxResults": min(50, limit), "key": key})
    try:
        with _opener.open(f"https://www.googleapis.com/youtube/v3/videos?{q}", timeout=20) as r:
            data = json.load(r)
    except Exception as exc:  # noqa: BLE001
        raise TrendError(f"YouTube injoignable ou clé refusée : {exc}") from exc
    added = 0
    today = time.strftime("%Y-%m-%d")
    for v in data.get("items", []):
        sn = v.get("snippet", {})
        try:
            add({"platform": "youtube", "kind": "format", "title": sn.get("title", "")[:160],
                 "source_url": f"https://www.youtube.com/watch?v={v['id']}", "observed_on": today,
                 "tags": (sn.get("tags") or [])[:8], "origin": f"API YouTube · populaires {s.get('youtube_region', 'FR')}",
                 "notes": f"Chaîne : {sn.get('channelTitle', '')} · durée {v.get('contentDetails', {}).get('duration', '')}",
                 "stats": {"vues": int(v.get("statistics", {}).get("viewCount", 0) or 0),
                           "likes": int(v.get("statistics", {}).get("likeCount", 0) or 0)}})
            added += 1
        except TrendError:
            continue
    return {"added": added}


def _words(text: str) -> set[str]:
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return {w for w in re.findall(r"\w{3,}", t)}


def compatibility(trend: dict, profile: dict) -> dict:
    """Compatibilité indicative avec une DA : mots-clés communs + style de montage."""
    tw = _words(" ".join([trend["title"], trend.get("notes", ""), " ".join(trend.get("tags", []))]))
    pw = _words(" ".join(profile.get("keywords", [])) + " " + profile.get("name", ""))
    common = tw & pw
    score = 40 + 15 * len(common)
    dyn = _words("dynamique rapide beat transition energie tendance viral")
    calm = _words("cinematique emotion doux calme elegant")
    if profile.get("intensity") == "creative" and tw & dyn or profile.get("intensity") == "minimal" and tw & calm:
        score += 20
    return {"score": min(100, score), "common": sorted(common)}
