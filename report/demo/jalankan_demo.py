"""Demo live 30-60 detik untuk bukti WA, tanpa hardware fisik.

Script ini menyalakan simulator ESP32 lewat PTY, menjalankan UI di port lokal,
lalu menggerakkan status: Simulasi -> Terhubung -> palang tertutup ->
emergency ON -> event hardware -> Terputus.

Semua perubahan tersimpan di folder sementara. File settings.json, railway.db,
camera_source.json, dan folder event/rekaman asli tidak disentuh.

Jalankan:

    .venv/bin/python report/demo/jalankan_demo.py
    .venv/bin/python report/demo/jalankan_demo.py --cepat --port 8765

Mode --cepat dipakai generator laporan untuk menghasilkan log. Untuk screenshot
WA, jalankan tanpa --cepat.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ["DETECTION_ENABLED"] = "0"

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import requests  # noqa: E402
import uvicorn  # noqa: E402

from app import api, config, hardware as hwmod  # noqa: E402
from app.detector import DetectionService  # noqa: E402
from app.event_store import EventStore  # noqa: E402
from app.serial_link import validate_settings  # noqa: E402
from tools.serial_simulator import SimulatedEsp32  # noqa: E402

MULAI = time.monotonic()
DUMMY_SOURCE = "rtsp://demo:sandi@contoh.local/stream"


def catat(teks: str) -> None:
    detik = int(time.monotonic() - MULAI)
    print(f"[{detik:02d}s] {teks}", flush=True)


def tunggu(predikat, timeout: float, pesan: str) -> None:
    batas = time.monotonic() + timeout
    while time.monotonic() < batas:
        if predikat():
            return
        time.sleep(0.02)
    raise RuntimeError(f"Timeout: {pesan}")


def jeda(label: str, normal: float, cepat: float, cepat_mode: bool) -> None:
    durasi = cepat if cepat_mode else normal
    catat(f"JENDELA SCREENSHOT: {label} ({durasi:.1f}s)")
    time.sleep(durasi)


def siap_ui(url: str) -> bool:
    try:
        return requests.get(f"{url}/api/health", timeout=0.5).ok
    except requests.RequestException:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Demo simulator ESP32 untuk bukti WA")
    parser.add_argument("--port", type=int, default=8000, help="Port UI lokal")
    parser.add_argument(
        "--cepat",
        action="store_true",
        help="Percepat jeda screenshot; tetap memakai simulator yang sama",
    )
    args = parser.parse_args()
    cepat = args.cepat
    url = f"http://127.0.0.1:{args.port}"

    # Identitas contoh supaya screenshot tidak membocorkan ID asli.
    config.CAMERA_ID = "CAM-DEMO"
    config.LOCATION_ID = "LOKASI-DEMO"
    config.LOCATION_NAME = "Lokasi Contoh"

    pengaturan = json.loads((ROOT / "settings.json").read_text(encoding="utf-8"))
    nyata = json.loads(json.dumps(pengaturan))
    nyata["hardware"]["mode"] = "nyata"
    nyata["hardware"]["state_interval_ms"] = 100
    nyata["serial"]["reconnect"]["enabled"] = False
    nyata["heartbeat"]["interval"] = 0.1
    nyata["heartbeat"]["timeout"] = 0.6
    nyata["delays"]["alarm_on"] = 0.0
    nyata["delays"]["alarm_off"] = 0.0

    simulator = SimulatedEsp32(nyata)
    nyata["serial"]["port"] = simulator.port
    validate_settings(nyata)

    folder_sementara = tempfile.TemporaryDirectory(prefix="cctv-wa-demo-", dir=ROOT)
    folder = folder_sementara.name
    server = None
    utas_server = None
    service = None
    try:
        dasar = Path(folder)
        settings_path = dasar / "settings.json"
        source_path = dasar / "camera_source.json"
        settings_path.write_text(
            json.dumps(pengaturan, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        # Semua tulisan settings dari UI selama demo masuk ke file sementara.
        hwmod.SETTINGS_FILE = settings_path
        config.SOURCE_FILE = source_path

        store = EventStore(dasar / "demo.db")
        service = DetectionService(store)
        api.store = store
        api.service = service

        server = uvicorn.Server(
            uvicorn.Config(
                api.app,
                host="127.0.0.1",
                port=args.port,
                log_level="error",
                access_log=False,
            )
        )
        utas_server = threading.Thread(
            target=server.run, name="wa-demo-ui", daemon=True
        )
        utas_server.start()
        try:
            tunggu(lambda: siap_ui(url), timeout=8.0, pesan="UI siap")
        except RuntimeError as exc:
            server.should_exit = True
            simulator.close()
            raise SystemExit(str(exc)) from exc

        # Sumber contoh sudah mengandung kredensial palsu. /api/config yang
        # menampilkan versi bertopeng; service tetap memakai sumber kosong.
        source_path.write_text(
            json.dumps(
                {
                    "source": DUMMY_SOURCE,
                    "label": "Kamera contoh (data palsu)",
                    "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

        catat(f"PORT SIMULATOR: {simulator.port}")
        catat(f"UI: {url}")
        catat("STATUS AWAL: Simulasi")
        jeda("badge Simulasi di header dan Monitoring", 4.0, 0.4, cepat)

        service.hardware.reconfigure(nyata)
        tunggu(
            lambda: service.hardware.status == "Terhubung",
            timeout=5.0,
            pesan="status Terhubung",
        )
        catat("MODE NYATA: Terhubung")
        jeda("panel Serial menampilkan mode nyata dan Terhubung", 6.0, 0.6, cepat)

        simulator.set_palang(True)
        tunggu(
            lambda: service.hardware.palang_tertutup is True,
            timeout=5.0,
            pesan="palang TERTUTUP",
        )
        catat("PALANG TERTUTUP (dari STATE simulator)")
        jeda("nilai palang TERTUTUP dan sumber hardware", 7.0, 0.6, cepat)

        simulator.set_emergency(True)
        tunggu(
            lambda: service.hardware.alarm_ack is True,
            timeout=6.0,
            pesan="ACK alarm",
        )
        wajib = {
            "emergency_change",
            "alarm_command_sent",
            "alarm_command",
            "module_update",
        }

        def ambil_tipe() -> set[str]:
            return {
                str(baris.get("tipe", ""))
                for baris in store.get_hardware_events(limit=200)
            }

        tunggu(
            lambda: wajib.issubset(ambil_tipe()),
            timeout=5.0,
            pesan="event emergency, alarm, dan modul",
        )
        catat("EMERGENCY ON (IO36 simulator, bukan Critical Zone asli)")
        catat("CEK EMERGENCY + MODUL LULUS: SET_ALARM, LORA_ALERT, MP3_PLAY")
        catat(f"EVENT MUNCUL: {', '.join(sorted(wajib))}")
        jeda("Event History dengan Sumber = Hardware", 8.0, 0.7, cepat)

        simulator.set_responsive(False)
        tunggu(
            lambda: service.hardware.status == "Terputus",
            timeout=5.0,
            pesan="status Terputus",
        )
        catat("SIMULATOR DITUTUP (balasan dimatikan): Terputus")
        jeda("badge Terputus dan fail_mode tercatat", 6.0, 0.5, cepat)

        catat("DEMO SELESAI: bukti simulator, bukan uji hardware fisik.")
    finally:
        if server is not None:
            server.should_exit = True
        if utas_server is not None:
            utas_server.join(timeout=3)
        if service is not None:
            service.stop()
        simulator.close()
        folder_sementara.cleanup()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
