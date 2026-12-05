# Dépendances et licences

Tout est **gratuit**. Aucun abonnement. Seule clé facultative : l'API YouTube Data v3 (gratuite, la tienne) pour récupérer les tendances YouTube.

## Outils système

| Outil | Rôle | Licence | Installation macOS |
|---|---|---|---|
| FFmpeg 6+ | lecture des métadonnées, proxies, vignettes, formes d'onde | LGPL/GPL | `brew install ffmpeg` |
| Python 3.11+ | moteur | PSF | `brew install python@3.12` |
| Node.js 20+ | construction de l'interface | MIT | `brew install node` |
| Ollama (facultatif) | IA locale : récit, chat libre, descriptions d'images | MIT | `brew install ollama` (fait automatiquement) |

## Moteur (Python)

| Paquet | Rôle | Licence |
|---|---|---|
| fastapi, starlette | API locale | MIT / BSD |
| uvicorn | serveur HTTP local | BSD |
| pydantic | contrats de données | MIT |
| numpy | calcul des formes d'onde, analyse d'image | BSD |
| opencv-python-headless | netteté, luminosité, mouvement, images-clés | Apache 2.0 (contient FFmpeg LGPL) |
| scenedetect (PySceneDetect) | découpage en plans | BSD-3 |
| pillow | dessin des textes et sous-titres (le FFmpeg de Homebrew n'inclut plus libass, donc pas de filtre « subtitles » ni « drawtext ») | MIT-CMU (HPND) |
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
| YuNet (`face_detection_yunet_2023mar.onnx`, OpenCV Zoo) | détection des visages | MIT | inclus (232 Ko) |
| Qwen3 8B (`qwen3:8b`, Ollama) | récit du montage, chat en langage libre | Apache 2.0 | ≈5 Go, facultatif, depuis Réglages IA |
| Qwen2.5-VL 7B (`qwen2.5vl:7b`, Ollama) | description des plans | Apache 2.0 | ≈6 Go, facultatif, depuis Réglages IA |

Détection du tempo et des temps de la musique : code maison (flux spectral + programmation dynamique, numpy), pas de dépendance.

Réglages possibles par variables d'environnement : `MAVS_WHISPER_MODEL` (autre modèle MLX, par ex. `mlx-community/whisper-small-mlx` plus léger), `MAVS_WHISPER_CPU_MODEL`, `MAVS_WHISPER_LANG` (défaut `fr`).

**Service externe** : Hugging Face sert uniquement au téléchargement du modèle ; s’il est injoignable au premier usage, la tâche de transcription passe en échec et se relance depuis l’onglet Tâches (bouton « Relancer ») ; le reste de l’analyse fonctionne.

## Services externes (facultatifs) et leurs limites

| Service | Quand | Ce qui est envoyé | Limites |
|---|---|---|---|
| Hugging Face | 1er usage de la transcription | rien de tes rushs | si injoignable, la tâche échoue et se relance |
| registry.ollama.ai | téléchargement des modèles, à ta demande | rien de tes rushs | ≈11 Go au total ; 16 Go de RAM : un modèle chargé à la fois |
| API YouTube Data v3 | bouton « Récupérer les vidéos populaires » | ta clé, le pays (FR) | clé Google gratuite requise ; 10 000 unités/jour ; uniquement les vidéos populaires, pas les sons |
| TikTok | — | — | pas d'API publique gratuite : tendances ajoutées à la main avec leur lien |

Musiques : aucune source n'est fournie ; les droits des morceaux ajoutés sont de ta responsabilité.

## Non retenu pour l'instant

MediaPipe, librosa (remplacé par du code maison), DeepFilterNet (débruitage), pyannote.audio (qui parle) : à envisager en Phase 8 selon tes rushs.
