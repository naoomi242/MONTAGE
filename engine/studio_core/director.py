"""Monteur automatique : choisit les plans, construit le récit et produit une timeline.

Deux modes, tous deux réels et déterministes à paramètres égaux :
- **IA locale** (Ollama, modèle texte) : l'IA reçoit la liste des meilleurs plans
  (descriptions, phrases dites, scores) et renvoie l'ordre et les sections du récit
  en JSON ; chaque identifiant est vérifié avant d'être utilisé.
- **Règles** (sans IA installée) : ordre chronologique, quatre actes
  (introduction, montée, point culminant, conclusion), meilleurs plans de chaque acte.

Ensuite, des règles fixes appliquent le rythme, les transitions, les zooms et la
synchronisation sur la musique selon l'intensité (Minimal / Équilibré / Créatif).
"""

from __future__ import annotations

import json
import math
import random
import re
from typing import Any

from . import llm, music, profiles
from . import timeline as T
from .vision import heuristic_category, highlight_score

BAD = {"flou", "sombre", "surexpose", "tremble"}
SECTION_SHARE = {"intro": 0.15, "build": 0.4, "climax": 0.3, "outro": 0.15}
SECTION_LABEL = {"intro": "Introduction", "build": "Montée", "climax": "Point culminant", "outro": "Conclusion"}
BASE_LEN = {"minimal": 4.2, "balanced": 2.8, "creative": 1.7}
FILLERS = re.compile(r"^(euh+|heu+|hum+|hm+|mmh+|bah|ben|beh)[\W]*$", re.I)


# --------------------------------------------------------------- données
def _media(project) -> dict[str, dict]:
    out = {}
    for i, r in enumerate(project.db.query("SELECT * FROM media WHERE status='ok' ORDER BY imported_at, filename")):
        info = json.loads(r["info_json"])
        out[r["id"]] = {"id": r["id"], "kind": r["kind"], "filename": r["filename"], "duration": info.get("duration") or 0,
                        "creation": info.get("creation_time") or "", "order": i, "fps": info.get("fps") or 30,
                        "has_audio": info.get("has_audio"), "w": info.get("display_width"), "h": info.get("display_height")}
    return out


def candidates(project, prof: dict, exclude_shots: set[str] = frozenset()) -> list[dict]:
    media = _media(project)
    speech: dict[str, list[dict]] = {}
    for r in project.db.query("SELECT media_id, segments_json FROM transcripts"):
        speech[r["media_id"]] = json.loads(r["segments_json"])
    shots = project.db.query("SELECT * FROM shots ORDER BY media_id, idx")
    cands = []
    for s in shots:
        m = media.get(s["media_id"])
        if m is None or m["kind"] != "video" or s["id"] in exclude_shots:
            continue
        flags = json.loads(s["flags_json"])
        metrics = json.loads(s["metrics_json"])
        faces = json.loads(s.get("faces_json") or "[]")
        has_speech = any(seg["start"] < s["end"] and seg["end"] > s["start"] for seg in speech.get(s["media_id"], []))
        cat = s.get("category") or heuristic_category(faces, metrics, has_speech)[0]
        score = s.get("score")
        if score is None:
            score = highlight_score(metrics, flags, faces, has_speech, None, 0.0)
        score -= profiles.preference_penalty(prof, flags, cat)
        cands.append({"kind": "shot", "id": s["id"], "media_id": s["media_id"], "start": s["start"], "end": s["end"],
                      "flags": flags, "category": cat, "description": s.get("description"), "faces": faces,
                      "score": round(score, 1), "dup": s.get("dup_group"), "speech": has_speech,
                      "chrono": (m["creation"], m["order"], s["start"]), "fps": m["fps"]})
    # citations : phrases dites (A-roll), coupées sur les mots, sans « euh » au début ni à la fin
    for mid, segs in speech.items():
        m = media.get(mid)
        if m is None or m["kind"] != "video":
            continue
        for k, seg in enumerate(segs):
            words = [w for w in seg.get("words", [])]
            while words and FILLERS.match(words[0]["w"].strip()):
                words.pop(0)
            while words and FILLERS.match(words[-1]["w"].strip()):
                words.pop()
            if not words:
                continue
            a, b = max(0.0, words[0]["s"] - 0.12), min(m["duration"], words[-1]["e"] + 0.25)
            if not (1.2 <= b - a <= 12):
                continue
            conf = sum(w["p"] for w in words) / len(words)
            qid = f"q_{mid}_{k}"
            if qid in exclude_shots:
                continue
            text = " ".join(w["w"].strip() for w in words)
            cands.append({"kind": "quote", "id": qid, "media_id": mid, "start": round(a, 3), "end": round(b, 3),
                          "flags": [], "category": "discours", "description": text, "faces": [],
                          "score": round(48 + 20 * conf + min(len(words), 20) * 0.6, 1), "dup": None, "speech": True,
                          "chrono": (m["creation"], m["order"], a), "fps": m["fps"], "text": text})
    return cands


def _filter(cands: list[dict]) -> list[dict]:
    for c in cands:  # plans à problème : gardés seulement en dernier recours
        if c["kind"] == "shot" and set(c["flags"]) & BAD:
            c["score"] -= 40
    good = cands
    best: dict[str, dict] = {}
    out = []
    for c in good:
        if c["dup"]:
            if c["dup"] not in best or c["score"] > best[c["dup"]]["score"]:
                best[c["dup"]] = c
        elif c["end"] - c["start"] >= 0.8:
            out.append(c)
    return out + list(best.values())


# ---------------------------------------------------------------- récit
def plan_rules(cands: list[dict], target: float, base: float, brief: str) -> tuple[list[tuple[dict, str]], list[str]]:
    shots = sorted([c for c in cands if c["kind"] == "shot"], key=lambda c: c["chrono"])
    quotes = sorted([c for c in cands if c["kind"] == "quote"], key=lambda c: -c["score"])
    brief_words = {w for w in re.findall(r"\w{4,}", brief.lower())}
    if brief_words:
        for q in quotes:
            if brief_words & set(re.findall(r"\w{4,}", q["text"].lower())):
                q["score"] += 15
        quotes.sort(key=lambda c: -c["score"])
    n = len(shots)
    order = list(SECTION_SHARE)
    shares = list(SECTION_SHARE.values())
    # section de chaque plan d'après sa place chronologique
    for i, c in enumerate(shots):
        acc = 0.0
        for sec, sh in zip(order, shares):
            acc += sh
            if i < n * acc or sec == "outro":
                c["_sec"] = sec
                break
    notes = ["Montage construit par règles : ordre chronologique en quatre actes, meilleurs plans de chaque acte."]
    budgets = {sec: target * SECTION_SHARE[sec] for sec in order}
    chosen: list[tuple[dict, str]] = []
    used_quotes = 0
    max_quotes = 2 if target <= 90 else 3
    for sec in ("intro", "outro", "climax"):
        q = next((q for q in quotes if not q.get("_used")), None)
        if q and used_quotes < max_quotes and (q["end"] - q["start"]) < budgets[sec] * (1.2 if sec != "climax" else 0.6):
            q["_used"] = True
            used_quotes += 1
            chosen.append((q, sec))
            budgets[sec] -= q["end"] - q["start"]
    quota = {sec: max(1, round(max(0.0, budgets[sec]) / base)) for sec in order}
    count = {sec: 0 for sec in order}
    pool = list(shots)
    while pool and sum(count.values()) < sum(quota.values()):
        best = max(pool, key=lambda c: c["score"] + (15 if count[c["_sec"]] < quota[c["_sec"]] else -15))
        if best["score"] < 15 and len(chosen) >= 3:
            break  # plus que des plans de mauvaise qualité
        pool.remove(best)
        chosen.append((best, best["_sec"]))
        count[best["_sec"]] += 1
    rank = {sec: i for i, sec in enumerate(order)}
    chosen.sort(key=lambda x: (rank[x[1]], x[0]["chrono"]))
    plan = chosen
    return plan, notes


AI_SCHEMA = {
    "type": "object",
    "properties": {
        "titre": {"type": "string"},
        "plans": {"type": "array", "items": {"type": "object", "properties": {
            "id": {"type": "string"}, "section": {"type": "string", "enum": list(SECTION_SHARE)},
            "raison": {"type": "string"}}, "required": ["id", "section"]}},
    },
    "required": ["titre", "plans"],
}


def plan_ai(cands: list[dict], target: float, base: float, brief: str, title: str | None,
            intensity: str) -> tuple[list[tuple[dict, str]], list[str], str | None]:
    pool = sorted(cands, key=lambda c: -c["score"])[:90]
    pool.sort(key=lambda c: c["chrono"])
    by_id = {c["id"]: c for c in pool}
    lines = []
    for i, c in enumerate(pool):
        lines.append({"id": c["id"], "ordre": i + 1, "type": "phrase" if c["kind"] == "quote" else "plan",
                      "duree": round(c["end"] - c["start"], 1), "categorie": c["category"],
                      "description": (c.get("text") or c.get("description") or "")[:140], "score": c["score"]})
    want = max(4, round(target / base))
    system = ("Tu es un monteur vidéo professionnel. Tu construis le récit d'un montage souvenir à partir d'une "
              "liste de plans déjà analysés. Réponds uniquement en JSON.")
    user = (f"Objectif : montage de {target:.0f} secondes, intensité « {intensity} », environ {want} plans "
            f"(dont 1 à 3 phrases dites, choisies pour leur sens).\n"
            f"Consignes de l'utilisateur : {brief or 'aucune'}\nTitre souhaité : {title or 'à proposer'}\n"
            "Structure : intro (mise en place), build (montée), climax (moment le plus fort), outro (émotion, fin).\n"
            "Garde globalement l'ordre chronologique (champ « ordre »), évite les plans trop semblables, "
            "privilégie les scores élevés.\n"
            "Réponds : {\"titre\": \"…\", \"plans\": [{\"id\": \"…\", \"section\": \"intro|build|climax|outro\", "
            "\"raison\": \"…\"}]}\n\nPlans disponibles :\n" + json.dumps(lines, ensure_ascii=False))
    r = llm.ask_json(system, user, AI_SCHEMA)
    plan, seen = [], set()
    for p in r.get("plans", []):
        c = by_id.get(str(p.get("id")))
        if c is None or c["id"] in seen:
            continue  # identifiant inventé ou répété : ignoré
        seen.add(c["id"])
        c = dict(c, reason_ai=str(p.get("raison", ""))[:160])
        plan.append((c, p.get("section") if p.get("section") in SECTION_SHARE else "build"))
    if len(plan) < 3:
        raise llm.LLMError("Plan de montage de l'IA inutilisable")
    return plan, [f"Récit construit par l'IA locale ({llm.TEXT_MODEL}) ; plans vérifiés un par un."], r.get("titre")


# ---------------------------------------------------------- mise en forme
def _focus(c: dict) -> dict:
    faces = c.get("faces") or []
    if not faces:
        return {"x": 0.5, "y": 0.45}
    tw = sum(f["w"] * f["h"] for f in faces)
    x = sum((f["x"] + f["w"] / 2) * f["w"] * f["h"] for f in faces) / tw
    y = sum((f["y"] + f["h"] / 2) * f["w"] * f["h"] for f in faces) / tw
    return {"x": round(min(0.95, max(0.05, x)), 3), "y": round(min(0.95, max(0.05, y)), 3)}


def _transition(rng: random.Random, intensity: str, allowed: list[str], section_change: bool, first: bool) -> dict:
    if first:
        return {"type": "cut"}
    fancy = [t for t in allowed if t not in ("cut",)] or ["fade"]
    if intensity == "minimal":
        return {"type": "fade", "duration": 0.6} if section_change and "fade" in allowed else {"type": "cut"}
    if intensity == "balanced":
        if section_change:
            t = "fade" if "fade" in fancy else fancy[0]
            return {"type": t, "duration": 0.5}
        return {"type": "fade", "duration": 0.35} if rng.random() < 0.15 and "fade" in fancy else {"type": "cut"}
    # créatif
    if section_change or rng.random() < 0.35:
        return {"type": rng.choice(fancy), "duration": 0.25}
    return {"type": "cut"}


def _zoom(rng: random.Random, intensity: str) -> dict | None:
    r = rng.random()
    if intensity == "minimal":
        return {"from": 1.0, "to": 1.04} if r < 0.1 else None
    if intensity == "balanced":
        return {"from": 1.0, "to": 1.08} if r < 0.3 else None
    if r < 0.25:
        return {"from": 1.15, "to": 1.0}
    if r < 0.5:
        return {"from": 1.0, "to": 1.15}
    return None


def snap_to_beats(tl: dict, media: dict[str, dict]) -> None:
    """Aligne la fin des plans (non verrouillés, hors phrases dites) sur les temps de la musique."""
    m = tl.get("music") or {}
    beats = m.get("beats") or []
    if not beats or not m.get("snap", True) or len(tl["clips"]) < 2:
        return
    beats = sorted(beats)
    t = 0.0
    for i, c in enumerate(tl["clips"]):
        t -= T.trans_duration(tl, i)
        d = T.clip_duration(c)
        if c.get("locked") or c.get("role") == "a-roll":
            t += d
            continue
        end = t + d
        cands = [b for b in beats if b - t >= 0.7]
        if not cands:
            t += d
            continue
        target = min(cands, key=lambda b: abs(b - end))
        new_len = (target - t) * c.get("speed", 1.0)
        avail_end = media.get(c["media_id"], {}).get("duration", c["src_out"])
        shot_end = c.get("_shot_end", avail_end)
        new_out = c["src_in"] + new_len
        if new_out > min(avail_end, shot_end + 0.5):
            # pas assez de matière : on recule le point d'entrée si possible
            shift = new_out - min(avail_end, shot_end + 0.5)
            if c["src_in"] - shift >= max(0.0, c.get("_shot_start", 0.0) - 0.5):
                c["src_in"] = round(c["src_in"] - shift, 3)
                new_out -= shift
            else:
                t += d
                continue
        c["src_out"] = round(new_out, 3)
        t += T.clip_duration(c)


def _clip_window(c: dict, length: float) -> tuple[float, float]:
    a, b = c["start"], c["end"]
    if c["kind"] == "quote" or b - a <= length:
        return a, b
    mid = a + (b - a) * 0.5
    s = max(a, min(mid - length / 2, b - length))
    return round(s, 3), round(s + length, 3)


def build(project, opts: dict, previous: dict | None = None) -> dict:
    """Construit une timeline complète. `previous` : timeline dont on garde les plans verrouillés."""
    prof = profiles.get(opts.get("profile_id"))
    intensity = opts.get("intensity") or prof.get("intensity", "balanced")
    ratio = opts.get("ratio", "16:9")
    target = float(opts.get("target", 90))
    brief = (opts.get("brief") or "").strip()
    title = (opts.get("title") or "").strip() or None
    rng = random.Random(f"{project.id}:{opts.get('seed', 0)}:{intensity}")
    media = _media(project)
    L = prof.get("learned") or {}
    base = BASE_LEN[intensity] * float(L.get("length_factor", 1.0))

    keep = [c for c in (previous or {}).get("clips", []) if c.get("locked")]
    exclude = {c.get("shot_id") for c in keep if c.get("shot_id")}
    cands = _filter(candidates(project, prof, exclude))
    if not [c for c in cands if c["kind"] == "shot"]:
        raise T.TimelineError("Aucun plan analysé : importe des vidéos et attends la fin de l'analyse.")

    notes: list[str] = []
    ai_title = None
    if opts.get("use_ai", True) and llm.text_ready():
        try:
            plan, notes, ai_title = plan_ai(cands, target, base, brief, title, intensity)
        except llm.LLMError as exc:
            plan, notes = plan_rules(cands, target, base, brief)
            notes.insert(0, f"L'IA locale n'a pas pu construire le récit ({exc}) : règles utilisées.")
    else:
        plan, notes = plan_rules(cands, target, base, brief)
        if not llm.status()["ollama"]:
            notes.append("IA locale (Ollama) non installée : récit par règles. Voir Réglages IA.")

    # musique
    music_meta = None
    mode = opts.get("music_mode", "auto")
    track = None
    if mode == "manual" and opts.get("track_id"):
        track = music.get_track(opts["track_id"])
    elif mode == "auto":
        sug = music.suggest(intensity, target, limit=1)
        track = music.get_track(sug[0]["id"]) if sug else None
        if not sug:
            notes.append("Aucune musique dans ta bibliothèque : montage sans musique (onglet Musique pour en ajouter).")
    if track:
        music_meta = music.music_for_timeline(track, target, volume=0.75)
        beat = 60 / track["bpm"] if track.get("bpm") else None
        if beat:  # longueur des plans = nombre entier de temps
            beats_per = max(2 if intensity != "minimal" else 4, round(base / beat))
            base = beats_per * beat
        notes.append(f"Musique : {track['title']} ({track.get('bpm', 0):.0f} BPM), coupes calées sur les temps.")

    tl = T.empty(opts.get("name") or "Montage", ratio)
    tl.update(intensity=intensity, profile_id=prof["id"], look=prof.get("look", "naturel"),
              grain=prof.get("grain", 0), vignette=prof.get("vignette", 0.0), font=prof.get("font", "Avenir Next"),
              title_color=prof.get("title_color", "#FFFFFF"), accent_color=prof.get("accent_color", "#F5C542"),
              captions=bool(prof.get("captions")), music=music_meta)
    allowed = prof.get("transitions") or ["cut", "fade"]

    total = 0.0
    prev_sec = None
    clips = []
    for c, sec in plan:
        if total >= target * 1.02:
            break
        length = base * (1.25 if sec == "intro" and intensity != "creative" else 1.0)
        a, b = _clip_window(c, length)
        clip = {
            "id": T.new_id("c"), "media_id": c["media_id"], "src_in": a, "src_out": b, "speed": 1.0,
            "volume": 1.0 if c["kind"] == "quote" or not music_meta else 0.25,
            "transition": _transition(rng, intensity, allowed, prev_sec is not None and sec != prev_sec, not clips),
            "zoom": None if c["kind"] == "quote" else _zoom(rng, intensity),
            "focus": _focus(c), "locked": False, "role": "a-roll" if c["kind"] == "quote" else "b-roll",
            "section": sec, "shot_id": c["id"], "_shot_start": c["start"], "_shot_end": c["end"],
            "reason": c.get("reason_ai") or _reason(c, sec),
        }
        # ralenti réel seulement si le rush est filmé à 50 i/s ou plus
        if intensity == "creative" and sec == "climax" and c["fps"] >= 50 and c["kind"] == "shot" and \
                not any(x.get("speed", 1) < 1 for x in clips):
            clip["speed"] = 0.5
            clip["src_out"] = round(min(c["end"], clip["src_in"] + length * 0.5), 3)
        clips.append(clip)
        total += T.clip_duration(clip) - (clip["transition"].get("duration", 0) if clip["transition"]["type"] != "cut" else 0)
        prev_sec = sec

    # plans verrouillés de la version précédente : remis à leur place
    for c in keep:
        idx = next((i for i, x in enumerate(previous["clips"]) if x["id"] == c["id"]), len(clips))
        clips.insert(min(idx, len(clips)), c)
    tl["clips"] = clips
    # Peu de rushs : on rallonge les plans (dans les limites de chaque plan) pour approcher la durée visée
    short = target - T.total_duration(tl)
    if short > target * 0.1:
        grow = [c for c in clips if not c.get("locked") and c.get("role") != "a-roll" and "_shot_end" in c]
        room = sum(max(0.0, (c["_shot_end"] - c["_shot_start"]) - (c["src_out"] - c["src_in"])) for c in grow)
        k = min(1.0, short / room) if room > 0 else 0
        for c in grow:
            extra = max(0.0, (c["_shot_end"] - c["_shot_start"]) - (c["src_out"] - c["src_in"])) * k
            a = max(c["_shot_start"], c["src_in"] - extra / 2)
            c["src_out"] = round(min(c["_shot_end"], a + (c["src_out"] - c["src_in"]) + extra), 3)
            c["src_in"] = round(a, 3)
    snap_to_beats(tl, media)
    for c in tl["clips"]:
        c.pop("_shot_start", None)
        c.pop("_shot_end", None)

    final_title = title or ai_title
    if final_title:
        tl["texts"].append({"id": T.new_id("t"), "text": final_title[:80], "start": 0.4,
                            "duration": min(3.5, max(2.0, T.total_duration(tl) * 0.06)), "style": "title",
                            "locked": False})
    if intensity == "creative" and len(tl["clips"]) > 6:
        lay = T.layout(tl)
        for i, c in enumerate(tl["clips"]):
            if c.get("section") == "climax" and (i == 0 or tl["clips"][i - 1].get("section") != "climax"):
                tl["texts"].append({"id": T.new_id("t"), "text": opts.get("climax_text") or "Le grand moment",
                                    "start": round(lay[i]["start"] + 0.2, 2), "duration": 1.8, "style": "section",
                                    "locked": False})
    tl["notes"] = notes + [f"{len(tl['clips'])} plans, {T.total_duration(tl):.0f} s, intensité {intensity}."]
    T.validate(tl, {k: {"duration": v["duration"]} for k, v in media.items()})
    return tl


def _reason(c: dict, sec: str) -> str:
    bits = [SECTION_LABEL[sec]]
    if c["kind"] == "quote":
        bits.append(f"phrase : « {c['text'][:60]} »")
    else:
        bits.append(c["category"])
        if c.get("description"):
            bits.append(c["description"][:60])
        bits.append(f"score {c['score']:.0f}")
    return " · ".join(bits)


def regenerate_range(project, tl: dict, start: float, end: float, opts: dict) -> dict:
    """Refait seulement les plans (non verrouillés) compris entre `start` et `end` secondes."""
    lay = T.layout(tl)
    inside = [i for i, l in enumerate(lay) if l["start"] >= start - 0.05 and l["end"] <= end + 0.05
              and not tl["clips"][i].get("locked")]
    if not inside:
        raise T.TimelineError("Aucun plan modifiable dans cet intervalle.")
    span = sum(T.clip_duration(tl["clips"][i]) for i in inside)
    used = {c.get("shot_id") for c in tl["clips"]}
    o = dict(opts, target=span, music_mode="none", title="", seed=opts.get("seed", 0) + 1)
    prof = profiles.get(tl.get("profile_id"))
    cands = [c for c in _filter(candidates(project, prof)) if c["id"] not in used]
    if not cands:
        raise T.TimelineError("Plus aucun autre plan disponible pour remplacer ce passage.")
    base = BASE_LEN[tl.get("intensity", "balanced")]
    plan, _ = plan_rules(cands, span, base, o.get("brief", ""))
    rng = random.Random(f"{project.id}:{o['seed']}")
    new_clips, total = [], 0.0
    sec = tl["clips"][inside[0]].get("section") or "build"
    for c, _s in plan:
        if total >= span - 0.3:
            break
        a, b = _clip_window(c, min(base, span - total + 0.01) if span - total > 0.8 else base)
        clip = {"id": T.new_id("c"), "media_id": c["media_id"], "src_in": a, "src_out": b, "speed": 1.0,
                "volume": tl["clips"][inside[0]].get("volume", 1.0), "transition": {"type": "cut"},
                "zoom": _zoom(rng, tl.get("intensity", "balanced")) if c["kind"] == "shot" else None,
                "focus": _focus(c), "locked": False, "role": "a-roll" if c["kind"] == "quote" else "b-roll",
                "section": sec, "shot_id": c["id"], "reason": "Refait à ta demande · " + _reason(c, sec)}
        new_clips.append(clip)
        total += T.clip_duration(clip)
    out = json.loads(json.dumps(tl))
    first = inside[0]
    keep_tr = tl["clips"][first].get("transition")
    out["clips"] = [c for i, c in enumerate(tl["clips"]) if i not in inside]
    if new_clips:
        new_clips[0]["transition"] = keep_tr or {"type": "cut"}
    out["clips"][first:first] = new_clips
    return out


def ai_available() -> dict[str, Any]:
    st = llm.status()
    return {"text": st["text_ready"], "vision": st["vision_ready"], "ollama": st["ollama"]}


def round_half(x: float) -> float:
    return math.floor(x * 2 + 0.5) / 2
