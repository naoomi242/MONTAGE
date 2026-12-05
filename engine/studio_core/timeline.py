"""Timeline JSON (inspirée d'OpenTimelineIO), opérations, versions, annuler/rétablir.

Une timeline est un document JSON qui ne contient QUE des références aux rushs
(media_id + points d'entrée/sortie dans l'original). Chaque modification est une
liste d'opérations appliquée sur une copie ; le résultat devient une nouvelle
version (rien n'est jamais écrasé). Les plans verrouillés ne peuvent pas être
modifiés par une opération (ni par l'IA).
"""

from __future__ import annotations

import copy
import json
import time
import uuid
from typing import Any

SCHEMA = 1
FORMATS = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
}
TRANSITION_TYPES = ("cut", "fade", "fadeblack", "flash", "zoom", "whip", "slide", "circle")
TEXT_STYLES = ("title", "section", "lower", "end", "free")
SECTIONS = ("intro", "build", "climax", "outro")


class TimelineError(ValueError):
    pass


class LockedError(TimelineError):
    pass


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def empty(name: str, fmt: str = "16:9", fps: int = 30) -> dict:
    w, h = FORMATS[fmt]
    return {"schema": SCHEMA, "name": name, "format": {"ratio": fmt, "width": w, "height": h, "fps": fps},
            "intensity": "balanced", "profile_id": None, "look": "naturel", "grain": 0, "vignette": 0.0,
            "font": "Avenir Next", "title_color": "#FFFFFF", "accent_color": "#F5C542", "captions": False,
            "clips": [], "texts": [], "music": None, "notes": []}


# ----------------------------------------------------------- calculs
def clip_duration(c: dict) -> float:
    return max(0.0, (c["src_out"] - c["src_in"]) / max(0.1, c.get("speed", 1.0)))


def trans_duration(tl: dict, i: int) -> float:
    """Durée réelle du chevauchement entre le plan i-1 et le plan i."""
    if i == 0:
        return 0.0
    t = tl["clips"][i].get("transition") or {}
    if t.get("type", "cut") == "cut":
        return 0.0
    d = float(t.get("duration", 0.4))
    return max(0.0, min(d, clip_duration(tl["clips"][i - 1]) / 2, clip_duration(tl["clips"][i]) / 2))


def layout(tl: dict) -> list[dict]:
    """Début / fin de chaque plan sur la timeline (en secondes)."""
    out, t = [], 0.0
    for i, c in enumerate(tl["clips"]):
        t -= trans_duration(tl, i)
        d = clip_duration(c)
        out.append({"id": c["id"], "start": round(t, 4), "end": round(t + d, 4)})
        t += d
    return out


def total_duration(tl: dict) -> float:
    lay = layout(tl)
    return lay[-1]["end"] if lay else 0.0


# ---------------------------------------------------------- validation
def validate(tl: dict, media: dict[str, dict]) -> None:
    """media : id -> {duration, kind}. Lève TimelineError si la timeline est incohérente."""
    if tl.get("format", {}).get("ratio") not in FORMATS:
        raise TimelineError("Format inconnu")
    ids = set()
    for c in tl["clips"]:
        if c["id"] in ids:
            raise TimelineError("Identifiant de plan en double")
        ids.add(c["id"])
        m = media.get(c["media_id"])
        if m is None:
            raise TimelineError(f"Le plan {c['id']} renvoie à un rush absent du projet")
        dur = m.get("duration") or 0
        if not (0 <= c["src_in"] < c["src_out"] <= dur + 0.05):
            raise TimelineError(f"Points d'entrée/sortie hors du rush pour {c['id']}")
        if c.get("speed", 1) <= 0:
            raise TimelineError("Vitesse invalide")
        t = c.get("transition") or {"type": "cut"}
        if t.get("type") not in TRANSITION_TYPES:
            raise TimelineError(f"Transition inconnue : {t.get('type')}")
    for x in tl["texts"]:
        if x.get("style") not in TEXT_STYLES or x["duration"] <= 0 or x["start"] < 0:
            raise TimelineError("Texte invalide")


# ---------------------------------------------------------- opérations
def _clip(tl: dict, cid: str) -> tuple[int, dict]:
    for i, c in enumerate(tl["clips"]):
        if c["id"] == cid:
            return i, c
    raise TimelineError(f"Plan introuvable : {cid}")


def _check_unlocked(c: dict) -> None:
    if c.get("locked"):
        raise LockedError("Ce plan est verrouillé : déverrouille-le d'abord.")


CLIP_FIELDS = {"speed", "volume", "transition", "zoom", "focus", "label", "section"}


def apply_op(tl: dict, op: dict, media: dict[str, dict]) -> None:
    kind = op.get("op")
    if kind == "delete_clip":
        i, c = _clip(tl, op["clip_id"])
        _check_unlocked(c)
        tl["clips"].pop(i)
    elif kind == "move_clip":
        i, c = _clip(tl, op["clip_id"])
        _check_unlocked(c)
        tl["clips"].pop(i)
        to = max(0, min(int(op["to_index"]), len(tl["clips"])))
        tl["clips"].insert(to, c)
    elif kind == "trim_clip":
        _i, c = _clip(tl, op["clip_id"])
        _check_unlocked(c)
        dur = (media.get(c["media_id"]) or {}).get("duration") or c["src_out"]
        a = float(op.get("src_in", c["src_in"]))
        b = float(op.get("src_out", c["src_out"]))
        a, b = max(0.0, a), min(dur, b)
        if b - a < 0.2:
            raise TimelineError("Un plan doit durer au moins 0,2 s")
        c["src_in"], c["src_out"] = round(a, 3), round(b, 3)
    elif kind == "split_clip":
        i, c = _clip(tl, op["clip_id"])
        _check_unlocked(c)
        at = float(op["src_time"])
        if not (c["src_in"] + 0.2 < at < c["src_out"] - 0.2):
            raise TimelineError("Coupure trop près du bord du plan")
        right = copy.deepcopy(c)
        right["id"] = new_id("c")
        right["transition"] = {"type": "cut"}
        right["src_in"] = round(at, 3)
        c["src_out"] = round(at, 3)
        tl["clips"].insert(i + 1, right)
    elif kind == "set_clip":
        _i, c = _clip(tl, op["clip_id"])
        fields = op.get("fields", {})
        if set(fields) - {"locked"}:
            _check_unlocked(c)
        for k, v in fields.items():
            if k in CLIP_FIELDS or k == "locked":
                c[k] = v
    elif kind == "lock":
        for cid in op["clip_ids"]:
            _i, c = _clip(tl, cid)
            c["locked"] = bool(op.get("locked", True))
    elif kind == "add_clip":
        m = media.get(op["media_id"])
        if m is None:
            raise TimelineError("Rush inconnu")
        c = {"id": new_id("c"), "media_id": op["media_id"], "src_in": float(op["src_in"]),
             "src_out": float(op["src_out"]), "speed": 1.0, "volume": float(op.get("volume", 1.0)),
             "transition": op.get("transition") or {"type": "cut"}, "zoom": None, "focus": op.get("focus"),
             "locked": False, "role": op.get("role", "b-roll"), "section": op.get("section"),
             "reason": op.get("reason", "Ajouté à la main"), "shot_id": op.get("shot_id")}
        idx = int(op.get("index", len(tl["clips"])))
        tl["clips"].insert(max(0, min(idx, len(tl["clips"]))), c)
    elif kind == "replace_clip":
        _i, c = _clip(tl, op["clip_id"])
        _check_unlocked(c)
        c.update(media_id=op["media_id"], src_in=float(op["src_in"]), src_out=float(op["src_out"]),
                 shot_id=op.get("shot_id"), reason=op.get("reason", "Remplacé"))
    elif kind == "add_text":
        tl["texts"].append({"id": new_id("t"), "text": str(op["text"])[:200], "start": float(op.get("start", 0)),
                            "duration": float(op.get("duration", 3)), "style": op.get("style", "free"),
                            "locked": False})
    elif kind == "update_text":
        for x in tl["texts"]:
            if x["id"] == op["text_id"]:
                if x.get("locked") and set(op.get("fields", {})) - {"locked"}:
                    raise LockedError("Ce texte est verrouillé.")
                for k in ("text", "start", "duration", "style", "locked"):
                    if k in op.get("fields", {}):
                        x[k] = op["fields"][k]
                break
        else:
            raise TimelineError("Texte introuvable")
    elif kind == "delete_text":
        x = next((x for x in tl["texts"] if x["id"] == op["text_id"]), None)
        if x is None:
            raise TimelineError("Texte introuvable")
        if x.get("locked"):
            raise LockedError("Ce texte est verrouillé.")
        tl["texts"].remove(x)
    elif kind == "set":
        allowed = {"intensity", "look", "grain", "vignette", "captions", "name", "font", "title_color",
                   "accent_color", "profile_id"}
        for k, v in op.get("fields", {}).items():
            if k in allowed:
                tl[k] = v
    elif kind == "set_music":
        tl["music"] = op.get("music")
    elif kind == "replace_all":  # régénération (respecte les plans verrouillés : vérifié par l'appelant)
        tl.clear()
        tl.update(copy.deepcopy(op["timeline"]))
    else:
        raise TimelineError(f"Opération inconnue : {kind}")


def apply_ops(tl: dict, ops: list[dict], media: dict[str, dict]) -> dict:
    new = copy.deepcopy(tl)
    for op in ops:
        apply_op(new, op, media)
    validate(new, media)
    return new


# ---------------------------------------------------------------- diff
def diff(a: dict, b: dict) -> list[str]:
    """Différences lisibles entre deux versions (en français)."""
    out = []
    ia = {c["id"]: (i, c) for i, c in enumerate(a["clips"])}
    ib = {c["id"]: (i, c) for i, c in enumerate(b["clips"])}
    for cid, (i, c) in ia.items():
        if cid not in ib:
            out.append(f"Plan {i + 1} supprimé ({clip_duration(c):.1f} s)")
    for cid, (i, c) in ib.items():
        if cid not in ia:
            out.append(f"Plan ajouté en position {i + 1} ({clip_duration(c):.1f} s)")
            continue
        j, old = ia[cid]
        if j != i:
            out.append(f"Plan déplacé : position {j + 1} → {i + 1}")
        if (old["src_in"], old["src_out"]) != (c["src_in"], c["src_out"]):
            out.append(f"Plan {i + 1} : durée {clip_duration(old):.1f} s → {clip_duration(c):.1f} s")
        if old.get("media_id") != c.get("media_id"):
            out.append(f"Plan {i + 1} remplacé par un autre rush")
        if (old.get("transition") or {}).get("type") != (c.get("transition") or {}).get("type"):
            out.append(f"Plan {i + 1} : transition {(old.get('transition') or {}).get('type', 'cut')} → "
                       f"{(c.get('transition') or {}).get('type', 'cut')}")
        if bool(old.get("locked")) != bool(c.get("locked")):
            out.append(f"Plan {i + 1} {'verrouillé' if c.get('locked') else 'déverrouillé'}")
        for k, label in (("volume", "volume"), ("speed", "vitesse"), ("zoom", "zoom")):
            if old.get(k) != c.get(k):
                out.append(f"Plan {i + 1} : {label} modifié")
    ta = {x["id"]: x for x in a["texts"]}
    tb = {x["id"]: x for x in b["texts"]}
    for tid, x in tb.items():
        if tid not in ta:
            out.append(f"Texte ajouté : « {x['text']} »")
        elif ta[tid] != x:
            out.append(f"Texte modifié : « {x['text']} »")
    for tid, x in ta.items():
        if tid not in tb:
            out.append(f"Texte supprimé : « {x['text']} »")
    for k, label in (("intensity", "Intensité"), ("look", "Couleurs"), ("captions", "Sous-titres"),
                     ("name", "Nom"), ("grain", "Grain"), ("vignette", "Vignettage")):
        if a.get(k) != b.get(k):
            out.append(f"{label} : {a.get(k)} → {b.get(k)}")
    ma, mb = a.get("music") or {}, b.get("music") or {}
    if ma.get("track_id") != mb.get("track_id"):
        out.append(f"Musique : {ma.get('title') or 'aucune'} → {mb.get('title') or 'aucune'}")
    elif ma != mb:
        out.append("Réglages de la musique modifiés")
    da, db = total_duration(a), total_duration(b)
    if abs(da - db) > 0.05:
        out.append(f"Durée totale : {da:.1f} s → {db:.1f} s")
    return out


# --------------------------------------------------------------- stockage
class Store:
    """Timelines et versions d'un projet (SQLite du projet)."""

    def __init__(self, project):
        self.p = project

    def media_map(self) -> dict[str, dict]:
        out = {}
        for r in self.p.db.query("SELECT id, kind, info_json, filename FROM media"):
            info = json.loads(r["info_json"])
            out[r["id"]] = {"duration": info.get("duration") or 0, "kind": r["kind"], "filename": r["filename"],
                            "has_audio": info.get("has_audio")}
        return out

    def list(self) -> list[dict]:
        rows = self.p.db.query("SELECT * FROM timelines ORDER BY created_at")
        out = []
        for r in rows:
            v = self.p.db.query_one("SELECT json FROM timeline_versions WHERE timeline_id=? AND n=?", (r["id"], r["head"]))
            tl = json.loads(v["json"]) if v else empty(r["name"])
            maxn = self.p.db.query_one("SELECT MAX(n) AS m FROM timeline_versions WHERE timeline_id=?", (r["id"],))["m"]
            out.append({"id": r["id"], "name": r["name"], "head": r["head"], "max": maxn or 0,
                        "parent_id": r["parent_id"], "variant": r["variant"], "ratio": tl["format"]["ratio"],
                        "duration": round(total_duration(tl), 2), "clips": len(tl["clips"]),
                        "created_at": r["created_at"], "updated_at": r["updated_at"]})
        return out

    def create(self, tl: dict, message: str, author: str = "ia", parent_id: str | None = None,
               variant: str | None = None) -> str:
        validate(tl, self.media_map())
        tid = new_id("tl")
        now = time.time()
        with self.p.db.transaction() as db:
            db.execute("INSERT INTO timelines(id, name, created_at, updated_at, head, parent_id, variant)"
                       " VALUES (?,?,?,?,1,?,?)", (tid, tl["name"], now, now, parent_id, variant))
            db.execute("INSERT INTO timeline_versions(timeline_id, n, json, ops_json, message, author, created_at)"
                       " VALUES (?,1,?,?,?,?,?)", (tid, json.dumps(tl, ensure_ascii=False), "[]", message, author, now))
        self.p.db.log("timeline.create", f"Montage « {tl['name']} » créé", timeline_id=tid)
        return tid

    def _row(self, tid: str) -> dict:
        r = self.p.db.query_one("SELECT * FROM timelines WHERE id=?", (tid,))
        if r is None:
            raise KeyError(tid)
        return r

    def get(self, tid: str, n: int | None = None) -> tuple[dict, dict]:
        r = self._row(tid)
        n = n or r["head"]
        v = self.p.db.query_one("SELECT * FROM timeline_versions WHERE timeline_id=? AND n=?", (tid, n))
        if v is None:
            raise KeyError(f"{tid}@{n}")
        return json.loads(v["json"]), {**r, "version": n, "message": v["message"], "label": v["label"]}

    def raw_json(self, tid: str, n: int) -> str:
        v = self.p.db.query_one("SELECT json FROM timeline_versions WHERE timeline_id=? AND n=?", (tid, n))
        if v is None:
            raise KeyError(f"{tid}@{n}")
        return v["json"]

    def commit(self, tid: str, ops: list[dict], message: str, author: str = "toi") -> tuple[dict, list[str], int]:
        cur, meta = self.get(tid)
        new = apply_ops(cur, ops, self.media_map())
        return new, *self._write(tid, meta["head"], cur, new, ops, message, author)

    def _write(self, tid: str, head: int, cur: dict, new: dict, ops: list[dict], message: str,
               author: str) -> tuple[list[str], int]:
        changes = diff(cur, new)
        n = head + 1
        now = time.time()
        with self.p.db.transaction() as db:
            # une nouvelle modification après « annuler » remplace la branche « rétablir »
            db.execute("DELETE FROM timeline_versions WHERE timeline_id=? AND n>=?", (tid, n))
            db.execute("INSERT INTO timeline_versions(timeline_id, n, json, ops_json, message, author, created_at)"
                       " VALUES (?,?,?,?,?,?,?)",
                       (tid, n, json.dumps(new, ensure_ascii=False), json.dumps(ops, ensure_ascii=False), message,
                        author, now))
            db.execute("UPDATE timelines SET head=?, updated_at=?, name=? WHERE id=?", (n, now, new["name"], tid))
        self.p.db.log("timeline.edit", f"{new['name']} v{n} : {message}", timeline_id=tid, version=n)
        return changes, n

    def undo(self, tid: str) -> int:
        r = self._row(tid)
        if r["head"] <= 1:
            raise TimelineError("Rien à annuler")
        self.p.db.execute("UPDATE timelines SET head=?, updated_at=? WHERE id=?", (r["head"] - 1, time.time(), tid))
        return r["head"] - 1

    def redo(self, tid: str) -> int:
        r = self._row(tid)
        maxn = self.p.db.query_one("SELECT MAX(n) AS m FROM timeline_versions WHERE timeline_id=?", (tid,))["m"]
        if r["head"] >= maxn:
            raise TimelineError("Rien à rétablir")
        self.p.db.execute("UPDATE timelines SET head=?, updated_at=? WHERE id=?", (r["head"] + 1, time.time(), tid))
        return r["head"] + 1

    def restore(self, tid: str, n: int) -> int:
        """Nouvelle version au contenu IDENTIQUE (octet par octet) à la version n."""
        cur, meta = self.get(tid)
        raw = self.raw_json(tid, n)
        old = json.loads(raw)
        _changes, new_n = self._write(tid, meta["head"], cur, old, [{"op": "restore", "from": n}],
                                      f"Retour à la version {n}", "toi")
        self.p.db.execute("UPDATE timeline_versions SET json=? WHERE timeline_id=? AND n=?", (raw, tid, new_n))
        return new_n

    def label(self, tid: str, n: int, label: str | None) -> None:
        self.p.db.execute("UPDATE timeline_versions SET label=? WHERE timeline_id=? AND n=?",
                          (label.strip()[:60] if label else None, tid, n))

    def versions(self, tid: str) -> list[dict]:
        return [{"n": r["n"], "message": r["message"], "author": r["author"], "label": r["label"],
                 "created_at": r["created_at"], "ops": json.loads(r["ops_json"])}
                for r in self.p.db.query("SELECT n, message, author, label, created_at, ops_json FROM timeline_versions"
                                         " WHERE timeline_id=? ORDER BY n", (tid,))]

    def delete(self, tid: str) -> None:
        with self.p.db.transaction() as db:
            db.execute("DELETE FROM timeline_versions WHERE timeline_id=?", (tid,))
            db.execute("DELETE FROM timelines WHERE id=?", (tid,))


def summary_for_ai(tl: dict, media: dict[str, dict]) -> list[dict[str, Any]]:
    lay = layout(tl)
    return [{"n": i + 1, "id": c["id"], "debut": round(lay[i]["start"], 1), "duree": round(clip_duration(c), 1),
             "rush": media.get(c["media_id"], {}).get("filename"), "section": c.get("section"),
             "verrouille": bool(c.get("locked")), "transition": (c.get("transition") or {}).get("type", "cut"),
             "raison": c.get("reason")} for i, c in enumerate(tl["clips"])]
