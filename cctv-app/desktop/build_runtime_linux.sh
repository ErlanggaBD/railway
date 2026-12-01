#!/usr/bin/env bash
# Bangun runtime Python Linux yang ikut dibundel ke AppImage/.deb.
# Dijalankan di Linux, tidak butuh Python sistem selain untuk mengunduh.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PY_VERSION="3.12.16"
PBS_TAG="20261124"
PBS_NAME="cpython-${PY_VERSION}+${PBS_TAG}-x86_64-unknown-linux-gnu-install_only.tar.gz"
PBS_URL="https://github.com/astral-sh/python-build-standalone/releases/download/${PBS_TAG}/${PBS_NAME}"
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/railway-runtime"
TARGET="$ROOT/runtime-linux"

mkdir -p "$CACHE"
if [ ! -f "$CACHE/$PBS_NAME" ]; then
  echo "[1/4] Unduh CPython Linux portabel"
  curl -fL --retry 3 -o "$CACHE/$PBS_NAME.part" "$PBS_URL"
  mv "$CACHE/$PBS_NAME.part" "$CACHE/$PBS_NAME"
else
  echo "[1/4] Pakai cache $CACHE/$PBS_NAME"
fi

echo "[2/4] Ekstrak runtime"
rm -rf "$TARGET"
mkdir -p "$TARGET"
tar -xzf "$CACHE/$PBS_NAME" -C "$TARGET" --strip-components=1

echo "[3/4] Pasang dependensi ke runtime"
"$TARGET/bin/python3" -m pip install --upgrade pip
"$TARGET/bin/python3" -m pip install \
  --target "$TARGET/lib/python3.12/site-packages" \
  --upgrade -r requirements-desktop.txt

# Ultralytics menarik opencv-python yang membawa Qt (~200 MB). Aplikasi desktop
# tidak memakai imshow, jadi diganti opencv-python-headless.
SITE="$TARGET/lib/python3.12/site-packages"
rm -rf "$SITE/cv2" "$SITE"/opencv_python-*.dist-info "$SITE/opencv_python.libs"
"$TARGET/bin/python3" -m pip install --quiet --no-deps \
  --target "$SITE" "opencv-python-headless==5.1.0.95"

echo "[4/4] Prune dan uji import"
python3 - "$SITE" <<'PY'
import shutil
import sys
from pathlib import Path

site = Path(sys.argv[1])
removed = 0
for path in site.rglob("*"):
    if path.is_dir():
        continue
    if path.suffix in {".lib", ".pdb", ".a"}:
        try:
            removed += path.stat().st_size
            path.unlink()
        except OSError:
            pass
for folder in ("torch/include", "torch/share", "torch/test",
               "polars", "_polars_runtime_32"):
    target = site / folder
    if target.is_dir():
        removed += sum(p.stat().st_size for p in target.rglob("*") if p.is_file())
        shutil.rmtree(target, ignore_errors=True)
for pattern in ("polars-*.dist-info", "polars_runtime_32-*.dist-info"):
    for dist in site.glob(pattern):
        removed += sum(p.stat().st_size for p in dist.rglob("*") if p.is_file())
        shutil.rmtree(dist, ignore_errors=True)
print(f"prune: hemat {removed / 1024 / 1024:.0f} MB")
PY

"$TARGET/bin/python3" - <<'PY'
import cv2
import fastapi
import serial
import torch
import ultralytics
import uvicorn
print("OK", cv2.__version__, torch.__version__, ultralytics.__version__)
PY

echo "Runtime Linux siap: $TARGET"
