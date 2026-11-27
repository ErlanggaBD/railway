"""Uji akhir Tahap 1-6 tanpa perangkat hardware fisik."""

from __future__ import annotations

import copy
import json
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import api, hardware as hwmod  # noqa: E402
from app.api import (  # noqa: E402
    api_gate,
    api_hardware,
    api_hardware_test,
    api_ports,
    api_settings,
)
from app.detector import DetectionService  # noqa: E402
from app.event_store import EventStore  # noqa: E402
from app.hardware import HardwareController  # noqa: E402
from app.protocol import crc16_ccitt, encode  # noqa: E402
from app.serial_link import validate_settings  # noqa: E402
from tools.serial_simulator import SimulatedEsp32  # noqa: E402


def tunggu(predikat, timeout: float = 4.0, pesan: str = "kondisi") -> None:
    batas = time.monotonic() + timeout
    while time.monotonic() < batas:
        if predikat():
            return
        time.sleep(0.02)
    raise AssertionError(f"Timeout: {pesan}")


def jalankan() -> None:
    settings = json.loads((ROOT / "settings.json").read_text(encoding="utf-8"))
    validate_settings(settings)
    assert settings["hardware"]["mode"] == "simulasi"
    assert settings["hardware"]["fail_mode"] == "alarm_off"
    assert set(settings["hardware"]["status_labels"].values()) == {
        "Terhubung",
        "Terputus",
        "Simulasi",
    }
    assert crc16_ccitt(b"123456789") == 0x29B1
    assert (
        encode("STATE", {"palang": 1, "alarm": 0, "seq": 7})
        == "STATE|palang=1;alarm=0;seq=7*A6B7"
    )
    assert settings["pins"]["esp32"]["uart1_lora"] == {
        "tx": 17,
        "rx": 16,
        "_asumsi": settings["pins"]["esp32"]["uart1_lora"]["_asumsi"],
    }

    with tempfile.TemporaryDirectory() as folder:
        dasar = Path(folder)
        store = EventStore(dasar / "test.db")
        service = DetectionService(store)
        simulasi_hw = service.hardware
        api.service = service

        # Mode simulasi: perilaku lama tidak berubah.
        assert service.hardware.status == "Simulasi"
        assert service.set_gate(True) is True
        assert service._alarm_logis(1) is True
        assert service._alarm_logis(0) is False
        service.set_gate(False)
        assert api_gate.__globals__["service"].get_gate()["sumber"] == "simulasi"

        # Event hardware terpisah; statistik kendaraan tidak berubah.
        sekarang = datetime.now().isoformat(timespec="seconds")
        store.insert_event(sekarang, 9, "Mobil", "CRITICAL", 0.9, "TERTUTUP", 1)
        store.insert_hardware_event(
            {"type": "link_connected", "message": "ESP32 terhubung"}
        )
        stat = store.get_stats("hari_ini")["kpi"]
        assert stat["Total"]["value"] == 1
        assert stat["Pelanggaran"]["value"] == 1
        gabungan = store.get_all_events(limit=20)
        assert {row["sumber"] for row in gabungan} == {"kendaraan", "hardware"}

        # Mode nyata lewat simulator PTY.
        nyata = copy.deepcopy(settings)
        nyata["hardware"]["mode"] = "nyata"
        nyata["serial"]["reconnect"]["enabled"] = False
        nyata["heartbeat"]["interval"] = 0.2
        nyata["heartbeat"]["timeout"] = 1.0
        nyata["delays"]["alarm_on"] = 0.0
        nyata["delays"]["alarm_off"] = 0.0

        simulator = SimulatedEsp32(nyata)
        try:
            nyata["serial"]["port"] = simulator.port
            hwmod.SETTINGS_FILE = dasar / "settings.json"
            controller = HardwareController(store, settings=nyata)
            controller.start()
            tunggu(lambda: controller.status == "Terhubung", pesan="STATUS Terhubung")

            simulator.set_palang(True)
            tunggu(
                lambda: controller.palang_tertutup is True,
                pesan="palang hardware TERTUTUP",
            )

            service.hardware = controller
            deteksi = [
                {
                    "zone": "critical",
                    "label": "Mobil",
                    "confidence": 0.9,
                    "track_id": 3,
                    "x1": 0,
                    "y1": 0,
                    "x2": 1,
                    "y2": 1,
                }
            ]
            gambar = np.zeros((20, 20, 3), dtype=np.uint8)
            service._perbarui_state(deteksi, 1, gambar)
            assert service.state["alarm"]["aktif"] is True
            assert service.state["alarm"]["sirine"] is False
            assert service.state["komunikasi"] == "Terhubung"

            controller.tick()
            tunggu(
                lambda: controller.alarm_ack is True,
                pesan="ACK alarm dari simulator",
            )
            service._perbarui_state(deteksi, 1, gambar)
            assert service.state["alarm"]["sirine"] is True

            tipe = [row["tipe"] for row in store.get_hardware_events(limit=100)]
            assert "alarm_command_sent" in tipe
            assert "alarm_command" in tipe
            assert "palang_change" in tipe

            gate = api_gate.__globals__["service"].get_gate()
            assert gate["palang"] == "TERTUTUP"
            assert gate["sumber"] == "hardware"

            # Heartbeat putus: status jujur dan fail_mode tercatat.
            simulator.set_responsive(False)
            tunggu(
                lambda: controller.status == "Terputus",
                pesan="STATUS Terputus setelah heartbeat timeout",
            )
            tunggu(
                lambda: controller.override_fail_mode is True,
                pesan="fail_mode aktif saat heartbeat timeout",
            )
            assert controller.fail_mode == "alarm_off"
            assert controller.alarm_desired is False
            simulator.close()
            controller.stop()
        finally:
            simulator.close()

        # Endpoint hardware memakai status nyata, bukan "Terhubung" palsu.
        service.hardware = simulasi_hw
        api.service = service
        api.list_ports = lambda: [{"device": "/dev/ttyUSB0", "product": "ESP32"}]
        assert api_hardware()["status"] == "Simulasi"
        assert api_settings()["settings"]["hardware"]["mode"] == "simulasi"
        assert api_ports()["ports"][0]["device"] == "/dev/ttyUSB0"
        assert api_hardware_test()["terkirim"] is False

    print("UJI AKHIR LULUS")


if __name__ == "__main__":
    jalankan()
