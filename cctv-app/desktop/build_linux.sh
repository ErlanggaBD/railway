#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

echo "[1/4] Siapkan virtual environment dan dependensi CPU-only"
if [ ! -d .venv-desktop ]; then
  python3 -m venv .venv-desktop
fi
# shellcheck disable=SC1091
source .venv-desktop/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-desktop.txt

echo "[2/4] PyInstaller onedir"
python -m PyInstaller --noconfirm --clean desktop/RailwayCrossingAI.spec

echo "[3/4] Susun AppDir"
APPDIR=dist/AppDir.RailwayCrossingAI
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin" \
         "$APPDIR/usr/share/applications" \
         "$APPDIR/usr/share/icons/hicolor/scalable/apps"
cp -a dist/RailwayCrossingAI/. "$APPDIR/usr/bin/"
cp desktop/railway-crossing-ai.desktop "$APPDIR/usr/share/applications/"
cp app/ui/static/icon.svg \
   "$APPDIR/usr/share/icons/hicolor/scalable/apps/railway-crossing-ai.svg"
cp desktop/AppRun "$APPDIR/AppRun"
chmod +x "$APPDIR/AppRun"

echo "[4/4] AppImage"
if ! command -v appimagetool >/dev/null 2>&1; then
  echo "appimagetool belum terpasang. Unduh dari https://appimage.org/ lalu tambahkan ke PATH."
  exit 1
fi
appimagetool "$APPDIR" dist/RailwayCrossingAI-v1.4.4.AppImage
echo "Selesai: dist/RailwayCrossingAI-v1.4.4.AppImage"
