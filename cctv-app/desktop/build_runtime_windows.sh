#!/usr/bin/env bash
# Bangun runtime Python Windows dari Linux tanpa Wine dan tanpa Python Windows.
#
# Resolusi paket memakai uv karena pip mengevaluasi environment marker pada
# host Linux. Akibatnya pip ikut mengunduh paket Linux saja seperti
# nvidia-nccl-cu12 dan uvloop, lalu gagal. uv mengevaluasi marker untuk
# --python-platform windows, jadi hanya wheel win_amd64 yang diambil.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PY_VERSION="3.12.16"
PBS_TAG="20261124"
PBS_NAME="cpython-${PY_VERSION}+${PBS_TAG}-x86_64-pc-windows-msvc-install_only.tar.gz"
PBS_URL="https://github.com/astral-sh/python-build-standalone/releases/download/${PBS_TAG}/${PBS_NAME}"
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/railway-runtime"
TARGET="$ROOT/runtime-win"
VC_TAG="14.44.35211.0"

mkdir -p "$CACHE"

if [ ! -f "$CACHE/$PBS_NAME" ]; then
  echo "[1/5] Unduh CPython Windows portabel"
  curl -fL --retry 3 -o "$CACHE/$PBS_NAME.part" "$PBS_URL"
  mv "$CACHE/$PBS_NAME.part" "$CACHE/$PBS_NAME"
else
  echo "[1/5] Pakai cache $CACHE/$PBS_NAME"
fi

echo "[2/5] Ekstrak runtime"
rm -rf "$TARGET"
mkdir -p "$TARGET"
tar -xzf "$CACHE/$PBS_NAME" -C "$TARGET" --strip-components=1

# uv dipakai untuk cross-resolution. Kalau belum ada, pasang ke venv lokal
# supaya tidak mengubah Python sistem.
UV="$(command -v uv || true)"
if [ -z "$UV" ]; then
  if [ ! -x "$CACHE/uv-venv/bin/uv" ]; then
    echo "uv belum ada. Pasang ke $CACHE/uv-venv"
    python3 -m venv "$CACHE/uv-venv"
    "$CACHE/uv-venv/bin/python" -m pip install --quiet uv
  fi
  UV="$CACHE/uv-venv/bin/uv"
fi

echo "[3/5] Pasang dependensi win_amd64 ke runtime"
"$UV" pip install \
  --python-platform windows \
  --python-version 3.12 \
  --target "$TARGET/Lib/site-packages" \
  --only-binary :all: \
  -r requirements-win.txt

# Ultralytics menarik opencv-python. Aplikasi desktop tidak memakai imshow,
# jadi wheel headless dipakai. Ukurannya lebih kecil dan tanpa dependensi Qt.
rm -rf "$TARGET/Lib/site-packages/cv2" "$TARGET"/Lib/site-packages/opencv_python-*.dist-info
"$UV" pip install \
  --python-platform windows \
  --python-version 3.12 \
  --target "$TARGET/Lib/site-packages" \
  --only-binary :all: \
  --no-deps \
  "opencv-python-headless==5.1.0.95"

echo "[4/5] Ambil DLL Visual C++ 2022 x64"
# python-build-standalone membawa vcruntime140, tetapi tidak membawa msvcp140.
# torch, torchvision, dan opencv membutuhkannya. DLL diambil langsung dari
# vc_redist.x64.exe resmi Microsoft, jadi tidak perlu menjalankan installer
# (yang menuntut hak admin) di laptop operator.
VC_DIR="$CACHE/vcruntime-$VC_TAG"
if [ ! -f "$VC_DIR/msvcp140.dll" ]; then
  mkdir -p "$VC_DIR"
  VC_EXE="$CACHE/vc_redist.x64.exe"
  if [ ! -f "$VC_EXE" ]; then
    curl -fL --retry 3 -o "$VC_EXE.part" https://aka.ms/vs/17/release/vc_redist.x64.exe
    mv "$VC_EXE.part" "$VC_EXE"
  fi
  python3 - "$VC_EXE" "$CACHE" <<'PY'
import sys
from pathlib import Path

exe = Path(sys.argv[1]).read_bytes()
out = Path(sys.argv[2]) / "vcredist-cabs"
out.mkdir(parents=True, exist_ok=True)
idx = 0
n = 0
while True:
    i = exe.find(b"MSCF", idx)
    if i < 0:
        break
    size = int.from_bytes(exe[i + 8:i + 12], "little")
    if 0 < size <= len(exe) - i:
        (out / f"cab{n}.cab").write_bytes(exe[i:i + size])
        n += 1
    idx = i + 4
print("cab ditemukan:", n)
PY
  7z x -y -o"$CACHE/vcredist-cabs/inner" "$CACHE/vcredist-cabs/cab1.cab" >/dev/null
  7z x -y -o"$VC_DIR" "$CACHE/vcredist-cabs/inner/a12" >/dev/null
  for dll in "$VC_DIR"/*.dll_amd64; do
    mv "$dll" "${dll%_amd64}"
  done
fi

for dll in msvcp140.dll msvcp140_1.dll msvcp140_2.dll msvcp140_atomic_wait.dll \
  concrt140.dll vcruntime140.dll vcruntime140_1.dll vcruntime140_threads.dll; do
  if [ -f "$VC_DIR/$dll" ]; then
    cp -f "$VC_DIR/$dll" "$TARGET/$dll"
  else
    echo "PERINGATAN: $dll tidak ditemukan di $VC_DIR" >&2
  fi
done

echo "[5/5] Prune file build-only"
# Header, .lib, dan test tidak dipakai runtime. Memangkas ukuran installer.
python3 - "$TARGET/Lib/site-packages" <<'PY'
import shutil
import sys
from pathlib import Path

site = Path(sys.argv[1])
removed = 0
for path in site.rglob("*"):
    if path.is_dir():
        continue
    name = path.name
    if path.suffix in {".lib", ".pdb", ".a"} or name.endswith((".pyc", ".pyi")):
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
# Polars hanya dipakai fungsi training/benchmark Ultralytics, bukan predict.
for dist in site.glob("polars-*.dist-info"):
    removed += sum(p.stat().st_size for p in dist.rglob("*") if p.is_file())
    shutil.rmtree(dist, ignore_errors=True)
for dist in site.glob("polars_runtime_32-*.dist-info"):
    shutil.rmtree(dist, ignore_errors=True)
print(f"hemat {removed / 1024 / 1024:.0f} MB")
PY

echo "Runtime Windows siap: $TARGET"
