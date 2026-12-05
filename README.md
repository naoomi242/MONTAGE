# MY AI VIDEO STUDIO

Logiciel de montage vidéo assisté par IA, **local** (macOS), **gratuit** et **non destructif** : tes rushs restent sur ton Mac et ne sont jamais modifiés.

| Phase | Contenu | État |
|---|---|---|
| 0 | Analyse et architecture ([`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)) | ✅ validée |
| 1 | Base : projets, import, bibliothèque, proxies, lecteur | ✅ livrée, fonctionne sur ton Mac |
| 2a | Analyse : plans, qualité, doublons, silences, transcription mot à mot | ✅ livrée, testée sur rushs synthétiques ; **transcription réelle à vérifier sur ton Mac** |
| 2b | Analyse par l'image : visages, catégories, descriptions (IA locale), recherche de plans | ✅ livrée ; **descriptions par IA à vérifier sur ton Mac** (Ollama) |
| 3 | Montage automatique (récit, sélection, rythme, textes) | ✅ livrée, testée sur rushs synthétiques |
| 4 | Effets, transitions, zooms, couleurs, 3 intensités, styles (DA) qui apprennent | ✅ livrée |
| 5 | Musique (bibliothèque, tempo, coupes sur le temps, ducking) et tendances sourcées | ✅ livrée |
| 6 | Éditeur : timeline multipiste, inspecteur, chat, versions, annuler/rétablir, verrous | ✅ livrée |
| 7 | Export multi-formats et multi-plateformes, recadrage, variantes, contrôle qualité | ✅ livrée |
| 8 | Tests et optimisation sur tes vrais rushs | à faire avec toi |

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

## Ajouté en Phases 2b à 7 : le montage

Onglets en haut du projet : **Rushs · Montage · Musique · Tendances · Réglages IA**.

- **Analyse par l'image** : détection des visages (YuNet, sur le Mac), catégorie de chaque plan (portrait, groupe, foule, paysage, détail…), description en français par un modèle de vision local (Qwen2.5-VL via Ollama) s'il est installé ; sinon la catégorie est *estimée* et marquée comme telle. Score « moment fort » par plan.
- **Montage automatique** (onglet Montage → Nouveau montage) : durée, format (16:9, 9:16, 1:1, 4:5), style, intensité (Minimal / Équilibré / Créatif), musique (auto, choisie, ou aucune), titre, consignes. Le récit (intro → montée → climax → fin) est construit par l'IA locale si elle est installée, sinon par des règles. Les plans flous, sombres, tremblés et les doublons sont évités ; les phrases dites sont utilisées sans les « euh ». Chaque choix est expliqué (« Pourquoi »).
- **Rendu réel par FFmpeg** à partir des originaux : recadrage sur les visages, zooms progressifs, 8 transitions (fondu, noir, flash, zoom, filé, glissé, cercle…), couleurs (chaud, froid, cinéma, noir et blanc…), grain, vignettage, textes et sous-titres, bruitages de transition générés, musique calée sur les temps avec baisse automatique quand quelqu'un parle, volume normalisé (−14 LUFS). Les ralentis ne sont proposés que si le rush est filmé en 50/60 i/s.
- **Éditeur** : aperçu rendu (540p), timeline Vidéo / Textes / Sous-titres / Musique, glisser pour réordonner, inspecteur (durée, transition, zoom, vitesse, volume, couper, remplacer par un autre plan), Suppr, Cmd+Z / Maj+Cmd+Z, verrouillage des plans, **chat en français** (« supprime le plan 3 », « plus dynamique », « change la musique », « refais les 20 premières secondes »…), **historique des versions** (revenir, nommer), **variantes** par format modifiables à part.
- **Export** : YouTube 1080p/4K, TikTok, Reels, Shorts, carré, 4:5, HEVC, ProRes ; avec ou sans musique ; fichiers dans le dossier `exports` du projet ; contrôle qualité automatique (durée, résolution, images noires, volume) ; bouton « Afficher dans le Finder ».
- **Musique** : ta bibliothèque (fichiers référencés, jamais copiés), tempo et temps détectés sur le Mac, suggestions selon l'intensité. **Les droits sont sous ta responsabilité** : utilise des musiques libres ou sous licence et note la licence.
- **Tendances** : chaque tendance a obligatoirement un lien source. YouTube : récupération automatique des vidéos populaires via l'API officielle (gratuite, **nécessite ta propre clé**, quota 10 000 unités/jour). TikTok : pas d'API publique gratuite, donc ajout manuel des liens seulement.
- **Styles (DA)** : 3 styles de base + les tiens ; l'outil retient tes corrections (plans supprimés, durées) et en tient compte au montage suivant ; réinitialisable.

**IA locale (facultative)** : Ollama s'installe et démarre tout seul au lancement. Les modèles se téléchargent une fois depuis Réglages IA : `qwen3:8b` (≈5 Go, récit et chat libre) et `qwen2.5vl:7b` (≈6 Go, descriptions d'images). Sans eux tout fonctionne, en mode règles.

Limites honnêtes : tout a été testé ici sur des rushs synthétiques ; Whisper et Ollama réels n'ont pas pu tourner dans l'environnement de développement (simulés dans les tests) ; la qualité du récit et des descriptions est à juger sur tes vrais rushs. Pas de suivi d'objet animé, pas d'effets 3D, pas de génération d'images.

C'est un **site local** : le moteur tourne sur ton Mac et l'interface s'ouvre dans ton navigateur (Safari, Chrome…). Il n'écoute que sur `127.0.0.1` : personne d'autre, même sur ton Wi-Fi, ne peut y accéder, et rien n'est envoyé sur Internet.

## Installation sur macOS (une seule commande)

Ouvre le **Terminal** (`Cmd + Espace`, tape « Terminal », Entrée), colle cette ligne, appuie sur Entrée :

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/naoomi242/montage/claude/peaceful-pascal-ffn1iw/scripts/install-mac.sh)"
```

Elle installe tout (Homebrew si besoin, FFmpeg, Python, Node, Git, Ollama), télécharge le logiciel dans `~/montage`, crée un raccourci **MY AI VIDEO STUDIO** sur le Bureau, puis ouvre le site dans ton navigateur. Ne colle rien d'autre tant qu'elle n'est pas terminée.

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
