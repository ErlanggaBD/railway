"""Resolver path untuk mode web dan mode desktop (PyInstaller).

Mode web memakai folder proyek seperti sebelumnya. Saat dibekukan, resource
dibaca dari bundle, sedangkan data operator ditulis ke folder data pengguna.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "RailwayCrossingAI"
DATA_FOLDER = "railway-crossing-ai"


# Electron menetapkan env ini saat aplikasi berjalan dari runtime portabel.
# Nilainya adalah folder backend yang dibundel bersama installer.
PORTABLE_BUNDLE = os.environ.get("RAILWAY_BUNDLE_DIR", "").strip()


def is_frozen() -> bool:
    """True bila berjalan dari PyInstaller atau runtime portabel Electron."""
    if PORTABLE_BUNDLE:
        return True
    return bool(getattr(sys, "frozen", False)) or bool(
        getattr(sys, "_MEIPASS", None)
    )


def bundle_dir() -> Path:
    """Folder resource read-only."""
    if PORTABLE_BUNDLE:
        return Path(PORTABLE_BUNDLE)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent.parent


def user_data_dir() -> Path:
    """Folder data writable untuk hasil deteksi dan konfigurasi."""
    if os.name == "nt":
        basis = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
        return basis / APP_NAME
    basis = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return basis / DATA_FOLDER


FROZEN = is_frozen()
BUNDLE_DIR = bundle_dir()
DATA_DIR = user_data_dir()


def resource(*parts: str) -> Path:
    """Cari file di bundle, lalu di folder proyek saat development."""
    bundled = BUNDLE_DIR.joinpath(*parts)
    if bundled.exists():
        return bundled
    lokal = Path(__file__).resolve().parent.parent.joinpath(*parts)
    return lokal if lokal.exists() else bundled


def ensure_dirs() -> None:
    """Buat folder data sebelum modul lain membuka database."""
    for folder in (DATA_DIR, DATA_DIR / "events", DATA_DIR / "recordings"):
        folder.mkdir(parents=True, exist_ok=True)


def first_run_seed() -> None:
    """Salin konfigurasi bawaan sekali saat aplikasi pertama dijalankan."""
    if not FROZEN:
        return
    for nama in ("zones.json", "settings.json", "camera_source.json"):
        target = DATA_DIR / nama
        if target.exists():
            continue
        sumber = resource(nama)
        if sumber.exists():
            target.write_bytes(sumber.read_bytes())
