#!/usr/bin/env bash
# Installation en une commande de MY AI VIDEO STUDIO sur macOS.
# Usage : /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/naoomi242/montage/claude/peaceful-pascal-ffn1iw/scripts/install-mac.sh)"
set -euo pipefail

REPO="https://github.com/naoomi242/montage.git"
DEST="$HOME/montage"

say() { printf "\n\033[1;35m▶ %s\033[0m\n" "$1"; }

# 1. Homebrew
if [ -x /opt/homebrew/bin/brew ]; then BREW=/opt/homebrew/bin/brew
elif [ -x /usr/local/bin/brew ]; then BREW=/usr/local/bin/brew
else
  say "Installation de Homebrew (ton mot de passe de session va être demandé, il ne s'affiche pas quand tu le tapes)"
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
  BREW=/opt/homebrew/bin/brew; [ -x "$BREW" ] || BREW=/usr/local/bin/brew
fi
eval "$("$BREW" shellenv)"
LINE="eval \"\$($BREW shellenv)\""
grep -qsF "$LINE" "$HOME/.zprofile" || { echo >> "$HOME/.zprofile"; echo "$LINE" >> "$HOME/.zprofile"; }

# 2. Outils (répond « oui » automatiquement aux questions de Homebrew)
say "Installation des outils (FFmpeg, Python, Node, Git, Ollama) — quelques minutes"
export HOMEBREW_NO_ENV_HINTS=1
( set +o pipefail; yes y | brew install ffmpeg python@3.12 node git ollama )
brew services start ollama >/dev/null 2>&1 || true

# 3. Logiciel
if [ -d "$DEST/.git" ]; then
  say "Mise à jour du logiciel"
  git -C "$DEST" checkout -q -- apps/desktop/package-lock.json 2>/dev/null || true
  git -C "$DEST" pull --ff-only
else
  say "Téléchargement du logiciel dans $DEST"
  git clone "$REPO" "$DEST"
fi
chmod +x "$DEST/scripts/"*.sh "$DEST/"*.command

# 4. Application avec icône sur le Bureau
"$DEST/scripts/make-mac-app.sh"

# 5. Lancement
say "Premier lancement (installation des dépendances, puis le site s'ouvre dans ton navigateur)"
exec "$DEST/scripts/start.sh"
