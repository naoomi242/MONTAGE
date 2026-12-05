"""Phase 2b : ce que montre chaque plan (visages, catégorie, description, score « moment fort »).

- Visages : détecteur YuNet (OpenCV, modèle MIT de 230 Ko livré avec le logiciel).
- Description et catégorie : modèle de vision local Qwen2.5-VL via Ollama s'il est
  installé ; sinon catégorie ESTIMÉE par des règles (indiqué « estimée » dans l'interface).
- Score de moment fort : combinaison de la qualité, des visages, du mouvement,
  de la parole et du volume sonore.
"""

from __future__ import annotations

import json
import re
import threading
import unicodedata
from pathlib import Path

import cv2
import numpy as np

from . import llm
from .jobs import JobCancelled, JobContext, JobRunner

MODEL = Path(__file__).parent / "models" / "face_detection_yunet_2023mar.onnx"
CATEGORIES = ["portrait", "groupe", "foule", "discours", "cérémonie", "selfie", "action", "ambiance",
              "décor", "détail", "texte"]
_local = threading.local()


def detect_faces(img: np.ndarray, min_score: float = 0.75) -> list[dict]:
    """Visages trouvés dans une image BGR : boîtes normalisées (0-1) et score."""
    h, w = img.shape[:2]
    det = getattr(_local, "det", None)
    if det is None:
        det = cv2.FaceDetectorYN.create(str(MODEL), "", (w, h), min_score)
        _local.det = det
    det.setInputSize((w, h))
    det.setScoreThreshold(min_score)
    _n, faces = det.detect(img)
    out = []
    if faces is not None:
        for f in faces:
            x, y, fw, fh = (float(v) for v in f[:4])
            out.append({"x": round(max(0.0, x / w), 4), "y": round(max(0.0, y / h), 4),
                        "w": round(fw / w, 4), "h": round(fh / h, 4), "score": round(float(f[-1]), 3)})
    return out


def heuristic_category(faces: list[dict], metrics: dict, speech: bool) -> tuple[str, list[str]]:
    n = len(faces)
    biggest = max((f["w"] * f["h"] for f in faces), default=0)
    tags = []
    if n:
        tags.append(f"{n} visage(s)")
    if speech:
        tags.append("parole")
    if n >= 6:
        cat = "foule"
    elif n >= 3:
        cat = "groupe"
    elif n >= 1 and biggest > 0.12:
        cat = "selfie" if biggest > 0.25 else "portrait"
    elif n >= 1 and speech:
        cat = "discours"
    elif metrics.get("motion", 0) > 1.5 or metrics.get("change", 0) > 6:
        cat = "action"
    elif metrics.get("change", 0) < 0.4:
        cat = "décor"
    else:
        cat = "ambiance"
    if speech and cat in ("portrait", "selfie"):
        tags.append("interview")
    return cat, tags


VISION_PROMPT = (
    "Tu analyses une image extraite d'un rush vidéo personnel. Réponds UNIQUEMENT en JSON avec : "
    '"description" (une phrase en français, factuelle, 20 mots max), '
    f'"categorie" (une valeur parmi : {", ".join(CATEGORIES)}), '
    '"tags" (3 à 6 mots-clés en français, ex. diplôme, toge, rire, scène, applaudissements), '
    '"interet" (entier 0 à 10 : intérêt pour un montage souvenir dynamique).'
)
VISION_SCHEMA = {
    "type": "object",
    "properties": {"description": {"type": "string"}, "categorie": {"type": "string", "enum": CATEGORIES},
                   "tags": {"type": "array", "items": {"type": "string"}}, "interet": {"type": "integer"}},
    "required": ["description", "categorie", "tags", "interet"],
}


def highlight_score(metrics: dict, flags: list[str], faces: list[dict], speech: bool, interest: float | None,
                    loud: float) -> float:
    """0-100 : à quel point ce plan ferait un bon « moment fort »."""
    s = 50.0
    s -= 18 * sum(f in flags for f in ("flou", "sombre", "surexpose", "tremble"))
    s -= 6 * ("court" in flags)
    s += min(len(faces), 5) * 4 + (6 if faces and max(f["w"] for f in faces) > 0.12 else 0)
    s += min(metrics.get("change", 0), 10) * 1.2 + (4 if "mouvement" in flags else 0)
    s -= 6 * ("fixe" in flags and not faces)
    s += 8 if speech else 0
    s += loud * 10
    if interest is not None:
        s = 0.5 * s + 0.5 * (interest * 10)
    return round(max(0.0, min(100.0, s)), 1)


def _speech_spans(project, mid: str) -> list[tuple[float, float]]:
    row = project.db.query_one("SELECT segments_json FROM transcripts WHERE media_id=?", (mid,))
    return [(s["start"], s["end"]) for s in json.loads(row["segments_json"])] if row else []


def _loudness_profile(project, mid: str) -> tuple[np.ndarray, int] | None:
    p = project.waveform_path(mid)
    if not p.exists():
        return None
    data = json.loads(p.read_text())
    return np.asarray(data.get("peaks", []), dtype=float) / 255.0, int(data.get("rate", 50))


def describe_job(ctx: JobContext) -> None:
    project = ctx.project
    mid = ctx.job["media_id"]
    shots = project.db.query("SELECT * FROM shots WHERE media_id=? ORDER BY idx", (mid,))
    project.db.execute("UPDATE media SET vision_state='running' WHERE id=?", (mid,))
    ctx.runner.bus.publish("media", project_id=project.id, media_id=mid)
    try:
        use_vlm = llm.vision_ready()
        speech = _speech_spans(project, mid)
        loud = _loudness_profile(project, mid)
        kdir = project.keyframe_dir(mid)
        rescore = bool(ctx.payload.get("rescore"))
        for i, sh in enumerate(shots):
            ctx.check_cancelled()
            if rescore and sh.get("category_source") == "ia":
                continue  # description IA déjà faite : on ne la refait pas
            ctx.progress(i / max(1, len(shots)), "Description des plans" + (" (IA locale)" if use_vlm else ""))
            kfs = json.loads(sh["keyframes_json"])
            faces: list[dict] = []
            mid_img = None
            for k, kf in enumerate(kfs):
                img = cv2.imread(str(kdir / kf["file"]))
                if img is None:
                    continue
                f = detect_faces(img)
                if len(f) > len(faces):
                    faces = f
                if k == min(1, len(kfs) - 1):
                    mid_img = kdir / kf["file"]
            metrics = json.loads(sh["metrics_json"])
            flags = json.loads(sh["flags_json"])
            has_speech = any(a < sh["end"] and b > sh["start"] for a, b in speech)
            lvl = 0.0
            if loud is not None and len(loud[0]):
                a, b = int(sh["start"] * loud[1]), max(int(sh["start"] * loud[1]) + 1, int(sh["end"] * loud[1]))
                lvl = float(np.mean(loud[0][a:b])) if b <= len(loud[0]) + 1 and a < len(loud[0]) else 0.0
            cat, tags = heuristic_category(faces, metrics, has_speech)
            desc, source, interest = None, "estimée", None
            if use_vlm and mid_img is not None and not rescore:
                try:
                    r = llm.describe_image(mid_img, VISION_PROMPT, VISION_SCHEMA)
                    desc = str(r.get("description", ""))[:240] or None
                    if r.get("categorie") in CATEGORIES:
                        cat = r["categorie"]
                    tags = [str(t)[:30] for t in r.get("tags", [])][:8] + [t for t in tags if "visage" in t]
                    interest = float(r.get("interet", 5))
                    source = "ia"
                except llm.LLMError:
                    pass
            score = highlight_score(metrics, flags, faces, has_speech, interest, lvl)
            project.db.execute(
                "UPDATE shots SET faces_json=?, description=?, tags_json=?, category=?, category_source=?, score=?"
                " WHERE id=?",
                (json.dumps(faces), desc, json.dumps(tags, ensure_ascii=False), cat, source, score, sh["id"]))
    except Exception as exc:
        state = "pending" if ctx.interrupted else (
            "cancelled" if isinstance(exc, JobCancelled) or ctx._cancel.is_set() else "error")
        project.db.execute("UPDATE media SET vision_state=? WHERE id=?", (state, mid))
        ctx.runner.bus.publish("media", project_id=project.id, media_id=mid)
        raise
    project.db.execute("UPDATE media SET vision_state='done' WHERE id=?", (mid,))
    ctx.runner.bus.publish("media", project_id=project.id, media_id=mid)


# ------------------------------------------------------------- recherche
SYNONYMS = {
    "foule": ["foule", "groupe", "public", "applaudissements"],
    "groupe": ["groupe", "foule", "amis"],
    "discours": ["discours", "parole", "interview", "micro"],
    "portrait": ["portrait", "selfie", "visage"],
    "selfie": ["selfie", "portrait"],
    "diplome": ["diplome", "toge", "remise", "ceremonie"],
    "ceremonie": ["ceremonie", "remise", "diplome", "scene"],
    "rire": ["rire", "sourire", "joie"],
    "paysage": ["decor", "paysage", "ambiance"],
    "decor": ["decor", "paysage", "ambiance"],
}
STOP = {"de", "des", "du", "la", "le", "les", "un", "une", "plan", "plans", "avec", "et", "en", "sur", "ou", "a"}


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def search_shots(project, query: str, limit: int = 60) -> list[dict]:
    """Recherche en langage naturel simple : mots-clés + synonymes dans catégories, tags, descriptions."""
    words = [w for w in re.findall(r"\w+", norm(query)) if w not in STOP and len(w) > 1]
    if not words:
        return []
    groups = [SYNONYMS.get(w.rstrip("s"), SYNONYMS.get(w, [w.rstrip("s")])) for w in words]
    rows = project.db.query(
        "SELECT s.*, m.filename FROM shots s JOIN media m ON m.id=s.media_id WHERE s.category IS NOT NULL")
    hits = []
    for r in rows:
        hay = norm(" ".join([r["category"] or "", r["description"] or "", " ".join(json.loads(r["tags_json"]))]))
        matched = sum(any(v in hay for v in g) for g in groups)
        if matched == len(groups):
            hits.append({"media_id": r["media_id"], "filename": r["filename"], "shot_id": r["id"], "idx": r["idx"],
                         "start": r["start"], "end": r["end"], "category": r["category"],
                         "description": r["description"], "score": r["score"] or 0,
                         "keyframe": (json.loads(r["keyframes_json"]) or [{}])[min(1, len(json.loads(r["keyframes_json"])) - 1)].get("file")})
    hits.sort(key=lambda h: -h["score"])
    return hits[:limit]


def register(runner: JobRunner) -> None:
    runner.register("describe", describe_job)
