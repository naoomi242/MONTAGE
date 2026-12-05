# MY AI VIDEO STUDIO

Logiciel de montage vidéo assisté par IA, **local** (macOS), **gratuit** et **non destructif** : tes rushs restent sur ton Mac et ne sont jamais modifiés.

| Phase | Contenu | État |
|---|---|---|
| 0 | Analyse et architecture ([`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)) | ✅ validée |
| 1 | Base : projets, import, bibliothèque, proxies, lecteur | ✅ livrée, fonctionne sur ton Mac |
| 2a | Analyse : plans, qualité, doublons, silences, transcription mot à mot | ✅ livrée, testée sur rushs synthétiques ; **transcription réelle à vérifier sur ton Mac** |
| 2b | Analyse par l'image (descriptions, catégories, recherche en langage naturel, visages) | à venir |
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

## Ajouté en Phase 2a : l'analyse des rushs

Tout est calculé **sur ton Mac** ; rien n'est envoyé sur Internet. Lancée automatiquement après l'import (bouton **Analyser le projet** pour les rushs déjà importés).

- **Découpage en plans** (PySceneDetect) avec 3 images-clés par plan ; repères des plans sur la barre de lecture.
- **Qualité de chaque plan** : flou, sombre, surexposé, tremblé, mouvement de caméra, plan fixe, très court. Ce sont des repérages indicatifs : rien n'est supprimé.
- **Doublons** : plans visuellement identiques, y compris entre deux fichiers différents.
- **Silences** dans le son.
- **Transcription en français, mot à mot** (Whisper large-v3-turbo via mlx-whisper, sur la puce Apple). Clic sur un mot → la vidéo s'y place. Hésitations (« euh », « ben »…), répétitions et pauses surlignées, jamais coupées automatiquement. Les phrases fantômes typiques de Whisper (« Sous-titrage… ») sont écartées.
- **Recherche dans ce qui est dit** depuis la barre de recherche de la bibliothèque (sans tenir compte des accents ni des majuscules).

**Premier usage de la transcription** : le modèle Whisper (≈1,6 Go) est téléchargé une seule fois depuis Hugging Face. C'est le seul échange réseau : le son de tes rushs ne quitte jamais ton Mac. Ensuite tout fonctionne hors ligne. Sur un MacBook Air M5 16 Go, compter environ 1 à 3 minutes de calcul pour 10 minutes de parole (estimation, à confirmer sur tes rushs). Les transcriptions passent une par une pour ne pas saturer la mémoire.

Limites connues : les seuils de qualité sont réglés sur des rushs de test et seront affinés sur tes vrais rushs ; la transcription n'a pas pu être testée avec le vrai modèle dans l'environnement de développement (téléchargement bloqué), elle l'est avec une transcription simulée.

C'est un **site local** : le moteur tourne sur ton Mac et l'interface s'ouvre dans ton navigateur (Safari, Chrome…). Il n'écoute que sur `127.0.0.1` : personne d'autre, même sur ton Wi-Fi, ne peut y accéder, et rien n'est envoyé sur Internet.

## Installation sur macOS (une seule commande)

Ouvre le **Terminal** (`Cmd + Espace`, tape « Terminal », Entrée), colle cette ligne, appuie sur Entrée :

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/naoomi242/montage/claude/peaceful-pascal-ffn1iw/scripts/install-mac.sh)"
```

Elle installe tout (Homebrew si besoin, FFmpeg, Python, Node, Git), télécharge le logiciel dans `~/montage`, crée un raccourci **MY AI VIDEO STUDIO** sur le Bureau, puis ouvre le site dans ton navigateur. Ne colle rien d'autre tant qu'elle n'est pas terminée.

Ensuite : **double-clic sur le raccourci du Bureau**. Pour arrêter : ferme la fenêtre du Terminal. Le logiciel **se met à jour tout seul** à chaque lancement (s'il y a Internet).

## Tests

```bash
cd engine && .venv/bin/python -m pytest -q
```

```bash
cd apps/desktop && npm run build && npm run e2e
```

Les tests génèrent leurs propres rushs synthétiques (FFmpeg) : paysage 1080p30, portrait pivoté, HEVC 10 bits HLG, 25 i/s, audio WAV, fichier corrompu, doublon, et un rush de 6 plans (net, flou, sombre, tremblé, panoramique, plan répété) avec un silence. Whisper y est remplacé par une transcription fixe.

## Structure

```
engine/          moteur Python (FastAPI) : projets, import, tâches, FFmpeg
apps/desktop/    interface React + TypeScript (Vite)
scripts/         lancement
docs/            architecture, dépendances
```
