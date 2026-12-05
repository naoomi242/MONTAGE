# Dépendances et licences

Tout est **gratuit**. Aucune clé d'API ni abonnement requis (Phases 1 et 2a).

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
| numpy | calcul des formes d'onde, analyse d'image | BSD |
| opencv-python-headless | netteté, luminosité, mouvement, images-clés | Apache 2.0 (contient FFmpeg LGPL) |
| scenedetect (PySceneDetect) | découpage en plans | BSD-3 |
| mlx-whisper (Mac Apple Silicon uniquement) | transcription sur la puce Apple ; tire mlx, torch, numba, tiktoken, huggingface_hub, scipy | MIT (dépendances MIT/BSD/Apache) |
| faster-whisper (option `whisper-cpu`, autres machines) | transcription sur processeur | MIT |
| pytest, httpx (dev) | tests | MIT / BSD |

## Interface

| Paquet | Rôle | Licence |
|---|---|---|
| react, react-dom | interface | MIT |
| vite, @vitejs/plugin-react | construction | MIT |
| typescript | typage | Apache 2.0 |
| playwright (dev, préinstallé dans l'environnement de test) | test de bout en bout | Apache 2.0 |

## Modèles d'IA

| Modèle | Rôle | Licence | Téléchargement |
|---|---|---|---|
| Whisper large-v3-turbo (`mlx-community/whisper-large-v3-turbo`) | transcription | MIT | ≈1,6 Go, une fois, depuis Hugging Face (dans `~/.cache/huggingface`) |

Réglages possibles par variables d'environnement : `MAVS_WHISPER_MODEL` (autre modèle MLX, par ex. `mlx-community/whisper-small-mlx` plus léger), `MAVS_WHISPER_CPU_MODEL`, `MAVS_WHISPER_LANG` (défaut `fr`).

**Service externe** : Hugging Face sert uniquement au téléchargement du modèle ; s’il est injoignable au premier usage, la tâche de transcription passe en échec et se relance depuis l’onglet Tâches (bouton « Relancer ») ; le reste de l’analyse fonctionne.

## Prévu pour les phases suivantes (non installé)

Ollama (MIT), modèles Qwen (Apache 2.0), MediaPipe (Apache 2.0), librosa (ISC), DeepFilterNet (MIT/Apache), pyannote.audio (MIT, conditions Hugging Face).
