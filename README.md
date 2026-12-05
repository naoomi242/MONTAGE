# MY AI VIDEO STUDIO

Logiciel de montage vidéo assisté par IA, **local** (macOS), **gratuit** et **non destructif** : tes rushs restent sur ton Mac et ne sont jamais modifiés.

| Phase | Contenu | État |
|---|---|---|
| 0 | Analyse et architecture ([`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)) | ✅ validée |
| 1 | Base : projets, import, bibliothèque, proxies, lecteur | ✅ livrée (site local), testée sous Linux ; **reste à tester sur ton Mac** |
| 2 | Analyse intelligente (plans, transcription, catégories…) | à venir |
| 3+ | Montage automatique, effets, musique, éditeur, export… | à venir |

## Ce qui fonctionne aujourd'hui (Phase 1)

- Créer, ouvrir, renommer des projets (`<nom>.mavs` dans `~/Movies/MyAIVideoStudio`), liste des projets récents.
- Importer des fichiers ou des dossiers entiers (sous-dossiers inclus) **par référence** : rien n'est copié ni modifié. Doublons détectés, fichiers illisibles signalés.
- Lecture des métadonnées : durée, résolution, rotation (vidéos iPhone verticales), cadence, codec, HDR, audio, appareil, date de tournage.
- Génération en tâche de fond de **proxies H.264 720p** (encodeur matériel VideoToolbox sur Mac), vignettes, planches de survol, formes d'onde. Les vidéos HDR (HLG / Dolby Vision) sont converties en SDR pour l'aperçu.
- File de tâches **persistante** : progression en direct, annulation, relance ; si l'app est fermée ou plante, les tâches reprennent à la réouverture.
- Originaux déplacés ou disque débranché : détectés à l'ouverture, **reliaison** automatique en cherchant dans un dossier (vérification par empreinte).
- Bibliothèque : filtres, recherche, tri, aperçu au survol.
- Lecteur : lecture, image par image (←/→, Maj pour ±1 s), timecode, vitesse, forme d'onde cliquable, points d'entrée/sortie (I/O) enregistrés, lecture en boucle de la sélection.
- Journal des opérations.

C'est un **site local** : le moteur tourne sur ton Mac et l'interface s'ouvre dans ton navigateur (Safari, Chrome…). Il n'écoute que sur `127.0.0.1` : personne d'autre, même sur ton Wi-Fi, ne peut y accéder, et rien n'est envoyé sur Internet.

## Installation sur macOS

Il faut une seule fois [Homebrew](https://brew.sh), puis :

```bash
brew install ffmpeg python@3.12 node
```

```bash
git clone https://github.com/naoomi242/montage.git && cd MONTAGE
```

Ensuite, pour lancer le site : **double-clique sur `Lancer MY AI VIDEO STUDIO.command`** dans le Finder (ou tape `./scripts/start.sh` dans le Terminal).

Le premier lancement installe les dépendances (quelques minutes), puis ouvre `http://127.0.0.1:8765` dans ton navigateur. Pour arrêter : ferme la fenêtre du Terminal (ou `Ctrl+C`). Tant que le Terminal est ouvert, tu peux rouvrir le site à l'adresse `http://127.0.0.1:8765`.

## Tests

```bash
cd engine && .venv/bin/python -m pytest -q
```

```bash
cd apps/desktop && npm run build && npm run e2e
```

Les tests génèrent leurs propres rushs synthétiques (FFmpeg) : paysage 1080p30, portrait pivoté, HEVC 10 bits HLG, 25 i/s, audio WAV, fichier corrompu, doublon.

## Structure

```
engine/          moteur Python (FastAPI) : projets, import, tâches, FFmpeg
apps/desktop/    interface React + TypeScript (Vite)
scripts/         lancement
docs/            architecture, dépendances
```
