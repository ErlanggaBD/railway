"""Link serial PC <-> ESP32 dengan mode simulasi.

Status hanya tiga nilai: ``Terhubung``, ``Terputus``, ``Simulasi``.
Semua parameter hardware dibaca dari ``settings.json``.
"""

from __future__ import annotations

import copy
import json
import logging
import math
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping

from .config import ROOT as APP_ROOT
from .protocol import (
    Message,
    ProtocolError,
    ProtocolFormat,
    decode,
    encode,
    format_from_mapping,
)

__all__ = ["SerialLink", "list_ports", "load_settings", "validate_settings"]

ROOT = APP_ROOT
SETTINGS_FILE = ROOT / "settings.json"

LOG = logging.getLogger(__name__)

MODES = {"simulasi", "nyata"}
FAIL_MODES = {"alarm_on", "alarm_off"}
PARITY_NAMES = {"N", "E", "O", "M", "S"}
STOPBIT_NAMES = {"1", "2"}

MessageCallback = Callable[[Message], None]
StatusCallback = Callable[[str], None]
EventCallback = Callable[[dict[str, Any]], None]


class _HeartbeatTimeout(RuntimeError):
    """Heartbeat ESP32 tidak datang dalam batas waktu."""


def _number(value: Any, label: str) -> float:
    try:
        hasil = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} bukan angka") from exc
    if not math.isfinite(hasil):
        raise ValueError(f"{label} bukan angka terhingga")
    return hasil


def _validate_settings(data: Mapping[str, Any]) -> None:
    for key in ("hardware", "serial", "protocol", "heartbeat", "modules", "pins", "delays"):
        if not isinstance(data.get(key), dict):
            raise ValueError(f"settings.json bagian '{key}' harus berupa objek")

    hardware = data["hardware"]
    mode = str(hardware.get("mode", "")).strip().lower()
    if mode not in MODES:
        raise ValueError("hardware.mode harus 'simulasi' atau 'nyata'")
    hardware["mode"] = mode
    fail_mode = str(hardware.get("fail_mode", "")).strip().lower()
    if fail_mode not in FAIL_MODES:
        raise ValueError("hardware.fail_mode harus 'alarm_on' atau 'alarm_off'")
    hardware["fail_mode"] = fail_mode
    labels = hardware.get("status_labels")
    if not isinstance(labels, dict):
        raise ValueError("hardware.status_labels harus berupa objek")
    for key in ("connected", "disconnected", "simulation"):
        if not str(labels.get(key, "")).strip():
            raise ValueError(f"hardware.status_labels.{key} tidak boleh kosong")

    serial_cfg = data["serial"]
    if str(serial_cfg.get("parity", "")).upper() not in PARITY_NAMES:
        raise ValueError("serial.parity harus N, E, O, M, atau S")
    if str(serial_cfg.get("stopbits", "")) not in STOPBIT_NAMES:
        raise ValueError("serial.stopbits harus 1 atau 2")
    if not 5 <= int(serial_cfg.get("bytesize", 0)) <= 8:
        raise ValueError("serial.bytesize harus 5, 6, 7, atau 8")
    if _number(serial_cfg.get("read_timeout"), "serial.read_timeout") <= 0:
        raise ValueError("serial.read_timeout harus lebih besar dari 0")
    if _number(serial_cfg.get("write_timeout"), "serial.write_timeout") <= 0:
        raise ValueError("serial.write_timeout harus lebih besar dari 0")

    format_from_mapping(data["protocol"])

    heartbeat = data["heartbeat"]
    if _number(heartbeat.get("interval"), "heartbeat.interval") <= 0:
        raise ValueError("heartbeat.interval harus lebih besar dari 0")
    if _number(heartbeat.get("timeout"), "heartbeat.timeout") <= 0:
        raise ValueError("heartbeat.timeout harus lebih besar dari 0")

    reconnect = serial_cfg.get("reconnect")
    if not isinstance(reconnect, dict):
        raise ValueError("serial.reconnect harus berupa objek")
    if _number(reconnect.get("initial_delay"), "serial.reconnect.initial_delay") <= 0:
        raise ValueError("serial.reconnect.initial_delay harus lebih besar dari 0")
    if _number(reconnect.get("max_delay"), "serial.reconnect.max_delay") <= 0:
        raise ValueError("serial.reconnect.max_delay harus lebih besar dari 0")
    if _number(reconnect.get("multiplier"), "serial.reconnect.multiplier") < 1:
        raise ValueError("serial.reconnect.multiplier harus minimal 1")

    delays = data["delays"]
    for key in ("alarm_on", "alarm_off", "lora_retry", "mp3_retrigger"):
        if _number(delays.get(key), f"delays.{key}") < 0:
            raise ValueError(f"delays.{key} tidak boleh negatif")


def validate_settings(data: Mapping[str, Any]) -> None:
    """Validasi settings.json tanpa membaca file."""
    _validate_settings(data)


def load_settings(path: str | Path | None = None) -> dict[str, Any]:
    """Baca dan validasi settings.json."""
    target = Path(path) if path is not None else SETTINGS_FILE
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"settings.json tidak ditemukan: {target}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"settings.json rusak: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("settings.json harus berupa objek")
    _validate_settings(data)
    return data


def _import_serial() -> Any:
    try:
        import serial
    except ImportError as exc:
        raise RuntimeError(
            "pyserial belum terpasang. Jalankan: pip install -r requirements.txt"
        ) from exc
    return serial


def list_ports() -> list[dict[str, Any]]:
    """Daftar port serial yang tersedia, untuk memilih serial.port."""
    _import_serial()
    from serial.tools import list_ports as port_tools

    hasil: list[dict[str, Any]] = []
    for info in port_tools.comports():
        hasil.append(
            {
                "device": info.device,
                "vid": info.vid,
                "pid": info.pid,
                "serial_number": info.serial_number,
                "manufacturer": info.manufacturer,
                "product": info.product,
            }
        )
    return hasil


def _sekarang() -> str:
    return datetime.now().isoformat(timespec="seconds")


class SerialLink:
    """Koneksi serial dengan pembaca thread, write lock, dan heartbeat."""

    def __init__(
        self,
        settings: Mapping[str, Any] | None = None,
        *,
        settings_path: str | Path | None = None,
        on_message: MessageCallback | None = None,
        on_status: StatusCallback | None = None,
        on_event: EventCallback | None = None,
    ) -> None:
        data = copy.deepcopy(
            load_settings(settings_path) if settings is None else settings
        )
        _validate_settings(data)
        self.settings = data

        hardware = data["hardware"]
        self.mode: str = hardware["mode"]
        self.fail_mode: str = hardware["fail_mode"]
        self.labels: dict[str, str] = dict(hardware["status_labels"])
        self.fmt: ProtocolFormat = format_from_mapping(data["protocol"])

        self.on_message = on_message
        self.on_status = on_status
        self.on_event = on_event

        self._status = self.labels["simulation" if self.mode == "simulasi" else "disconnected"]
        self._serial: Any = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._write_lock = threading.Lock()
        self._state_lock = threading.RLock()
        self._seq = 0
        self._last_rx = 0.0
        self._last_tx = 0.0
        self._backoff = _number(
            data["serial"]["reconnect"]["initial_delay"], "reconnect.initial_delay"
        )
        self._pending: dict[str, dict[str, Any]] = {}

    @property
    def status(self) -> str:
        return self._status

    @property
    def port(self) -> str:
        return str(self.settings["serial"].get("port", "")).strip()

    @property
    def is_connected(self) -> bool:
        if self._status != self.labels["connected"]:
            return False
        return self._serial is not None and bool(getattr(self._serial, "is_open", False))

    def start(self) -> None:
        """Mulai link. Mode simulasi langsung memakai label Simulasi."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        if self.mode == "simulasi":
            self._set_status(self.labels["simulation"])
            self._emit(self.on_status, self._status)
            return
        self._thread = threading.Thread(
            target=self._run, name="serial-link", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        """Hentikan thread dan tutup port."""
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2)
        self._thread = None
        self._close_port()
        label = "simulation" if self.mode == "simulasi" else "disconnected"
        self._set_status(self.labels[label])

    def send(self, msg_type: str, fields: Mapping[str, Any] | None = None) -> bool:
        """Kirim frame. Return False bila port tidak terbuka."""
        frame = encode(msg_type, fields, fmt=self.fmt) + self.fmt.line_terminator
        with self._write_lock:
            if self._serial is None or not getattr(self._serial, "is_open", False):
                return False
            self._serial.write(frame.encode("ascii"))
            self._serial.flush()
        with self._state_lock:
            self._last_tx = time.monotonic()
        return True

    def request(
        self,
        cmd: str,
        fields: Mapping[str, Any] | None = None,
        *,
        wait_timeout: float | None = None,
    ) -> Message | None:
        """Kirim CMD dan tunggu ACK dengan seq yang sama."""
        seq = self._next_seq()
        isi = {
            key: value
            for key, value in (fields or {}).items()
            if key not in {"cmd", "seq"}
        }
        isi["cmd"] = cmd
        isi["seq"] = seq

        gate = threading.Event()
        with self._state_lock:
            self._pending[seq] = {"event": gate, "message": None}
        if not self.send("CMD", isi):
            with self._state_lock:
                self._pending.pop(seq, None)
            return None

        batas = (
            _number(wait_timeout, "wait_timeout")
            if wait_timeout is not None
            else _number(self.settings["heartbeat"]["timeout"], "heartbeat.timeout")
        )
        if not gate.wait(batas):
            with self._state_lock:
                self._pending.pop(seq, None)
            return None
        with self._state_lock:
            entry = self._pending.pop(seq, None)
        return None if entry is None else entry["message"]

    def inject(self, msg_type: str, fields: Mapping[str, Any] | None = None) -> Message:
        """Masukkan frame simulasi lewat encode/decode, tanpa port serial."""
        frame = encode(msg_type, fields, fmt=self.fmt)
        pesan = decode(frame, fmt=self.fmt)
        with self._state_lock:
            self._last_rx = time.monotonic()
        self._resolve_pending(pesan)
        self._emit(self.on_message, pesan)
        return pesan

    def _emit(self, callback: Callable[..., None] | None, *args: Any) -> None:
        if callback is None:
            return
        try:
            callback(*args)
        except Exception:
            LOG.exception("callback serial_link gagal")

    def _event(self, event_type: str, **extra: Any) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "source": "hardware",
            "type": event_type,
            "at": _sekarang(),
            **extra,
        }
        self._emit(self.on_event, payload)
        return payload

    def _set_status(self, label: str) -> None:
        with self._state_lock:
            berubah = label != self._status
            self._status = label
        if berubah:
            self._emit(self.on_status, label)

    def _next_seq(self) -> str:
        with self._state_lock:
            self._seq = (self._seq + 1) % 1_000_000
            return str(self._seq)

    def _resolve_pending(self, pesan: Message) -> None:
        if pesan.type != "ACK":
            return
        seq = pesan.fields.get("seq")
        if not seq:
            return
        with self._state_lock:
            entry = self._pending.get(seq)
            if entry is None:
                return
            entry["message"] = pesan
            entry["event"].set()

    def _open_port(self) -> None:
        modul = _import_serial()
        if not self.port:
            raise ValueError(
                "serial.port kosong. Isi di settings.json atau panggil list_ports()."
            )
        serial_cfg = self.settings["serial"]
        parity = {
            "N": modul.PARITY_NONE,
            "E": modul.PARITY_EVEN,
            "O": modul.PARITY_ODD,
            "M": modul.PARITY_MARK,
            "S": modul.PARITY_SPACE,
        }[str(serial_cfg["parity"]).upper()]
        stopbits = {
            "1": modul.STOPBITS_ONE,
            "2": modul.STOPBITS_TWO,
        }[str(serial_cfg["stopbits"])]
        self._serial = modul.Serial(
            port=self.port,
            baudrate=int(serial_cfg["baudrate"]),
            bytesize=int(serial_cfg["bytesize"]),
            parity=parity,
            stopbits=stopbits,
            timeout=_number(serial_cfg["read_timeout"], "serial.read_timeout"),
            write_timeout=_number(serial_cfg["write_timeout"], "serial.write_timeout"),
        )

    def _close_port(self) -> None:
        port = self._serial
        self._serial = None
        if port is None:
            return
        try:
            if getattr(port, "is_open", False):
                port.close()
        except Exception:
            LOG.debug("gagal menutup port serial", exc_info=True)

    def _run(self) -> None:
        reconnect = self.settings["serial"]["reconnect"]
        while not self._stop.is_set():
            try:
                if self._serial is None or not getattr(self._serial, "is_open", False):
                    self._open_port()
                    with self._state_lock:
                        self._last_rx = time.monotonic()
                        self._last_tx = 0.0
                    self._backoff = _number(
                        reconnect["initial_delay"], "reconnect.initial_delay"
                    )
                    self._set_status(self.labels["connected"])
                    self._event("link_connected", port=self.port)
                self._service()
            except _HeartbeatTimeout:
                self._close_port()
                if self._status != self.labels["disconnected"]:
                    self._set_status(self.labels["disconnected"])
                if not self._reconnect(reconnect):
                    break
            except Exception as exc:
                self._close_port()
                if self._status != self.labels["disconnected"]:
                    self._set_status(self.labels["disconnected"])
                    self._event("link_disconnected", reason=str(exc))
                if not self._reconnect(reconnect):
                    break

    def _reconnect(self, reconnect: Mapping[str, Any]) -> bool:
        """Tunda reconnect. Return False bila reconnect dimatikan."""
        if not bool(reconnect.get("enabled", True)):
            return False
        maksimum = _number(reconnect["max_delay"], "reconnect.max_delay")
        tunda = min(self._backoff, maksimum)
        self._backoff = min(
            tunda * _number(reconnect["multiplier"], "reconnect.multiplier"),
            maksimum,
        )
        self._stop.wait(tunda)
        return True

    def _service(self) -> None:
        heartbeat = self.settings["heartbeat"]
        interval = _number(heartbeat["interval"], "heartbeat.interval")
        timeout = _number(heartbeat["timeout"], "heartbeat.timeout")
        sekarang = time.monotonic()

        if sekarang - self._last_tx >= interval:
            tipe = "PING" if bool(heartbeat.get("send_ping", True)) else "HEART"
            if not self.send(tipe, {"seq": self._next_seq()}):
                raise ConnectionError("gagal kirim heartbeat")

        if self._last_rx and sekarang - self._last_rx > timeout:
            self._on_heartbeat_timeout()
            raise _HeartbeatTimeout("heartbeat ESP32 timeout")

        raw = self._serial.readline()
        if not raw:
            return
        try:
            pesan = decode(raw, fmt=self.fmt)
        except ProtocolError as exc:
            batas = int(self.settings["protocol"]["max_line_length"])
            kasar = bytes(raw).decode("ascii", errors="replace")[:batas]
            self._event("frame_error", reason=str(exc), raw=kasar)
            return
        with self._state_lock:
            self._last_rx = time.monotonic()
        self._resolve_pending(pesan)
        self._emit(self.on_message, pesan)

    def _on_heartbeat_timeout(self) -> None:
        """Tahap 1 hanya mengeluarkan event; eksekusi alarm ada di Tahap 3."""
        self._event(
            "heartbeat_timeout",
            fail_mode=self.fail_mode,
            message="Heartbeat ESP32 timeout",
        )
        self._event(
            "alarm_command",
            command=self.fail_mode,
            reason="heartbeat_timeout",
        )
