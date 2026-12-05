#!/usr/bin/env bash
# Lance MY AI VIDEO STUDIO en mode local : le moteur sert l'interface sur http://127.0.0.1:8765
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# Lancé par double-clic, le Terminal ne charge pas toujours le PATH de Homebrew
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
PORT="${MAVS_PORT:-8765}"
URL="http://127.0.0.1:$PORT"

# Déjà lancé ? On ouvre simplement le site.
if curl -s -m 1 --noproxy "*" "$URL/api/health" >/dev/null 2>&1; then
  echo "MY AI VIDEO STUDIO tourne déjà → $URL"
  [[ "$(uname)" == "Darwin" ]] && open "$URL"
  exit 0
fi

# Mise à jour automatique (20 s maximum ; sans Internet, on lance la version actuelle)
if [ -z "${MAVS_NO_UPDATE:-}" ] && [ -d "$ROOT/.git" ] && command -v git >/dev/null 2>&1; then
  # npm peut réécrire ce fichier sur le Mac : on le remet tel quel pour pouvoir mettre à jour
  git -C "$ROOT" checkout -q -- apps/desktop/package-lock.json 2>/dev/null || true
  if git -C "$ROOT" diff --quiet 2>/dev/null; then
    echo "→ Recherche de mises à jour…"
    before="$(git -C "$ROOT" rev-parse HEAD)"
    git -C "$ROOT" pull --ff-only -q >/dev/null 2>&1 &
    gp=$!
    for _ in $(seq 20); do kill -0 "$gp" 2>/dev/null || break; sleep 1; done
    kill "$gp" 2>/dev/null || true
    wait "$gp" 2>/dev/null || true
    if [ "$(git -C "$ROOT" rev-parse HEAD)" != "$before" ]; then
      echo "✓ Nouvelle version installée."
      exec env MAVS_NO_UPDATE=1 /bin/bash "$ROOT/scripts/start.sh" "$@"
    fi
  else
    echo "(Mise à jour automatique désactivée : des fichiers ont été modifiés à la main.)"
  fi
fi

need() { command -v "$1" >/dev/null 2>&1 || { echo "❌ $1 introuvable. $2"; exit 1; }; }
need ffmpeg "Installe-le avec : brew install ffmpeg"
PY="$(command -v python3.13 || command -v python3.12 || command -v python3.11 || command -v python3 || true)"
[ -n "$PY" ] || { echo "❌ Python introuvable. Installe-le avec : brew install python@3.12"; exit 1; }
need node "Installe Node.js 20+ : brew install node"

"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' \
  || { echo "❌ Python 3.11 ou plus récent requis (brew install python@3.12)"; exit 1; }
# Un environnement créé avec un Python trop ancien est recréé
if [ -x "$ROOT/engine/.venv/bin/python" ] && ! "$ROOT/engine/.venv/bin/python" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
  rm -rf "$ROOT/engine/.venv"
fi

cd "$ROOT/engine"
if [ ! -x .venv/bin/python ]; then
  echo "→ Création de l'environnement Python…"
  "$PY" -m venv .venv
fi
if [ ! -f .venv/.installed ] || [ pyproject.toml -nt .venv/.installed ]; then
  echo "→ Installation des dépendances du moteur (quelques minutes la première fois)…"
  LOG="$(mktemp)"
  if ! { .venv/bin/pip install -q --upgrade pip && .venv/bin/pip install -q -e ".[dev]"; } >"$LOG" 2>&1; then
    cat "$LOG"; echo "❌ L'installation a échoué (message ci-dessus)."; exit 1
  fi
  rm -f "$LOG"
  touch .venv/.installed
fi

cd "$ROOT/apps/desktop"
if [ ! -d node_modules ] || [ package.json -nt node_modules ]; then
  echo "→ Installation des dépendances de l'interface…"
  npm install --silent
fi
if [ ! -f dist/index.html ] || [ -n "$(find src index.html -newer dist/index.html -print -quit)" ]; then
  echo "→ Construction de l'interface…"
  npm run build --silent
fi

# IA locale (Ollama) : facultative. Installée une fois si Homebrew est là, puis lancée en arrière-plan.
if [[ "$(uname)" == "Darwin" ]] && [ -z "${MAVS_NO_OLLAMA:-}" ]; then
  BREW="$(command -v brew || ls /opt/homebrew/bin/brew /usr/local/bin/brew 2>/dev/null | head -1 || true)"
  if ! command -v ollama >/dev/null 2>&1 && [ -n "$BREW" ] && [ ! -f "$ROOT/engine/.venv/.ollama-tried" ]; then
    echo "→ Installation de l'IA locale (Ollama, une seule fois)…"
    touch "$ROOT/engine/.venv/.ollama-tried"
    HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_ENV_HINTS=1 "$BREW" install ollama >/dev/null 2>&1 || echo "   (Ollama non installé : l'outil marche quand même, sans IA locale)"
  fi
  if command -v ollama >/dev/null 2>&1 && ! curl -s -m 1 http://127.0.0.1:11434/api/version >/dev/null 2>&1; then
    { [ -n "$BREW" ] && "$BREW" services start ollama >/dev/null 2>&1; } || (nohup ollama serve >/dev/null 2>&1 &)
  fi
fi

if [[ "$(uname)" == "Darwin" ]]; then
  (sleep 2 && open "$URL") &
fi
cd "$ROOT/engine"
exec env MAVS_PORT="$PORT" MAVS_UI_DIR="$ROOT/apps/desktop/dist" .venv/bin/python -m studio_core
