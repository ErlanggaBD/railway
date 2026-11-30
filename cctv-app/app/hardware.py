"""Pengontrol hardware ESP32, LoRa, MP3, dan output alarm.

Mode simulasi tidak membuka port dan tidak mengubah perilaku deteksi.
Semua parameter berasal dari ``settings.json``.
"""

from __future__ import annotations

import copy
import json
import threading
import time
from typing import Any, Callable, Mapping

from .serial_link import (
    SETTINGS_FILE,
    SerialLink,
    load_settings,
    validate_settings,
)

__all__ = ["HardwareController"]

_TRUE = {"1", "true", "on", "ya", "aktif", "tertutup", "closed", "close"}
_FALSE = {"0", "false", "off", "tidak", "nonaktif", "terbuka", "open"}


def _parse_bool(value: Any) -> bool | None:
    teks = str(value).strip().lower()
    if teks in _TRUE:
        return True
    if teks in _FALSE:
        return False
    return None


def _deep_merge(target: dict[str, Any], patch: Mapping[str, Any]) -> dict[str, Any]:
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            _deep_merge(target[key], value)
        else:
            target[key] = value
    return target


class HardwareController:
    """Jembatan antara SerialLink, EventStore, dan DetectionService."""

    def __init__(
        self,
        store: Any,
        *,
        settings: Mapping[str, Any] | None = None,
        settings_path: str | None = None,
        on_status: Callable[[str], None] | None = None,
    ) -> None:
        self.store = store
        self.settings = copy.deepcopy(
            load_settings(settings_path) if settings is None else settings
        )
        validate_settings(self.settings)
        self.on_status = on_status
        self._lock = threading.RLock()

        self.mode = self.settings["hardware"]["mode"]
        self.fail_mode = self.settings["hardware"]["fail_mode"]
        self.status = self._label(
            "simulation" if self.mode == "simulasi" else "disconnected"
        )
        self.palang_tertutup = False
        self.emergency = False
        self.last_state: dict[str, str] = {}
        self.modules: dict[str, dict[str, str]] = {
            "lora": {"status": "Belum ada data"},
            "mp3": {"status": "Belum ada data"},
            "alarm": {"status": "Belum ada data"},
        }
        self.alarm_desired = False
        self.alarm_sent: bool | None = None
        self.alarm_ack = False
        self.alarm_due = 0.0
        self.alarm_reason = ""
        self.alarm_seq: str | None = None
        self.override_fail_mode = False
        self._cmd_seq = 0
        self.link = self._build_link()

    # ------------------------------------------------------------------
    # Konfigurasi dan status
    # ------------------------------------------------------------------
    def _label(self, key: str) -> str:
        return str(self.settings["hardware"]["status_labels"][key])

    def _build_link(self) -> SerialLink:
        return SerialLink(
            self.settings,
            on_message=self._on_message,
            on_status=self._on_status,
            on_event=self._on_event,
        )

    def start(self) -> None:
        self.link.start()
        self._emit_status()

    def stop(self) -> None:
        self.link.stop()
        self._emit_status()

    def get_settings(self) -> dict[str, Any]:
        return copy.deepcopy(self.settings)

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            alarm = {
                "aktif": self.alarm_desired,
                "terkirim": self.alarm_sent,
                "ack": self.alarm_ack,
                "alasan": self.alarm_reason,
            }
            return {
                "mode": self.mode,
                "status": self.status,
                "fail_mode": self.fail_mode,
                "port": self.settings["serial"].get("port", ""),
                "palang": "TERTUTUP" if self.palang_tertutup else "TERBUKA",
                "palang_sumber": "hardware" if self.mode == "nyata" else "simulasi",
                "emergency": self.emergency,
                "alarm": alarm,
                "modules": copy.deepcopy(self.modules),
                "state_terakhir": dict(self.last_state),
                "override_fail_mode": self.override_fail_mode,
            }

    def update_settings(self, patch: Mapping[str, Any]) -> dict[str, Any]:
        """Simpan patch ke settings.json lalu terapkan tanpa restart proses."""
        baru = _deep_merge(copy.deepcopy(self.settings), patch)
        validate_settings(baru)
        SETTINGS_FILE.write_text(
            json.dumps(baru, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        self.reconfigure(baru)
        return self.get_settings()

    def reconfigure(self, settings: Mapping[str, Any]) -> None:
        validate_settings(settings)
        self.link.stop()
        self.settings = copy.deepcopy(settings)
        self.mode = self.settings["hardware"]["mode"]
        self.fail_mode = self.settings["hardware"]["fail_mode"]
        self.status = self._label(
            "simulation" if self.mode == "simulasi" else "disconnected"
        )
        self.palang_tertutup = False
        self.emergency = False
        self.last_state = {}
        self.alarm_desired = False
        self.alarm_sent = None
        self.alarm_ack = False
        self.alarm_due = 0.0
        self.alarm_reason = ""
        self.alarm_seq = None
        self.override_fail_mode = False
        self.link = self._build_link()
        self.link.start()
        self._emit_status()

    def test_link(self) -> dict[str, Any]:
        """Kirim PING. Mode simulasi tidak pernah mengaku terhubung."""
        if self.mode == "simulasi":
            return {"status": self.status, "mode": self.mode, "terkirim": False}
        terkirim = self.link.send("PING", {"seq": self._next_seq()})
        return {"status": self.status, "mode": self.mode, "terkirim": terkirim}

    # ------------------------------------------------------------------
    # Kontrol alarm dan module
    # ------------------------------------------------------------------
    def set_alarm(self, aktif: bool, *, reason: str = "") -> bool:
        """Minta alarm ON/OFF. Return True bila perintah baru dibutuhkan."""
        if self.mode != "nyata":
            return False
        aktif = bool(aktif)
        with self._lock:
            if self.alarm_sent == aktif and not self.override_fail_mode:
                return False
            self.alarm_desired = aktif
            self.alarm_reason = str(reason)[:32]
            self.alarm_ack = False
            delay_key = "alarm_on" if aktif else "alarm_off"
            self.alarm_due = time.monotonic() + float(
                self.settings["delays"][delay_key]
            )
            return True

    def tick(self) -> None:
        """Kirim perintah yang sudah jatuh tempo. Dipanggil tiap loop deteksi."""
        if self.mode != "nyata" or not self.link.is_connected:
            return
        if time.monotonic() < self.alarm_due:
            return
        with self._lock:
            if self.alarm_sent == self.alarm_desired:
                return
            aktif = bool(self.alarm_desired)
            seq = self._next_seq()
            reason = self.alarm_reason or ("rule" if aktif else "clear")
            terkirim = self.link.send(
                "CMD",
                {
                    "cmd": "SET_ALARM",
                    "value": "1" if aktif else "0",
                    "seq": seq,
                    "reason": reason,
                },
            )
            if not terkirim:
                return
            self.alarm_sent = aktif
            self.alarm_seq = seq
            self.alarm_due = float("inf")
            self._tulis_event(
                "alarm_command_sent",
                "info",
                f"Perintah alarm {'ON' if aktif else 'OFF'} dikirim",
                {"seq": seq, "reason": reason},
            )
        self._kirim_modul(aktif)

    def _kirim_modul(self, aktif: bool) -> None:
        modul = self.settings["modules"]
        seq_lora = self._next_seq()
        seq_mp3 = self._next_seq()
        if modul["lora"].get("enabled"):
            self.link.send(
                "CMD",
                {
                    "cmd": "LORA_ALERT" if aktif else "LORA_CLEAR",
                    "value": modul["lora"]["target_id"],
                    "seq": seq_lora,
                    "retry": self.settings["delays"]["lora_retry"],
                },
            )
        if modul["mp3"].get("enabled"):
            self.link.send(
                "CMD",
                {
                    "cmd": "MP3_PLAY" if aktif else "MP3_STOP",
                    "value": modul["mp3"]["track_alarm"],
                    "seq": seq_mp3,
                    "gap": self.settings["delays"]["mp3_retrigger"],
                },
            )

    def _next_seq(self) -> str:
        with self._lock:
            self._cmd_seq = (self._cmd_seq + 1) % 1_000_000
            return str(self._cmd_seq)

    # ------------------------------------------------------------------
    # Callback SerialLink
    # ------------------------------------------------------------------
    def _emit_status(self) -> None:
        if self.on_status is None:
            return
        try:
            self.on_status(self.status)
        except Exception:
            pass

    def _tulis_event(
        self,
        tipe: str,
        level: str,
        pesan: str,
        detail: Any = "",
    ) -> None:
        try:
            self.store.insert_hardware_event(
                {
                    "type": tipe,
                    "level": level,
                    "message": pesan,
                    "detail": detail,
                    "mode": self.mode,
                    "fail_mode": self.fail_mode,
                    "port": self.settings["serial"].get("port", ""),
                }
            )
        except Exception:
            pass

    def _on_status(self, label: str) -> None:
        with self._lock:
            self.status = label
        self._emit_status()

    def _on_event(self, payload: dict[str, Any]) -> None:
        tipe = payload.get("type", "")
        if tipe == "heartbeat_timeout":
            self.override_fail_mode = True
            aktif = self.fail_mode == "alarm_on"
            self.set_alarm(aktif, reason="fail_mode")
        if tipe == "link_connected":
            self.override_fail_mode = False
        self._tulis_event(
            str(tipe),
            "warning" if tipe in {"heartbeat_timeout", "link_disconnected", "frame_error"} else "info",
            str(payload.get("message") or tipe),
            payload,
        )

    def _on_message(self, pesan: Any) -> None:
        tipe = pesan.type
        field = dict(pesan.fields)
        if tipe == "STATE":
            self._proses_state(field)
        elif tipe == "MODULE":
            nama = str(field.get("module", "unknown")).lower()
            with self._lock:
                self.modules[nama] = {
                    "status": str(field.get("status", "-")),
                    "detail": str(field.get("detail", "")),
                }
            self._tulis_event(
                "module_update",
                "info",
                f"Modul {nama}: {field.get('status', '-')}",
                field,
            )
        elif tipe == "ACK":
            status = str(field.get("status", "")).lower()
            cocok = (
                str(field.get("cmd", "")).upper() == "SET_ALARM"
                and (self.alarm_seq is None or str(field.get("seq", "")) == self.alarm_seq)
            )
            with self._lock:
                if cocok and status in {"ok", "1", "true", "sukses"}:
                    self.alarm_ack = True
                    self.alarm_sent = self.alarm_desired
                    self.alarm_due = 0.0
                    self.alarm_seq = None
                    self.override_fail_mode = False
                    diterima = True
                else:
                    diterima = False
            if diterima:
                self._tulis_event(
                    "alarm_command",
                    "info",
                    "Alarm diakui ESP32",
                    field,
                )

    def _proses_state(self, field: dict[str, str]) -> None:
        with self._lock:
            self.last_state = field
            palang = _parse_bool(field.get("palang", ""))
            if palang is not None and palang != self.palang_tertutup:
                self.palang_tertutup = palang
                self._tulis_event(
                    "palang_change",
                    "info",
                    "Palang " + ("TERTUTUP" if palang else "TERBUKA"),
                    field,
                )
            emergency = _parse_bool(field.get("emergency", "0"))
            if emergency is not None and emergency != self.emergency:
                self.emergency = emergency
                self._tulis_event(
                    "emergency_change",
                    "warning" if emergency else "info",
                    "Tombol emergency " + ("ditekan" if emergency else "dilepas"),
                    field,
                )
            self.modules["alarm"]["status"] = str(field.get("alarm", "-"))
        self._tulis_event("state_update", "info", "Status hardware diterima", field)
