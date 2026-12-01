"""Entrypoint desktop Railway Crossing AI System.

Menjalankan Uvicorn di thread dalam proses yang sama, lalu membuka jendela
pywebview ke alamat loopback. Tidak perlu terminal atau browser manual.
"""

from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("RAILWAY_DESKTOP", "1")

from app import config  # noqa: E402
from app.paths import DATA_DIR, FROZEN, first_run_seed  # noqa: E402

first_run_seed()


def _port_bebas() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as soket:
        soket.bind(("127.0.0.1", 0))
        return int(soket.getsockname()[1])


def _tunggu_siap(port: int, batas: float = 180.0) -> bool:
    url = f"http://127.0.0.1:{port}/api/health"
    akhir = time.monotonic() + batas
    while time.monotonic() < akhir:
        try:
            with urllib.request.urlopen(url, timeout=0.5) as respons:
                if respons.status == 200:
                    return True
        except Exception:
            time.sleep(0.1)
    return False


def _buka_jendela(url: str) -> None:
    try:
        import webview
    except ImportError:
        print("pywebview tidak tersedia. Membuka browser default.")
        webbrowser.open(url)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            return

    jendela = webview.create_window(
        "Railway Crossing AI System",
        url,
        width=1440,
        height=900,
        min_size=(1024, 700),
        resizable=True,
    )
    webview.start()
    del jendela


def main() -> None:
    parser = argparse.ArgumentParser(description="Railway Crossing AI System")
    parser.add_argument(
        "--no-window", action="store_true", help="jalankan server tanpa jendela"
    )
    parser.add_argument("--port", type=int, default=0, help="port loopback, 0 = otomatis")
    # Hanya PyInstaller yang mengabaikan argumen. Runtime portabel Electron
    # tetap butuh --no-window dan --port dari proses induk.
    args = parser.parse_args([] if getattr(sys, "frozen", False) else None)

    import uvicorn

    from app.api import app as fastapi_app

    port = args.port or _port_bebas()
    konfigurasi = uvicorn.Config(
        fastapi_app,
        host="127.0.0.1",
        port=port,
        log_level="info",
        access_log=False,
    )
    server = uvicorn.Server(konfigurasi)
    thread = threading.Thread(target=server.run, name="uvicorn", daemon=True)
    thread.start()

    if not _tunggu_siap(port):
        server.should_exit = True
        thread.join(timeout=5)
        raise SystemExit("Server gagal start.")

    print(f"Railway Crossing AI System: http://127.0.0.1:{port}/")
    print(f"Folder data: {DATA_DIR}")
    if not config.SOURCE_AVAILABLE:
        print("Sumber video tidak ditemukan. Deteksi berjalan dalam mode simulasi.")

    try:
        if args.no_window:
            while not server.should_exit:
                time.sleep(0.5)
        else:
            _buka_jendela(f"http://127.0.0.1:{port}/")
    except KeyboardInterrupt:
        pass
    finally:
        server.should_exit = True
        thread.join(timeout=5)


if __name__ == "__main__":
    main()
