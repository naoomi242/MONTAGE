"""Lancement : python -m studio_core"""

import logging
import os

import uvicorn

from .config import get_settings


def main() -> None:
    s = get_settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(s.data_dir / "engine.log", encoding="utf-8")],
    )
    if s.host not in ("127.0.0.1", "localhost") and not os.environ.get("MAVS_ALLOW_REMOTE"):
        raise SystemExit("Par sécurité, le moteur n'écoute que sur 127.0.0.1.")
    print(f"MY AI VIDEO STUDIO → http://{s.host}:{s.port}")
    uvicorn.run("studio_core.app:create_app", factory=True, host=s.host, port=s.port, log_level="warning")


if __name__ == "__main__":
    main()
