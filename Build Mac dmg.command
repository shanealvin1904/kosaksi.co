#!/bin/bash
# Builds kosaksi.co.app and kosaksi.co.dmg on this Mac. Double-click it in Finder.
# The finished .dmg goes into the "dist" folder next to this file.
HERE="$(cd "$(dirname "$0")" && pwd)"
LOG="$HERE/build-log.txt"
exec > >(tee "$LOG") 2>&1
set -e
echo "kosaksi.co: building the Mac app ($(uname -m))..."
WORK="$(mktemp -d /tmp/kosaksi-build.XXXX)"
cp -R "$HERE/app.py" "$HERE/discord_ipc.py" "$HERE/discord_auth.py" "$HERE/games_db.py" "$HERE/updater.py" "$HERE/dna.py" "$HERE/journal.py" "$HERE/moments.py" "$HERE/game_icons.py" "$HERE/social.py" "$HERE/stats.py" "$HERE/tray.py" "$HERE/appwindow.py" "$HERE/finder.py" "$HERE/glow.py" "$HERE/web" "$HERE/assets" "$WORK/"
cd "$WORK"
PY=$(command -v python3)
echo "Using $PY ($($PY --version))"
$PY -m venv venv
source venv/bin/activate
pip install --quiet --upgrade pip && pip install --quiet -r "$HERE/requirements-build.txt"
pyinstaller --noconfirm --windowed --name kosaksi.co --icon assets/icon.icns \
  --add-data "web:web" --add-data "assets/posters:assets/posters" --add-data "assets/emblems:assets/emblems" --add-data "assets/icon.png:assets" --add-data "assets/tray.png:assets" --hidden-import pystray._darwin \
  --collect-data webview --hidden-import webview.platforms.cocoa --hidden-import WebKit --hidden-import Quartz \
  --hidden-import Security --hidden-import UniformTypeIdentifiers \
  --osx-bundle-identifier co.kosaksi.app --collect-data certifi app.py
plutil -replace NSHighResolutionCapable -bool true dist/kosaksi.co.app/Contents/Info.plist
codesign --force --deep --sign - dist/kosaksi.co.app
mkdir dmg && cp -R dist/kosaksi.co.app dmg/ && ln -s /Applications dmg/Applications
ARCH=$([ "$(uname -m)" = "arm64" ] && echo apple-silicon || echo intel)
NAME="kosaksi.co-mac-$ARCH.dmg"          # the name the in-app updater looks for in a release
hdiutil create -volname "kosaksi.co" -srcfolder dmg -ov -format UDZO "$NAME"
mkdir -p "$HERE/dist"
cp "$NAME" "$HERE/dist/"
echo "DONE: $HERE/dist/$NAME"
open "$HERE/dist"
