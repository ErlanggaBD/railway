"""Ambil 7 screenshot UI saat demo live berjalan.

Script ini memakai Playwright dengan Chromium dan demo di
`report/demo/jalankan_demo.py`. Jalankan dengan Python sistem yang punya
modul playwright:

    python3 tools/capture_wa_screenshots.py

Hasil disimpan di `report/screenshot/`. Semua identitas memakai nilai contoh
dari demo, bukan ID kamera/lokasi asli.
"""

from __future__ import annotations

import argparse
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "report" / "screenshot"
LOG = ROOT / "report" / "bukti" / "08_sesi_demo_screenshot.txt"
PY_VENV = ROOT / ".venv" / "bin" / "python"


def port_bebas() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as soket:
        soket.bind(("127.0.0.1", 0))
        return int(soket.getsockname()[1])


def tunggu_ui(url: str, timeout: float) -> None:
    batas = time.monotonic() + timeout
    while time.monotonic() < batas:
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=0.5) as respons:
                if respons.status == 200:
                    return
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(0.1)
    raise RuntimeError(f"UI tidak siap: {url}")


def main() -> int:  # pragma: no cover - dipakai lewat CLI
    parser = argparse.ArgumentParser(description="Tangkap screenshot UI untuk WA")
    parser.add_argument("--port", type=int, default=0, help="Port UI; 0 = pilih otomatis")
    args = parser.parse_args()
    port = args.port or port_bebas()
    url = f"http://127.0.0.1:{port}"

    OUT.mkdir(parents=True, exist_ok=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)

    proses = subprocess.Popen(
        [str(PY_VENV), "report/demo/jalankan_demo.py", "--port", str(port)],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    keluaran: list[str] = []
    try:
        tunggu_ui(url, timeout=12.0)

        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            halaman = browser.new_page(viewport={"width": 1440, "height": 900})
            halaman.goto(url, wait_until="domcontentloaded")
            halaman.wait_for_selector("#hardwareBadge", timeout=10_000)

            def ambil(nama: str) -> None:
                tujuan = OUT / nama
                halaman.screenshot(path=str(tujuan), full_page=False)
                print(f"SCREENSHOT: report/screenshot/{nama}", flush=True)

            # 1. Badge Simulasi sebelum demo mengubah mode.
            ambil("01_badge_simulasi.png")

            # 2. Panel Serial saat status Terhubung.
            halaman.wait_for_function(
                "document.querySelector('#hardwareBadge')?.textContent.trim() === 'Terhubung'",
                timeout=10_000,
            )
            halaman.locator('button.nav-item[data-page="settings"]').click()
            halaman.wait_for_selector("#hwStatus", timeout=5_000)
            ambil("02_panel_serial_terhubung.png")

            # 3. Palang tertutup dari STATE simulator.
            halaman.locator('button.nav-item[data-page="monitoring"]').click()
            halaman.wait_for_function(
                "document.querySelector('#stPalang')?.textContent.trim() === 'TERTUTUP'",
                timeout=10_000,
            )
            ambil("03_palang_tertutup.png")

            # 4. Alarm ON dari emergency IO36 simulator.
            halaman.wait_for_function(
                "document.querySelector('#stSirine')?.textContent.trim() === 'AKTIF'",
                timeout=12_000,
            )
            ambil("04_alarm_emergency.png")

            # 5. Event History dengan Sumber = Hardware dan semua tipe.
            halaman.locator('button.nav-item[data-page="events"]').click()
            halaman.select_option("#eventSumber", "hardware")
            halaman.select_option("#eventTipe", "")
            halaman.locator("#eventRefresh").click()
            halaman.wait_for_function(
                "document.querySelectorAll('#eventRows tr').length > 0",
                timeout=10_000,
            )
            ambil("05_event_history_hardware.png")

            # 7. Sumber kamera bertopeng, diambil sebelum status akhir.
            halaman.locator('button.nav-item[data-page="settings"]').click()
            halaman.wait_for_function(
                "document.querySelector('#setSourceInfo')?.textContent.includes('***:***@')",
                timeout=10_000,
            )
            ambil("07_sumber_kamera_topeng.png")

            # 6. Badge Terputus setelah simulator dimatikan.
            halaman.locator('button.nav-item[data-page="monitoring"]').click()
            halaman.wait_for_function(
                "document.querySelector('#hardwareBadge')?.textContent.trim() === 'Terputus'",
                timeout=12_000,
            )
            ambil("06_badge_terputus.png")

            browser.close()
    except Exception as exc:
        print(f"GAGAL: {type(exc).__name__}: {exc}", flush=True)
        status = 1
    else:
        status = 0
    finally:
        if proses.poll() is None:
            proses.terminate()
        try:
            keluaran = proses.communicate(timeout=10)[0].splitlines()
        except subprocess.TimeoutExpired:
            proses.kill()
            keluaran = proses.communicate()[0].splitlines()

    isi = "\n".join(
        [
            "# Tangkap screenshot UI",
            "label: tampilan UI",
            f"waktu: {time.strftime('%Y-%m-%dT%H:%M:%S%z')}",
            f"perintah: python3 tools/capture_wa_screenshots.py --port {port}",
            f"exit_code: {status}",
            f"status: {'LULUS' if status == 0 else 'GAGAL'}",
            "catatan: screenshot UI dari demo simulator. Tidak ada uji hardware fisik.",
            "",
            "--- STDOUT / STDERR ---",
            "\n".join(keluaran).rstrip() or "(kosong)",
            "",
        ]
    )
    LOG.write_text(isi, encoding="utf-8")

    if status == 0:
        print("SCREENSHOT UI SELESAI: report/screenshot/", flush=True)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
