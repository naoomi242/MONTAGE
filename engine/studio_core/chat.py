"""Chat Editor : une demande en français → une liste d'opérations sur la timeline.

1. Règles (toujours disponibles) pour les demandes courantes.
2. Sinon, si l'IA locale est installée, elle traduit la demande en opérations JSON,
   chacune vérifiée (plans existants, plans verrouillés respectés) avant d'être appliquée.
Le résultat est une nouvelle version, avec la liste des changements (avant/après).
"""

from __future__ import annotations

import json
import re
import unicodedata

from . import director, llm, music, profiles
from . import timeline as T

NUM_WORDS = {"un": 1, "une": 1, "premier": 1, "premiere": 1, "deux": 2, "deuxieme": 2, "second": 2, "seconde": 2,
             "trois": 3, "troisieme": 3, "quatre": 4, "quatrieme": 4, "cinq": 5, "cinquieme": 5, "six": 6,
             "sixieme": 6, "sept": 7, "huit": 8, "neuf": 9, "dix": 10, "dernier": -1, "derniere": -1}
TRANS = {"fondu au noir": "fadeblack", "fondu": "fade", "flash": "flash", "zoom": "zoom", "whip": "whip",
         "file": "whip", "glisse": "slide", "slide": "slide", "cercle": "circle", "coupe": "cut", "cut": "cut"}
LOOK_WORDS = {"noir et blanc": "noir_et_blanc", "n&b": "noir_et_blanc", "chaud": "chaud", "froid": "froid",
              "cinema": "cinema", "cinematique": "cinema", "naturel": "naturel", "vif": "vif", "sature": "vif",
              "pastel": "pastel"}
LEVELS = ["minimal", "balanced", "creative"]

HELP = ("Exemples : « supprime le plan 3 », « déplace le plan 5 au début », « raccourcis le plan 2 de 1 s », "
        "« plus dynamique », « plus calme », « change la musique », « sans musique », « musique moins forte », "
        "« ajoute le titre \"Promo 2026\" », « ajoute le texte \"Bravo !\" à 12 s », « sous-titres », "
        "« en noir et blanc », « fondu entre tous les plans », « verrouille le plan 4 », "
        "« refais les 20 premières secondes », « coupe le plan 2 en deux ».")


def norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower().replace("’", "'"))
    return "".join(c for c in t if not unicodedata.combining(c))


def _num(tok: str) -> int | None:
    if tok.isdigit():
        return int(tok)
    return NUM_WORDS.get(tok)


def _clip_refs(text: str, tl: dict) -> list[int]:
    """Indices (0-based) des plans mentionnés : « plan 3 », « plans 2 et 4 », « dernier plan »."""
    n = len(tl["clips"])
    out = []
    for m in re.finditer(r"plans?\s+((?:n[°o]\s*)?\w+(?:\s*(?:,|et|a)\s*\w+)*)", text):
        for tok in re.split(r"\s*(?:,|et)\s*", m.group(1)):
            rng = re.match(r"(\w+)\s*a\s*(\w+)", tok)
            if rng and _num(rng.group(1)) and _num(rng.group(2)):
                out += list(range(_num(rng.group(1)) - 1, _num(rng.group(2))))
                continue
            k = _num(tok.strip().replace("n°", "").replace("no", "").strip())
            if k is not None:
                out.append(n - 1 if k == -1 else k - 1)
    for m in re.finditer(r"(dernier|premier|deuxieme|troisieme|quatrieme|cinquieme)\s+plan", text):
        k = NUM_WORDS[m.group(1)]
        out.append(n - 1 if k == -1 else k - 1)
    return [i for i in dict.fromkeys(out) if 0 <= i < n]


def _seconds(text: str) -> float | None:
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(s\b|sec|seconde)", text)
    return float(m.group(1).replace(",", ".")) if m else None


def _quoted(raw: str) -> str | None:
    m = re.search(r"[\"«“]\s*(.+?)\s*[\"»”]", raw)
    return m.group(1) if m else None


def parse_rules(raw: str, tl: dict, project=None) -> tuple[list[dict], str] | None:
    """Renvoie (opérations, explication) ou None si la demande n'est pas comprise par les règles."""
    t = norm(raw)
    refs = _clip_refs(t, tl)
    clips = tl["clips"]
    secs = _seconds(t)

    if re.search(r"\b(annule|undo)\b", t) and len(t) < 30:
        return [{"op": "__undo__"}], "Dernière modification annulée."
    if m := re.search(r"refai[st]?\s+(?:les\s+)?(\d+)\s+premieres?\s+secondes", t):
        return [{"op": "__regen__", "start": 0.0, "end": float(m.group(1))}], \
            f"Je refais les {m.group(1)} premières secondes (plans verrouillés conservés)."
    if m := re.search(r"refai[st]?\s+(?:les\s+)?(\d+)\s+dernieres?\s+secondes", t):
        total = T.total_duration(tl)
        return [{"op": "__regen__", "start": max(0, total - float(m.group(1))), "end": total + 1}], \
            f"Je refais les {m.group(1)} dernières secondes."
    if re.search(r"\b(deverrouille|debloque)", t) and refs:
        return [{"op": "lock", "clip_ids": [clips[i]["id"] for i in refs], "locked": False}], "Plans déverrouillés."
    if re.search(r"\b(verrouille|bloque|garde absolument|ne touche pas)", t) and refs:
        return [{"op": "lock", "clip_ids": [clips[i]["id"] for i in refs], "locked": True}], \
            "Plans verrouillés : ni moi ni l'IA ne les modifierons."
    if re.search(r"\b(supprime|enleve|retire|vire|efface)\b", t) and refs and "texte" not in t and "titre" not in t:
        return [{"op": "delete_clip", "clip_id": clips[i]["id"]} for i in refs], f"Plan(s) {', '.join(str(i + 1) for i in refs)} supprimé(s)."
    if re.search(r"\b(deplace|mets|place)\b", t) and refs:
        i = refs[0]
        if "debut" in t:
            to = 0
        elif "fin" in t:
            to = len(clips) - 1
        elif m := re.search(r"apres (?:le )?plan (\w+)", t):
            k = _num(m.group(1)) or 1
            k = len(clips) if k == -1 else k
            to = min(len(clips) - 1, k - 1 if k - 1 > i else k)
        elif m := re.search(r"(?:en )?position (\w+)", t):
            to = (_num(m.group(1)) or 1) - 1
        else:
            return None
        return [{"op": "move_clip", "clip_id": clips[i]["id"], "to_index": to}], f"Plan {i + 1} déplacé."
    if re.search(r"(coupe|scinde|divise).*en deux", t) and refs:
        c = clips[refs[0]]
        return [{"op": "split_clip", "clip_id": c["id"], "src_time": round((c["src_in"] + c["src_out"]) / 2, 3)}], \
            f"Plan {refs[0] + 1} coupé en deux."
    if re.search(r"\b(raccourci|plus court|reduis)", t) and refs:
        ops = []
        for i in refs:
            c = clips[i]
            d = c["src_out"] - c["src_in"]
            cut = secs if secs else d * 0.3
            ops.append({"op": "trim_clip", "clip_id": c["id"], "src_in": c["src_in"] + cut / 2,
                        "src_out": c["src_out"] - cut / 2})
        return ops, "Plan(s) raccourci(s)."
    if re.search(r"\b(rallonge|plus long|allonge)", t) and refs:
        ops = []
        for i in refs:
            c = clips[i]
            add = secs if secs else (c["src_out"] - c["src_in"]) * 0.4
            ops.append({"op": "trim_clip", "clip_id": c["id"], "src_in": c["src_in"] - add / 2,
                        "src_out": c["src_out"] + add / 2})
        return ops, "Plan(s) rallongé(s) (dans la limite du rush)."
    if re.search(r"(ralenti|slow)", t) and refs:
        return [{"op": "set_clip", "clip_id": clips[i]["id"], "fields": {"speed": 0.5}} for i in refs], \
            "Ralenti ×0,5 appliqué (fluide seulement si le rush est filmé à 50/60 i/s ou plus)."
    if re.search(r"(vitesse normale|sans ralenti)", t) and refs:
        return [{"op": "set_clip", "clip_id": clips[i]["id"], "fields": {"speed": 1.0}} for i in refs], "Vitesse normale."
    if "zoom" in t and refs and "transition" not in t:
        z = None if re.search(r"(sans|enleve|retire|supprime).*zoom", t) else {"from": 1.0, "to": 1.12}
        return [{"op": "set_clip", "clip_id": clips[i]["id"], "fields": {"zoom": z}} for i in refs], \
            "Zoom retiré." if z is None else "Zoom progressif ajouté."
    if "transition" in t or re.search(r"\b(fondu|flash|whip)\b", t) and ("entre" in t or "partout" in t or "tous" in t or refs):
        kind = next((v for k, v in TRANS.items() if k in t), "fade")
        dur = 0.25 if kind in ("flash", "zoom", "whip", "slide") else 0.5
        targets = refs if refs and not re.search(r"(tous|partout|toutes)", t) else list(range(1, len(clips)))
        tr = {"type": kind} if kind == "cut" else {"type": kind, "duration": dur}
        ops = [{"op": "set_clip", "clip_id": clips[i]["id"], "fields": {"transition": tr}}
               for i in targets if i > 0 and not clips[i].get("locked")]
        return ops, f"Transition « {kind} » appliquée sur {len(ops)} raccord(s)."
    if re.search(r"(volume|son).*(plan)", t) and refs:
        vol = 0.0 if re.search(r"(coupe|muet|sans son|mute)", t) else (1.0 if re.search(r"(fort|monte)", t) else 0.3)
        return [{"op": "set_clip", "clip_id": clips[i]["id"], "fields": {"volume": vol}} for i in refs], "Volume modifié."
    if re.search(r"(sans musique|enleve la musique|retire la musique|supprime la musique|pas de musique)", t):
        return [{"op": "set_music", "music": None}], "Musique retirée (le son des rushs est conservé)."
    if re.search(r"musique.*(moins fort|plus bas|baisse)|baisse.*musique", t):
        m = dict(tl.get("music") or {})
        if not m:
            return [], "Il n'y a pas de musique."
        m["volume"] = round(max(0.1, m.get("volume", 0.8) * 0.7), 2)
        return [{"op": "set_music", "music": m}], f"Musique baissée ({int(m['volume'] * 100)} %)."
    if re.search(r"musique.*(plus fort|monte)|monte.*musique", t):
        m = dict(tl.get("music") or {})
        if not m:
            return [], "Il n'y a pas de musique."
        m["volume"] = round(min(1.5, m.get("volume", 0.8) * 1.3), 2)
        return [{"op": "set_music", "music": m}], f"Musique montée ({int(m['volume'] * 100)} %)."
    if re.search(r"(change|autre|remplace).*(musique|son|morceau)", t):
        cur = (tl.get("music") or {}).get("track_id")
        sug = music.suggest(tl.get("intensity", "balanced"), T.total_duration(tl), limit=1,
                            exclude={cur} if cur else None)
        if not sug:
            return [], "Aucune autre musique dans ta bibliothèque (onglet Musique pour en ajouter)."
        tr = music.get_track(sug[0]["id"])
        m = music.music_for_timeline(tr, T.total_duration(tl), volume=(tl.get("music") or {}).get("volume", 0.75))
        return [{"op": "set_music", "music": m}, {"op": "__snap__"}], \
            f"Musique remplacée par « {tr['title']} » ; le montage est conservé, seules les coupes sont recalées sur les temps."
    if re.search(r"(plus dynamique|plus rythme|plus nerveux|plus energique|plus de peps)", t):
        lvl = LEVELS[min(2, LEVELS.index(tl.get("intensity", "balanced")) + 1)]
        return [{"op": "__rebuild__", "intensity": lvl}], f"Montage refait en intensité « {lvl} » (plans verrouillés conservés)."
    if re.search(r"(plus calme|plus pose|plus doux|moins rapide|plus lent)", t) and not refs:
        lvl = LEVELS[max(0, LEVELS.index(tl.get("intensity", "balanced")) - 1)]
        return [{"op": "__rebuild__", "intensity": lvl}], f"Montage refait en intensité « {lvl} » (plans verrouillés conservés)."
    for k, v in LOOK_WORDS.items():
        if re.search(rf"\b{re.escape(k)}\b", t) and re.search(r"(couleur|en |look|style|rends|passe|mets)", t):
            return [{"op": "set", "fields": {"look": v}}], f"Couleurs : {v.replace('_', ' ')}."
    if "grain" in t:
        g = 0 if re.search(r"(sans|enleve|retire)", t) else 8
        return [{"op": "set", "fields": {"grain": g}}], "Grain " + ("retiré." if g == 0 else "ajouté.")
    if re.search(r"sous.?titre", t):
        on = not re.search(r"(sans|enleve|retire|supprime|desactive)", t)
        return [{"op": "set", "fields": {"captions": on}}], "Sous-titres " + ("activés." if on else "désactivés.")
    if re.search(r"\b(ajoute|mets|ecris)\b.*\btitre\b", t) and (q := _quoted(raw)):
        return [{"op": "add_text", "text": q, "start": 0.4, "duration": 3.0, "style": "title"}], f"Titre « {q} » ajouté."
    if re.search(r"\b(ajoute|mets|ecris)\b.*\btexte\b", t) and (q := _quoted(raw)):
        at = 0.0
        if m := re.search(r"a\s+(\d+(?:[.,]\d+)?)\s*s", t):
            at = float(m.group(1).replace(",", "."))
        elif refs:
            at = T.layout(tl)[refs[0]]["start"] + 0.2
        style = "end" if "fin" in t else "lower" if "bas" in t else "free"
        if style == "end":
            at = max(0, T.total_duration(tl) - 3.2)
        return [{"op": "add_text", "text": q, "start": at, "duration": 3.0, "style": style}], f"Texte « {q} » ajouté."
    if re.search(r"(supprime|enleve|retire).*(titre|texte)", t) and tl["texts"]:
        q = _quoted(raw)
        targets = [x for x in tl["texts"] if (q and norm(q) in norm(x["text"])) or (not q and ("titre" in t and x["style"] == "title"))]
        if not targets and not q:
            targets = tl["texts"][-1:]
        return [{"op": "delete_text", "text_id": x["id"]} for x in targets], f"{len(targets)} texte(s) supprimé(s)."
    if m := re.search(r"(?:duree|dure|fais)\s+(\d+)\s*(s|sec|secondes)\b", t):
        return [{"op": "__rebuild__", "target": float(m.group(1))}], f"Montage refait pour durer environ {m.group(1)} s."
    return None


OP_SCHEMA = {
    "type": "object",
    "properties": {
        "reponse": {"type": "string"},
        "operations": {"type": "array", "items": {"type": "object"}},
    },
    "required": ["reponse", "operations"],
}


def parse_ai(raw: str, tl: dict, media: dict) -> tuple[list[dict], str]:
    system = ("Tu es l'assistant de montage d'un logiciel vidéo. Tu transformes la demande de l'utilisateur en "
              "opérations JSON sur la timeline. N'utilise que les identifiants de plans fournis. Ne modifie jamais "
              "un plan verrouillé. Réponds uniquement en JSON.")
    ops_doc = (
        "Opérations possibles :\n"
        '{"op":"delete_clip","clip_id":ID} · {"op":"move_clip","clip_id":ID,"to_index":N (0 = début)} · '
        '{"op":"trim_clip","clip_id":ID,"src_in":S,"src_out":S} · '
        '{"op":"set_clip","clip_id":ID,"fields":{"transition":{"type":"cut|fade|fadeblack|flash|zoom|whip|slide|circle","duration":0.4},'
        '"volume":0-1.5,"speed":0.5-2,"zoom":{"from":1,"to":1.1}|null}} · '
        '{"op":"lock","clip_ids":[ID],"locked":true} · '
        '{"op":"add_text","text":"…","start":S,"duration":S,"style":"title|section|lower|end|free"} · '
        '{"op":"set","fields":{"look":"naturel|chaud|froid|cinema|vif|pastel|noir_et_blanc","captions":bool,"grain":0-20}}'
    )
    user = (f"{ops_doc}\n\nTimeline (durée {T.total_duration(tl):.1f} s, intensité {tl.get('intensity')}) :\n"
            f"{json.dumps(T.summary_for_ai(tl, media), ensure_ascii=False)}\n"
            f"Textes : {json.dumps([{'id': x['id'], 'texte': x['text'], 'debut': x['start']} for x in tl['texts']], ensure_ascii=False)}\n\n"
            f"Demande : {raw}\n"
            'Réponds : {"reponse": "explication courte en français", "operations": [...]}')
    r = llm.ask_json(system, user, OP_SCHEMA)
    ops = [o for o in r.get("operations", []) if isinstance(o, dict) and o.get("op") in
           {"delete_clip", "move_clip", "trim_clip", "set_clip", "lock", "add_text", "set", "split_clip"}]
    return ops, str(r.get("reponse", ""))[:400] or "Modifications proposées par l'IA locale."


def handle(project, store: T.Store, tid: str, raw: str) -> dict:
    tl, meta = store.get(tid)
    media = store.media_map()
    parsed = parse_rules(raw, tl, project)
    source = "règles"
    if parsed is None:
        if llm.text_ready():
            try:
                ops, reply = parse_ai(raw, tl, media)
                parsed, source = (ops, reply), "ia"
            except llm.LLMError as exc:
                return {"ok": False, "reply": f"L'IA locale n'a pas compris ({exc}). {HELP}"}
        else:
            return {"ok": False, "reply": "Je n'ai pas compris cette demande avec les règles intégrées, et l'IA "
                                          "locale (Ollama) n'est pas installée pour les demandes libres. " + HELP}
    ops, reply = parsed
    if not ops:
        return {"ok": False, "reply": reply}
    special = ops[0]["op"]
    try:
        if special == "__undo__":
            n = store.undo(tid)
            return {"ok": True, "reply": reply, "version": n, "changes": ["Retour à la version précédente"]}
        if special == "__regen__":
            new = director.regenerate_range(project, tl, ops[0]["start"], ops[0]["end"], {})
            new_tl, changes, n = _commit_full(store, tid, tl, new, raw)
        elif special == "__rebuild__":
            opts = {"name": tl["name"], "target": ops[0].get("target", T.total_duration(tl)),
                    "intensity": ops[0].get("intensity", tl.get("intensity")), "ratio": tl["format"]["ratio"],
                    "profile_id": tl.get("profile_id"), "music_mode": "manual" if tl.get("music") else "none",
                    "track_id": (tl.get("music") or {}).get("track_id"),
                    "title": next((x["text"] for x in tl["texts"] if x["style"] == "title"), ""),
                    "seed": meta["version"]}
            new = director.build(project, opts, previous=tl)
            new_tl, changes, n = _commit_full(store, tid, tl, new, raw)
        else:
            snap = any(o["op"] == "__snap__" for o in ops)
            ops = [o for o in ops if not o["op"].startswith("__")]
            if snap:
                new = T.apply_ops(tl, ops, media)
                director.snap_to_beats(new, media)
                new_tl, changes, n = _commit_full(store, tid, tl, new, raw, ops)
            else:
                new_tl, changes, n = store.commit(tid, ops, raw, author="chat:" + source)
                learn_from_ops(project, tl, ops)
    except T.LockedError as exc:
        return {"ok": False, "reply": str(exc)}
    except (T.TimelineError, KeyError) as exc:
        return {"ok": False, "reply": f"Impossible : {exc}"}
    return {"ok": True, "reply": reply, "version": n, "changes": changes or ["Aucun changement visible"],
            "source": source}


def _commit_full(store: T.Store, tid: str, cur: dict, new: dict, msg: str, ops: list | None = None):
    # les plans verrouillés doivent être identiques avant/après
    before = {c["id"]: c for c in cur["clips"] if c.get("locked")}
    after = {c["id"]: c for c in new["clips"]}
    for cid, c in before.items():
        if after.get(cid) != c:
            raise T.LockedError("Un plan verrouillé aurait été modifié : opération refusée.")
    return store.commit(tid, [{"op": "replace_all", "timeline": new}], msg, author="chat")


def learn_from_ops(p, tl: dict, ops: list[dict]) -> None:
    """Apprentissage : ce que l'utilisateur supprime, raccourcit ou verrouille."""
    prof = tl.get("profile_id")
    by_id = {c["id"]: c for c in tl["clips"]}
    for op in ops:
        ids = op.get("clip_ids") or [op.get("clip_id", "")]
        for cid in ids:
            c = by_id.get(cid)
            if c is None:
                continue
            shot = p.db.query_one("SELECT flags_json, category FROM shots WHERE id=?", (c.get("shot_id"),)) \
                if c.get("shot_id") else None
            if op["op"] == "delete_clip":
                profiles.learn(prof, "delete", flags=json.loads(shot["flags_json"]) if shot else [],
                               category=shot["category"] if shot else None)
            elif op["op"] == "trim_clip" and "src_in" in op and "src_out" in op:
                old = c["src_out"] - c["src_in"]
                if old > 0:
                    profiles.learn(prof, "length", ratio=(op["src_out"] - op["src_in"]) / old)
            elif op["op"] == "lock" and op.get("locked", True) and shot:
                profiles.learn(prof, "keep", category=shot["category"])
