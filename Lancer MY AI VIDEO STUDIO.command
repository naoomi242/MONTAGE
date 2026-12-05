#!/usr/bin/env bash
# Double-clique sur ce fichier (dans le Finder) pour lancer le site local.
# Pour l'arrêter : ferme la fenêtre du Terminal ou fais Ctrl+C.
cd "$(dirname "$0")"
exec ./scripts/start.sh
