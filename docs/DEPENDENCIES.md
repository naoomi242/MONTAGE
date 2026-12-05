# Dépendances et licences

Tout est **gratuit**. Aucune clé d'API ni abonnement requis pour la Phase 1.

## Outils système

| Outil | Rôle | Licence | Installation macOS |
|---|---|---|---|
| FFmpeg 6+ | lecture des métadonnées, proxies, vignettes, formes d'onde | LGPL/GPL | `brew install ffmpeg` |
| Python 3.11+ | moteur | PSF | `brew install python@3.12` |
| Node.js 20+ | construction de l'interface | MIT | `brew install node` |

## Moteur (Python)

| Paquet | Rôle | Licence |
|---|---|---|
| fastapi, starlette | API locale | MIT / BSD |
| uvicorn | serveur HTTP local | BSD |
| pydantic | contrats de données | MIT |
| numpy | calcul des formes d'onde | BSD |
| pytest, httpx (dev) | tests | MIT / BSD |

## Interface

| Paquet | Rôle | Licence |
|---|---|---|
| react, react-dom | interface | MIT |
| vite, @vitejs/plugin-react | construction | MIT |
| typescript | typage | Apache 2.0 |
| playwright (dev, préinstallé dans l'environnement de test) | test de bout en bout | Apache 2.0 |

## Prévu pour les phases suivantes (non installé)

Ollama (MIT), modèles Qwen (Apache 2.0), mlx-whisper / faster-whisper (MIT), PySceneDetect (BSD), OpenCV (Apache 2.0), MediaPipe (Apache 2.0), librosa (ISC), DeepFilterNet (MIT/Apache), pyannote.audio (MIT, conditions Hugging Face), Tauri (MIT/Apache).
