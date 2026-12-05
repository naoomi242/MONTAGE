# MY AI VIDEO STUDIO — Phase 0 : analyse et architecture

> Statut : **proposition à valider**. Aucune ligne de code applicatif n'a encore été écrite.
> Date : 5 décembre 2026.

---

## 1. Analyse du projet

### 1.1 Ce qu'on construit vraiment

Le cahier des charges décrit trois produits imbriqués :

1. **Un moteur de montage non destructif** (timeline multipiste, rendu réel par FFmpeg). Sans lui, rien d'autre n'a de valeur.
2. **Un pipeline d'analyse** qui transforme des heures de rushs en *données* : plans, transcription mot à mot, qualité, catégories, personnes, moments forts.
3. **Une couche de décision IA** (storytelling, sélection, chat) qui *lit ces données* et *écrit des modifications de timeline*. Elle ne touche jamais aux pixels.

Le principe d'architecture qui en découle :

> **Le modèle de langage décide, les moteurs spécialisés exécutent.**
> L'IA produit des opérations structurées sur un fichier de timeline (JSON). Le rendu est fait par FFmpeg à partir de ce fichier. Donc tout montage proposé par l'IA est reproductible, modifiable à la main et exportable.

### 1.2 Contraintes structurantes

| Contrainte | Conséquence |
|---|---|
| Fichiers lourds (4K, H.265, dizaines de Go) | Application **desktop locale**, proxies 720p, traitement par lots, jamais d'upload des vidéos complètes. |
| Vie privée (vidéos personnelles) | Analyse lourde **en local**. Vers le cloud ne partent que du texte (transcriptions, descriptions) et, si tu l'autorises, des **images-clés basse résolution**. Chaque envoi est visible et désactivable. |
| Originaux intouchables | Les rushs sont **référencés**, jamais modifiés. Tous les dérivés (proxies, analyses, rendus) vont dans le dossier du projet. Contrôle par empreinte (taille + hash partiel). |
| Qualité « type CapCut » | Les effets sont un **catalogue extensible** (plugins). On commence par ce que FFmpeg sait faire nativement, puis on ajoute un moteur GPU de shaders. |
| Tendances TikTok/YouTube | Accès aux données **très limité** (voir §5). Pas de tendance sans source vérifiable. |
| Musique | Les sons protégés (catalogue TikTok, musique commerciale) ne peuvent pas être téléchargés. D'où l'export « sans musique » pour TikTok. |

### 1.3 Ce qui est difficile (et honnêtement incertain)

- **La qualité narrative du montage automatique.** C'est le cœur et le point le plus risqué. Il faut itérer sur de vrais rushs (le Graduation Recap) avant de juger.
- **La prévisualisation fidèle en temps réel** des effets complexes dans une interface web : on aura un aperçu rapide (proxies + effets simples) et un « rendu d'aperçu » exact en arrière-plan, comme Premiere/Resolve.
- **La reconnaissance de personnes** : faisable localement par regroupement de visages (tu nommes les groupes), pas d'identification automatique « magique ».
- **La veille de tendances automatisée** : limitée par les plateformes. Elle sera semi-automatique.

---

## 2. Architecture technique recommandée

### 2.1 Vue d'ensemble

```
┌──────────────────────────────────────────────────────────────────────┐
│  APPLICATION DESKTOP (Tauri 2)                                        │
│  ┌────────────────────────────────────────────────────────────────┐  │
│  │ UI React + TypeScript                                          │  │
│  │ Projets · Bibliothèque · AI Editor · Timeline · Aperçu · Chat  │  │
│  └───────────────▲───────────────────────────────┬────────────────┘  │
│                  │ HTTP + WebSocket (localhost, jeton de session)    │
│  ┌───────────────┴───────────────────────────────▼────────────────┐  │
│  │ MOTEUR « studio-core » (Python, processus sidecar)             │  │
│  │                                                                │  │
│  │  API (FastAPI) ── File de tâches persistante (SQLite)          │  │
│  │        │                                                       │  │
│  │  Orchestrateur ──► Agents :                                    │  │
│  │   analyse vidéo · audio · sélection · storytelling · montage   │  │
│  │   effets · musique · tendances · export · contrôle qualité     │  │
│  │        │                                                       │  │
│  │  Modèle de projet commun : Timeline JSON + base SQLite         │  │
│  │        │                                                       │  │
│  │  Moteurs spécialisés : FFmpeg · faster-whisper · PySceneDetect │  │
│  │  OpenCV · SigLIP/CLIP · détecteur visages · librosa · shaders  │  │
│  └────────────────────────────────────────────────────────────────┘  │
└──────────────────────────────────────────────────────────────────────┘
          │ uniquement texte / images-clés réduites, sur consentement
          ▼
   API Claude (storytelling, chat, description de plans)
   YouTube Data API (tendances) · bibliothèques musicales sous licence
```

### 2.2 Le format de projet commun (pièce maîtresse)

Chaque projet est un dossier autonome :

```
MonProjet.mavs/
  project.json            # métadonnées, profil, paramètres
  project.db              # SQLite : médias, plans, transcriptions, tags, embeddings, journal
  media/                  # RÉFÉRENCES vers les originaux (chemin + empreinte), option « copier dans le projet »
  cache/proxies/          # proxies H.264 720p (régénérables)
  cache/thumbs/, cache/waveforms/, cache/keyframes/
  timelines/
    main/                 # séquence principale
      head.json           # version courante
      ops.log.jsonl       # journal d'opérations (annuler/rétablir, historique)
      snapshots/          # versions nommées (« v1 IA », « après mes retouches »…)
    variant-tiktok/       # variantes indépendantes (multi-format)
  exports/                # fichiers rendus + rapport de contrôle qualité
  logs/
```

**Timeline JSON** (inspiré d'OpenTimelineIO, standard ouvert de l'Academy Software Foundation) :

```jsonc
{
  "schema": "mavs.timeline/1",
  "canvas": { "width": 1920, "height": 1080, "fps": 30, "ratio": "16:9" },
  "tracks": [
    { "id": "V1", "kind": "video", "items": [
      { "id": "c_01", "media": "m_014", "src_in": 12.40, "src_out": 15.10,
        "at": 0.0, "speed": 1.0,
        "reframe": { "mode": "auto", "keyframes": [] },
        "effects": [ { "type": "zoom_in", "intensity": 0.4, "params": {} } ],
        "locked": false, "origin": { "by": "ai", "reason": "arrivée — sourire face caméra" } }
    ]},
    { "id": "A1", "kind": "audio", "role": "dialogue", "items": [] },
    { "id": "M1", "kind": "audio", "role": "music", "items": [] },
    { "id": "T1", "kind": "text", "items": [] },
    { "id": "S1", "kind": "subtitles", "items": [] }
  ],
  "transitions": [ { "between": ["c_01", "c_02"], "type": "flash", "duration": 0.2 } ],
  "markers": [ { "at": 0.0, "label": "Intro" } ]
}
```

- **Toute** modification (IA, chat ou manuelle) est une *opération* (`insert`, `trim`, `move`, `split`, `delete`, `set_effect`, `replace_music`…) appliquée à `head.json` et ajoutée à `ops.log.jsonl`. Annuler/rétablir, historique, comparaison avant/après et verrouillage de séquences en découlent directement.
- La musique est sur sa propre piste, avec les cuts éventuellement « ancrés » sur des beats : **remplacer la musique** recalcule seulement ces ancrages, sans refaire le montage.
- Export **OTIO** possible plus tard, pour finir un montage dans DaVinci Resolve ou Premiere.

### 2.3 Rendu

- **Compilateur Timeline → FFmpeg** : le rendu se fait **par segments** (chaque plan avec ses effets → fichier intermédiaire sans perte ou presque, puis assemblage + transitions + audio mixé). Avantages : mémoire maîtrisée, reprise après interruption segment par segment, cache (un segment non modifié n'est pas re-rendu).
- Le rendu final relit **les originaux** (pas les proxies) → qualité préservée.
- **Plan B évalué en Phase 3** : le framework MLT (moteur de Shotcut/Kdenlive), si les keyframes complexes rendent le compilateur FFmpeg trop lourd. L'interface `Renderer` est abstraite pour pouvoir changer de moteur sans toucher aux agents.

### 2.4 Aperçu

- Lecture dans l'interface via `<video>` sur les **proxies H.264** (lisibles partout, y compris dans la WebView de Tauri). Les originaux HEVC/ProRes ne sont jamais lus directement par l'interface.
- Effets simples (texte, zoom, fondus) simulés en direct par canvas/WebGL.
- **Rendu d'aperçu exact** en arrière-plan (basse résolution) pour les passages à effets lourds — indicateur « rendu à jour / à recalculer » sur la timeline.

---

## 3. Technologies proposées et pourquoi

| Domaine | Choix | Pourquoi | Alternatives écartées |
|---|---|---|---|
| Coque desktop | **Tauri 2** (Rust) | Léger (~10 Mo vs ~150 Mo Electron), accès fichiers natif, gère un processus « sidecar » Python, multiplateforme. | Electron (plus lourd, mais WebView plus homogène : repli possible). |
| Interface | **React + TypeScript + Vite**, état **Zustand**, composants maison pour la timeline (canvas) | Écosystème riche, timeline performante en canvas plutôt qu'en DOM. | Svelte (moins de bibliothèques vidéo). |
| Moteur | **Python 3.12+**, **FastAPI**, **Pydantic** | Tout l'écosystème IA/vidéo est en Python ; Pydantic = contrats de données stricts entre agents. | Node (pas d'écosystème ML). |
| Traitement vidéo/audio | **FFmpeg 6+** (CLI piloté) + **ffprobe** | Référence absolue ; vérifié dans l'environnement : `libx264`, `libx265`, `prores_ks`, `xfade`, `zoompan`, `lut3d`, `loudnorm`, `silencedetect`, `scdet`, `blurdetect`, `arnndn`, `ass`. | MoviePy : pratique mais lent et gourmand en mémoire sur de gros fichiers ; inutile si on compile vers FFmpeg. |
| Détection de plans | **PySceneDetect** | Mature, détecteurs adaptatifs. | `scdet` FFmpeg en complément. |
| Qualité d'image | **OpenCV** (netteté par variance du laplacien, exposition, stabilité) | Rapide, local, déterministe. | — |
| Doublons | **Hash perceptuel** (imagehash) + similarité d'embeddings | Robuste aux recadrages légers. | — |
| Compréhension visuelle | **SigLIP/CLIP local** (embeddings → catégories, recherche « plans de paysage ») + **description de plans par modèle de vision** (Claude sur images-clés réduites, **ou** modèle local type Qwen-VL/Florence-2 en mode confidentialité) | Les embeddings locaux couvrent 80 % du tri sans rien envoyer ; le modèle de vision apporte la compréhension fine des actions/émotions. | — |
| Visages / personnes | **Détection MediaPipe** (Apache 2.0) + embeddings de visage + regroupement ; tu nommes les groupes | Local, licences compatibles. | InsightFace : modèles sous licence non commerciale ; YOLO Ultralytics : AGPL. À éviter. |
| Transcription | **faster-whisper** (Whisper large-v3 / turbo, CTranslate2) avec horodatage mot à mot | Excellent en français, local, gratuit. | API Whisper cloud (envoi de l'audio : non par défaut). |
| Locuteurs | **pyannote.audio** (optionnel) | Meilleure diarisation open source. Nécessite d'accepter les conditions sur Hugging Face (jeton gratuit). | — |
| Analyse audio | **librosa** (tempo, beats, énergie), FFmpeg `silencedetect`, `loudnorm` (EBU R128) | Local, fiable. | madmom (non maintenu). |
| Amélioration voix | FFmpeg `afftdn`/`arnndn`, puis **DeepFilterNet** (licence MIT/Apache) | Débruitage de qualité, local. | — |
| Recadrage intelligent | Détection visages/personnes + saillance → trajectoire de recadrage lissée | Indispensable pour 16:9 → 9:16. | — |
| Effets GPU (Phase 4+) | **Shaders GLSL** exécutés par **moderngl** au rendu, **les mêmes shaders** en WebGL dans l'aperçu ; transitions issues de **gl-transitions** (licence MIT) | Un seul code d'effet pour l'aperçu et le rendu. | — |
| Textes / sous-titres | **ASS/libass** (FFmpeg) pour sous-titres et titres animés simples ; rendu de calques texte avancés par Skia/Pillow ensuite | Natif FFmpeg, polices personnalisées. | — |
| Base de données | **SQLite** par projet (+ **sqlite-vec** pour la recherche par similarité) ; SQLite global pour profils et bibliothèque de tendances | Zéro serveur, fichier unique, sauvegarde facile. | PostgreSQL (inutile en local). |
| File de tâches | File persistante maison sur SQLite (asyncio + pool de processus) | Reprise après crash, progression temps réel par WebSocket. | Celery/Redis (trop lourd pour du desktop). |
| LLM | **API Claude** — `claude-opus-5-5` par défaut (storytelling, chat éditeur) ; modèle plus économique (`claude-haiku-5-5`) envisageable pour décrire des centaines d'images-clés, **à ta décision** | Sorties structurées (JSON validé par schéma), outils, vision. | LLM local via Ollama en mode « 100 % hors ligne » (qualité narrative inférieure). |
| Tests | **pytest** (moteur), **Vitest** + **Playwright** (interface), rushs de test générés par FFmpeg + vrais rushs | — | — |

---

## 4. Les agents et leurs responsabilités

« Agent » = module autonome avec des **entrées/sorties typées** (Pydantic). La plupart sont **déterministes** ; seuls certains appellent un LLM. Ils communiquent uniquement via la base du projet et la Timeline JSON — jamais en se passant du texte libre.

| # | Agent | Entrées | Sorties | Moteurs | LLM ? |
|---|---|---|---|---|---|
| 1 | **Analyse vidéo** | média | plans (début/fin), netteté, exposition, mouvement caméra, doublons, images-clés, embeddings, visages, catégories, description | FFmpeg, PySceneDetect, OpenCV, SigLIP, MediaPipe | Vision (optionnel) pour la description |
| 2 | **Compréhension audio** | média | transcription mot à mot, locuteurs, silences, hésitations (« euh », répétitions), niveau sonore, énergie | faster-whisper, pyannote, librosa, FFmpeg | Non (le jugement « utile/inutile » revient au 4) |
| 3 | **Sélection des rushs** | analyses + brief | liste de *moments candidats* notés (intérêt, qualité, émotion, rôle narratif) | règles + scores | Oui (classement contextuel) |
| 4 | **Storytelling** | moments candidats + type de vidéo + profil + durée cible | *plan de montage* : actes, ordre, durées, rôle de chaque moment, coupes de dialogue en préservant le sens | — | **Oui (cœur)** |
| 5 | **Montage** | plan de montage | Timeline JSON (points de coupe précis alignés sur les mots/silences/beats, J-cut/L-cut, B-roll sur la voix) | algorithmes déterministes | Non |
| 6 | **Effets visuels** | timeline + profil DA + intensité (Minimal/Balanced/Creative) | effets, transitions, textes, sous-titres, étalonnage (LUT) ajoutés en opérations | catalogue d'effets | Oui pour le choix contextuel, sous contraintes du catalogue |
| 7 | **Musical** | timeline + ambiance | propositions de musiques (sources licites), tempo/beats, ancrages des cuts, mixage (ducking sous les voix) | librosa, FFmpeg | Oui (brief musical) |
| 8 | **Tendances** | catégories suivies + références fournies | fiches de tendances **avec source, date et preuve** | YouTube Data API, liens fournis | Oui (analyse), jamais d'invention |
| 9 | **Export** | timeline + profil plateforme | fichier rendu, variantes multi-format | compilateur FFmpeg | Non |
| 10 | **Contrôle qualité** | export | rapport : durée, résolution, fps, codec, synchro A/V, pics audio, loudness (−14 LUFS réseaux), images noires/figées, sujets coupés au recadrage | ffprobe, FFmpeg (`ebur128`, `blackdetect`, `freezedetect`) | Non |

**Chat Editor** : ce n'est pas un 11ᵉ moteur mais une interface vers les agents 4–7. Ton message (« raccourcis l'intro ») + l'état de la timeline (résumé) → le LLM répond par une liste d'**opérations** validées contre le schéma, appliquées seulement sur la portion visée, en respectant les séquences verrouillées. Tu vois le diff avant d'accepter.

**Apprentissage de tes préférences** : chaque correction manuelle d'un choix IA est enregistrée (« l'IA avait mis un glitch, tu l'as remplacé par un fondu »). Ces corrections sont résumées en règles lisibles dans ton profil (« évite le glitch en Vlog »), **visibles, modifiables et réinitialisables**. Pas d'entraînement opaque de modèle.

---

## 5. API et services externes

| Service | Usage | Obligatoire ? | Coût / licence | Limitations |
|---|---|---|---|---|
| **API Claude (Anthropic)** | storytelling, chat, sélection, description de plans | Recommandé (sinon mode local dégradé) | Payant à l'usage (tarifs ci-dessous). Compte Console Anthropic + clé API. | Aucun envoi de vidéo : texte et images réduites seulement. |
| **YouTube Data API v3** | recherche de vidéos par catégorie, statistiques, métadonnées | Pour la veille (Phase 5) | Gratuit, quota par défaut 10 000 unités/jour (une recherche ≈ 100 unités) | Pas d'accès au fichier vidéo ; pas de donnée « effet utilisé » : l'analyse se fait sur ce que tu fournis ou ce que montrent les métadonnées. |
| **TikTok** | tendances | — | — | **Pas d'API publique de tendances.** Research API réservée aux chercheurs académiques approuvés. oEmbed (titre, auteur, miniature d'un lien) est autorisé. Le Creative Center est consultable mais son scraping est contraire aux conditions. → Veille TikTok **semi-manuelle** : tu colles des liens ou importes tes propres enregistrements de référence, l'agent les analyse et les classe. |
| **Musique** | proposition de morceaux | Phase 5 | Selon la source : bibliothèque locale (fichiers que tu possèdes), **Jamendo API** (licences Creative Commons ; usage commercial = licence payante), Free Music Archive ; Epidemic Sound / Artlist sur abonnement, sans API publique générale (liens seulement). | Préécoute uniquement quand l'API la fournit. **Sons TikTok non téléchargeables** → export sans musique + nom/lien du son suggéré. Les conditions exactes de chaque source seront revérifiées en Phase 5. |
| **Hugging Face** | téléchargement des modèles open source (Whisper, SigLIP, pyannote) | Oui, une fois | Gratuit ; pyannote exige l'acceptation des conditions | Modèles stockés localement ensuite. |

Aucun autre service tiers ne reçoit tes fichiers.

---

## 6. Limitations techniques et coûts

### 6.1 Matériel

| Tâche | Sans GPU | Avec GPU NVIDIA (≥ 8 Go) ou Apple Silicon |
|---|---|---|
| Transcription Whisper large-v3 (1 h d'audio) | ~1 h à plusieurs heures (modèle « small/turbo » conseillé) | quelques minutes |
| Embeddings SigLIP (≈ 1 000 images-clés) | quelques minutes | < 1 min |
| Rendu 1080p H.264 | ~temps réel à 2× | plus rapide avec NVENC / VideoToolbox |
| Proxies | lot de nuit pour de gros volumes | rapide |

**Point à me confirmer : ton système d'exploitation (Windows / macOS) et ta carte graphique.** Cela change les encodeurs matériels, l'empaquetage Tauri et la taille des modèles locaux.

L'environnement cloud où je développe n'a **pas de GPU** (4 cœurs, 15 Go de RAM) : les tests automatisés utiliseront des modèles légers et des rushs courts. Les essais à l'échelle réelle se feront sur ta machine.

### 6.2 Coût estimé de l'API Claude (tarifs publics au 03/11/2026, à revérifier)

| Modèle | Entrée / 1 M jetons | Sortie / 1 M jetons |
|---|---|---|
| `claude-opus-5-5` | 4 $ | 20 $ |
| `claude-sonnet-5-5` | 2 $ | 10 $ |
| `claude-haiku-5-5` | 0,10 $ | 0,50 $ |

Estimation pour le **Graduation Recap** (hypothèse : ~60 rushs, ~30 min de rushs, ~300 plans, 3 images-clés réduites par plan) :

| Poste | Volume approximatif | Avec Opus 5.5 | Avec Haiku 5.5 pour les images |
|---|---|---|---|
| Description des plans (vision) | ~0,7 M jetons entrée, ~0,1 M sortie | ~5 $ | ~0,15 $ |
| Sélection + storytelling | ~60 k entrée, ~15 k sortie | ~0,55 $ | ~0,55 $ (Opus conservé) |
| Chat éditeur (~20 échanges, cache de contexte) | ~0,4 M entrée, ~40 k sortie | ~2,5 $ | ~2,5 $ |
| **Total par projet** | | **~8 $** | **~3 $** |

Ce sont des ordres de grandeur ; l'application affichera le coût réel de chaque appel (`usage` renvoyé par l'API) dans le journal. Mode « confidentialité maximale » : description par modèle local → coût API proche de zéro pour la vision.

### 6.3 Autres limitations

- La compréhension des **émotions** est probabiliste : l'IA propose, tu valides.
- **Pas de copie des ressources CapCut** : effets réimplémentés, ressources sous licence libre documentée (fichier `LICENSES-ASSETS.md` tenu à jour).
- Codecs : le **HEVC** dépend des licences de la plateforme pour la lecture ; l'encodage `libx265` est disponible. ProRes : encodage via `prores_ks` partout, lecture dans l'interface via proxy uniquement.
- Fichiers iPhone (HDR Dolby Vision / HLG) : conversion vers SDR à gérer correctement (tone mapping) — prévu en Phase 3/4.

---

## 7. Difficulté estimée par phase

| Phase | Contenu | Difficulté | Risque principal |
|---|---|---|---|
| 0 | Analyse & architecture | — | — |
| 1 | Base : app, projets, import, bibliothèque, lecture | ★★☆☆☆ | Empaquetage Tauri + sidecar Python |
| 2 | Analyse intelligente | ★★★☆☆ | Temps de calcul sans GPU, qualité des catégories |
| 3 | Premier moteur de montage + export | ★★★★☆ | **Qualité narrative**, précision des points de coupe, synchro A/V |
| 4 | Effets, transitions, textes, étalonnage, audio | ★★★★☆ | Parité aperçu/rendu, performance des shaders |
| 5 | Musique & tendances | ★★★☆☆ | Accès aux données et aux licences, pas la technique |
| 6 | Éditeur pro (timeline multipiste, chat, versions) | ★★★★★ | Ergonomie et performance de la timeline |
| 7 | Multi-format & recadrage intelligent | ★★★☆☆ | Suivi des sujets, repositionnement des textes |
| 8 | Tests, optimisation | ★★★☆☆ | Gros volumes, cas limites de formats |

**Ajustement proposé de l'ordre** : une timeline *basique* (lecture, déplacement, coupe) arrive dès la Phase 3, pour que tu puisses corriger le premier montage IA. La Phase 6 la rend professionnelle. De même, l'export 16:9 1080p est livré en Phase 3 (pour le Graduation Recap), le multi-format en Phase 7.

---

## 8. Plan de développement détaillé

### Phase 1 — Base du logiciel
1. Monorepo : `apps/desktop` (Tauri + React), `engine/` (Python, package `studio_core`), `docs/`, `tests/fixtures/` (rushs de test générés par FFmpeg).
2. Moteur : FastAPI, configuration, journalisation (fichier + interface), file de tâches persistante avec reprise.
3. Projets : création / ouverture / sauvegarde automatique (`project.json` + `project.db`), liste des projets récents.
4. Import : glisser-déposer de fichiers/dossiers → `ffprobe` (durée, résolution, fps, codec, rotation, audio, HDR) → enregistrement par **référence + empreinte** ; détection des fichiers déplacés/manquants.
5. Proxies H.264 720p + miniatures + forme d'onde, en tâche de fond avec progression.
6. Bibliothèque média : grille, filtres (type, durée, résolution), recherche par nom, détail d'un média.
7. Lecteur : lecture du proxy, image par image, points d'entrée/sortie.
8. Lancement de l'app : le processus Tauri démarre le moteur Python, contrôle de santé, arrêt propre.

### Phase 2 — Analyse intelligente
Détection de plans · images-clés · qualité (flou, exposition, tremblement) · doublons · transcription mot à mot · silences/hésitations · locuteurs (optionnel) · embeddings + catégories + recherche en langage naturel dans la bibliothèque · regroupement de visages · description des plans (cloud avec consentement, ou local) · score de « moments forts ». Écran de consentement et réglages de confidentialité.

### Phase 3 — Premier moteur de montage
Schéma Timeline JSON + journal d'opérations · agent de sélection · agent storytelling (sortie JSON validée) · agent de montage (coupes sur mots/silences, B-roll sur dialogue) · compilateur FFmpeg par segments · mixage audio (normalisation, ducking) · export MP4 H.264 1080p · contrôle qualité · timeline basique · **premier Graduation Recap réel**.

### Phase 4 — Montage avancé
Catalogue d'effets (manifeste JSON + implémentation) · niveaux Minimal/Balanced/Creative · transitions (fondu, flash, zoom, blur, whip pan) · keyframes · textes animés et sous-titres (ASS) · profil de DA (LUT, courbes, grain, vignettage, typographies) · effets sonores (bibliothèque libre de droits) · amélioration de la voix · moteur de shaders.

### Phase 5 — Musique & tendances
Bibliothèque musicale locale + sources sous licence · préécoute · favoris/historique · détection tempo/beats · synchronisation des cuts · remplacement de musique sans refaire le montage · export avec/sans musique · veille YouTube (API) + import de références TikTok · bibliothèque de tendances sourcées · évaluation de compatibilité avec ta DA.

### Phase 6 — Éditeur professionnel
Timeline multipiste complète (glisser, rogner, ripple, magnétisme, zoom) · Chat Editor avec diff avant/après · historique, versions nommées, restauration · verrouillage de séquences · modifications locales (« refais les 20 premières secondes ») · rendu d'aperçu en arrière-plan · profils personnels et apprentissage des préférences.

### Phase 7 — Export multi-plateforme
Tous ratios/résolutions/fps/codecs (H.264, H.265, ProRes, MOV/MP4) · profils plateformes · variantes indépendantes · recadrage intelligent suivi de sujet · repositionnement textes/sous-titres (zones de sécurité de chaque plateforme) · aperçus comparés · exports en lot.

### Phase 8 — Tests & optimisation
Projets de 100+ rushs / 50+ Go · reprise après coupure · synchro A/V sur longues durées · vérification qualité systématique des exports · profilage mémoire · correction des bugs.

---

## 9. Critères de validation par phase

Une phase n'est « terminée » que si **tous** ses critères sont vérifiés par des tests automatisés et/ou une démonstration sur fichiers réels.

| Phase | Critères vérifiables |
|---|---|
| **1** | L'app s'installe et démarre sur ta machine ; le moteur démarre/s'arrête avec elle. · Import de 50 fichiers mixtes (MP4/MOV, H.264/HEVC, iPhone/caméra) : 100 % listés avec métadonnées exactes (comparées à ffprobe). · Hash des originaux **identique avant/après** toutes les opérations. · Proxies lisibles dans le lecteur. · Fermeture brutale pendant la génération des proxies → la tâche reprend à la réouverture. · Projet rouvert identique. |
| **2** | Sur un jeu de rushs annotés à la main : détection de plans ≥ 90 % des changements réels à ±0,5 s ; plans flous signalés ; doublons détectés ; transcription française avec horodatage mot à mot ; recherche « plans de foule » qui renvoie des plans pertinents. · Aucun envoi réseau si le mode local est activé (vérifié par test). |
| **3** | À partir des rushs de remise des diplômes : un **fichier MP4 réel** 1920×1080, 1 à 2 min, lu sans erreur par ffprobe/VLC. · Contrôle qualité : décalage A/V < 1 image, pas d'image noire involontaire, loudness dans la cible. · Chaque plan de la timeline renvoie à un vrai passage d'un rush (vérification automatique). · Re-rendu de la même timeline = même résultat. · Ton avis : la structure narrative a du sens. |
| **4** | Chaque effet du catalogue a un test de rendu (image de référence). · Les 3 niveaux d'intensité produisent des montages mesurablement différents (nombre et type d'effets). · Sous-titres synchronisés à ±100 ms des mots. |
| **5** | Chaque tendance enregistrée a un lien source + date ; un test refuse toute fiche sans source. · Changement de musique : timeline conservée, seuls les ancrages modifiés. · Cuts à ±1 image des beats détectés. · Export sans musique : piste musique absente, sons originaux conservés. |
| **6** | Chaque commande du chat produit un diff d'opérations ; les séquences verrouillées ne changent jamais (test). · Annuler/rétablir sur 100 opérations sans divergence. · Restauration d'une ancienne version identique bit à bit au JSON d'origine. |
| **7** | Une timeline 16:9 → variantes 9:16, 1:1, 4:5 : les visages restent dans le cadre sur ≥ 95 % des images (mesuré par détection) ; textes dans les zones de sécurité. · Variantes modifiables sans affecter l'original. |
| **8** | Projet de 100+ rushs analysé et monté sans dépassement mémoire. · Exports vérifiés automatiquement. · Aucune perte de données après coupure. |

---

## 10. Recommandations et décisions à valider

1. **Valider l'architecture** : Tauri + React / moteur Python / FFmpeg / Timeline JSON maison compatible OTIO / SQLite.
2. **Ton matériel et ton OS** (Windows ou macOS, GPU) — impacte l'empaquetage et les modèles locaux.
3. **Confidentialité** : accepter par défaut l'envoi vers l'API Claude des *transcriptions et images-clés réduites* (meilleure qualité), ou mode 100 % local par défaut ?
4. **Budget API** : modèle Opus 5.5 partout (~8 $/projet estimé), ou un modèle moins cher pour la description des images (~3 $/projet) ?
5. **Langue des rushs** : principalement français ? (choix du modèle Whisper)
6. **Rushs du Graduation Recap** : pour les Phases 2–3, j'aurai besoin d'un échantillon (quelques rushs) pour tester ; s'ils ne peuvent pas quitter ta machine, je travaille sur des rushs de test et tu valides en local.

Dès validation, je démarre la **Phase 1** dans ce dépôt.
