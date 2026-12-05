"""IA locale via Ollama (gratuit, open source, tourne sur le Mac).

Ollama écoute sur http://127.0.0.1:11434. Aucun texte, aucune image n'est
envoyé sur Internet : seuls les modèles sont téléchargés (une fois).

Sans Ollama, tout le logiciel fonctionne : les décisions sont prises par des
règles (montage, catégories, chat). L'interface l'indique clairement.
"""

from __future__ import annotations

import base64
import json
import os
import re
import threading
import urllib.request
from pathlib import Path
from typing import Any, Callable

OLLAMA_URL = os.environ.get("MAVS_OLLAMA_URL", "http://127.0.0.1:11434")
TEXT_MODEL = os.environ.get("MAVS_TEXT_MODEL", "qwen3:8b")
VISION_MODEL = os.environ.get("MAVS_VISION_MODEL", "qwen2.5vl:7b")
MODEL_SIZES = {TEXT_MODEL: "≈5,2 Go", VISION_MODEL: "≈6 Go"}

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # localhost : jamais de proxy
_lock = threading.Lock()  # un appel à la fois (16 Go de RAM)


class LLMError(RuntimeError):
    pass


class OllamaClient:
    def _req(self, path: str, body: dict | None = None, timeout: float = 5.0):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(OLLAMA_URL + path, data=data,
                                     headers={"Content-Type": "application/json"} if data else {})
        return _opener.open(req, timeout=timeout)

    def models(self) -> list[str] | None:
        try:
            with self._req("/api/tags", timeout=1.5) as r:
                return [m["name"] for m in json.load(r).get("models", [])]
        except Exception:
            return None

    def chat(self, model: str, messages: list[dict], schema: dict | None = None, timeout: float = 300) -> str:
        body: dict[str, Any] = {"model": model, "messages": messages, "stream": False, "think": False,
                                "keep_alive": "3m", "options": {"temperature": 0.2, "num_ctx": 8192}}
        body["format"] = schema or "json"
        try:
            with _lock, self._req("/api/chat", body, timeout=timeout) as r:
                return json.load(r)["message"]["content"]
        except Exception as exc:
            raise LLMError(f"IA locale indisponible : {exc}") from exc

    def pull(self, model: str, on_progress: Callable[[float, str], None]) -> None:
        with self._req("/api/pull", {"model": model, "stream": True}, timeout=3600) as r:
            for line in r:
                if not line.strip():
                    continue
                ev = json.loads(line)
                if "error" in ev:
                    raise LLMError(ev["error"])
                total, done = ev.get("total"), ev.get("completed")
                on_progress((done / total) if total and done else 0.0, ev.get("status", ""))


_client: Any = None


def set_client(client: Any) -> None:
    """Remplace le client (tests)."""
    global _client
    _client = client


def client() -> Any:
    global _client
    if _client is None:
        _client = OllamaClient()
    return _client


def status() -> dict:
    models = client().models()
    installed = models is not None

    def has(name: str) -> bool:
        return bool(models) and name in models
    return {
        "ollama": installed,
        "models": models or [],
        "text_model": TEXT_MODEL, "text_ready": installed and has(TEXT_MODEL),
        "vision_model": VISION_MODEL, "vision_ready": installed and has(VISION_MODEL),
        "sizes": MODEL_SIZES,
        "pulls": dict(_pulls),
    }


def text_ready() -> bool:
    return status()["text_ready"]


def vision_ready() -> bool:
    return status()["vision_ready"]


def _parse_json(text: str) -> dict:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        raise LLMError("Réponse de l'IA illisible")
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError as exc:
        raise LLMError(f"Réponse de l'IA illisible : {exc}") from exc


def ask_json(system: str, user: str, schema: dict | None = None, model: str | None = None) -> dict:
    content = client().chat(model or TEXT_MODEL, [{"role": "system", "content": system},
                                                  {"role": "user", "content": user}], schema=schema)
    return _parse_json(content)


def describe_image(path: Path, prompt: str, schema: dict | None = None) -> dict:
    img = base64.b64encode(Path(path).read_bytes()).decode()
    content = client().chat(VISION_MODEL, [{"role": "user", "content": prompt, "images": [img]}], schema=schema,
                            timeout=180)
    return _parse_json(content)


# ------------------------------------------------ téléchargement des modèles
_pulls: dict[str, dict] = {}


def start_pull(model: str, publish: Callable[..., None]) -> bool:
    if model not in (TEXT_MODEL, VISION_MODEL):
        raise ValueError("Modèle inconnu")
    if _pulls.get(model, {}).get("state") == "running":
        return False
    _pulls[model] = {"state": "running", "progress": 0.0, "message": "Démarrage…"}

    def run() -> None:
        last = [0.0]

        def prog(p: float, msg: str) -> None:
            _pulls[model].update(progress=p, message=msg)
            if abs(p - last[0]) > 0.01 or p == 0:
                last[0] = p
                publish("model", model=model, **_pulls[model])
        try:
            client().pull(model, prog)
            _pulls[model] = {"state": "done", "progress": 1.0, "message": "Installé"}
        except Exception as exc:  # noqa: BLE001
            _pulls[model] = {"state": "error", "progress": 0.0, "message": str(exc)}
        publish("model", model=model, **_pulls[model])

    threading.Thread(target=run, daemon=True, name=f"pull-{model}").start()
    return True
