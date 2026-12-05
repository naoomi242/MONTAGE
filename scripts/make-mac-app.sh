#!/usr/bin/env bash
# Crée l'application « MY AI VIDEO STUDIO » (avec son icône) sur le Bureau macOS.
# L'app ouvre le site s'il tourne déjà, sinon lance le moteur dans une fenêtre Terminal.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$HOME/Desktop/MY AI VIDEO STUDIO.app"
ICON_SRC="$ROOT/assets/icon-1024.png"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>MY AI VIDEO STUDIO</string>
  <key>CFBundleDisplayName</key><string>MY AI VIDEO STUDIO</string>
  <key>CFBundleIdentifier</key><string>local.myaivideostudio.launcher</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>run</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
</dict>
</plist>
PLIST

cat > "$APP/Contents/MacOS/run" <<RUN
#!/bin/bash
if /usr/bin/curl -s -m 1 --noproxy "*" http://127.0.0.1:8765/api/health >/dev/null 2>&1; then
  /usr/bin/open "http://127.0.0.1:8765"
else
  /usr/bin/open -a Terminal "$ROOT/scripts/start.sh"
fi
RUN
chmod +x "$APP/Contents/MacOS/run"

# Icône .icns (outils intégrés à macOS : sips et iconutil)
SET="$(mktemp -d)/AppIcon.iconset"
mkdir -p "$SET"
for s in 16 32 128 256 512; do
  sips -z $s $s "$ICON_SRC" --out "$SET/icon_${s}x${s}.png" >/dev/null
  d=$((s * 2))
  sips -z $d $d "$ICON_SRC" --out "$SET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$SET" -o "$APP/Contents/Resources/AppIcon.icns"
rm -rf "$(dirname "$SET")"

# Ancien raccourci .command remplacé par l'app
rm -f "$HOME/Desktop/MY AI VIDEO STUDIO.command"
touch "$APP"
echo "✅ Application créée sur le Bureau : MY AI VIDEO STUDIO"
