"""Simulator ESP32 lewat PTY untuk uji PC tanpa hardware fisik.

Contoh:

    python tools/serial_simulator.py

Simulator mencetak nama port, misalnya ``/dev/pts/3``. Isi nilai itu ke
``serial.port`` di settings.json lalu jalankan aplikasi dalam mode ``nyata``.
Semua frame masih lewat ``app/protocol.py``.
"""

from __future__ import annotations

import argparse
import os
import pty
import select
import sys
import termios
import threading
import time
import tty
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.protocol import ProtocolError, decode, encode, format_from_mapping  # noqa: E402
from app.serial_link import load_settings  # noqa: E402

__all__ = ["SimulatedEsp32"]


class SimulatedEsp32:
    """ESP32 palsu yang menjawab PING/CMD dan mengirim STATE/HEART."""

    def __init__(
        self,
        settings: Mapping[str, Any] | None = None,
        *,
        settings_path: str | None = None,
    ) -> None:
        data = (
            load_settings(settings_path)
            if settings is None
            else dict(settings)
        )
        self.fmt = format_from_mapping(data["protocol"])
        self.state_interval = max(
            0.05, float(data.get("hardware", {}).get("state_interval_ms", 500)) / 1000.0
        )
        self.heartbeat_interval = max(0.05, float(data["heartbeat"]["interval"]))
        self.alarm = False
        self.palang = False
        self.emergency = False
        self.responsive = True
        self.seq = 0

        self._master, slave = pty.openpty()
        self._slave_path = os.ttyname(slave)
        try:
            tty.setraw(slave)
            atribut = termios.tcgetattr(slave)
            atribut[0] &= ~termios.IGNBRK
            atribut[1] &= ~(termios.ECHO | termios.ICANON | termios.ISIG)
            termios.tcsetattr(slave, termios.TCSANOW, atribut)
        finally:
            os.close(slave)

        self._buffer = ""
        self._stop = threading.Event()
        self._last_state = 0.0
        self._last_heart = 0.0
        self._thread = threading.Thread(
            target=self._run, name="serial-simulator", daemon=True
        )
        self._thread.start()

    @property
    def port(self) -> str:
        return self._slave_path

    def set_palang(self, tertutup: bool) -> None:
        self.palang = bool(tertutup)
        self._kirim_state()

    def set_emergency(self, aktif: bool) -> None:
        self.emergency = bool(aktif)
        self._kirim_state()

    def set_responsive(self, aktif: bool) -> None:
        """Matikan balasan tanpa menutup port, untuk uji heartbeat timeout."""
        self.responsive = bool(aktif)

    def close(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2)
        try:
            os.close(self._master)
        except OSError:
            pass

    def __enter__(self) -> "SimulatedEsp32":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def _next_seq(self) -> str:
        self.seq = (self.seq + 1) % 1_000_000
        return str(self.seq)

    def _tulis(self, frame: str) -> None:
        if not self.responsive:
            return
        try:
            os.write(self._master, (frame + self.fmt.line_terminator).encode("ascii"))
        except OSError:
            pass

    def _kirim(self, tipe: str, fields: dict[str, Any]) -> None:
        self._tulis(encode(tipe, fields, fmt=self.fmt))

    def _kirim_state(self) -> None:
        self._kirim(
            "STATE",
            {
                "palang": 1 if self.palang else 0,
                "alarm": 1 if self.alarm else 0,
                "emergency": 1 if self.emergency else 0,
                "seq": self._next_seq(),
            },
        )
        self._last_state = time.monotonic()

    def _kirim_heart(self) -> None:
        self._kirim("HEART", {"seq": self._next_seq()})
        self._last_heart = time.monotonic()

    def _balas_ping(self, fields: dict[str, str]) -> None:
        seq = fields.get("seq") or self._next_seq()
        self._kirim("PONG", {"seq": seq})

    def _proses_cmd(self, fields: dict[str, str]) -> None:
        cmd = str(fields.get("cmd", "")).upper()
        seq = fields.get("seq") or self._next_seq()
        nilai = fields.get("value", "")

        if cmd == "SET_ALARM":
            self.alarm = str(nilai) in {"1", "true", "ON", "on"}
            status = "OK"
        elif cmd.startswith("LORA_"):
            status = "OK"
            self._kirim(
                "MODULE",
                {
                    "module": "lora",
                    "status": "READY",
                    "detail": f"{cmd}:{nilai}"[:32],
                },
            )
        elif cmd.startswith("MP3_"):
            status = "OK"
            self._kirim(
                "MODULE",
                {
                    "module": "mp3",
                    "status": "READY",
                    "detail": f"{cmd}:{nilai}"[:32],
                },
            )
        else:
            status = "ERR"

        self._kirim("ACK", {"cmd": cmd, "status": status, "seq": seq})

    def _proses_baris(self, baris: str) -> None:
        try:
            pesan = decode(baris, fmt=self.fmt)
        except ProtocolError:
            return
        if pesan.type == "PING":
            self._balas_ping(pesan.fields)
        elif pesan.type == "CMD":
            self._proses_cmd(pesan.fields)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                siap, _, _ = select.select([self._master], [], [], 0.05)
            except (OSError, ValueError):
                break
            if siap:
                try:
                    data = os.read(self._master, 4096)
                except OSError:
                    data = b""
                if data:
                    self._buffer += data.decode("ascii", errors="replace")
                    while "\n" in self._buffer:
                        baris, self._buffer = self._buffer.split("\n", 1)
                        self._proses_baris(baris.strip())
                elif self._buffer:
                    self._proses_baris(self._buffer.strip())
                    self._buffer = ""

            sekarang = time.monotonic()
            if sekarang - self._last_state >= self.state_interval:
                self._kirim_state()
            if sekarang - self._last_heart >= self.heartbeat_interval:
                self._kirim_heart()


def main() -> int:
    parser = argparse.ArgumentParser(description="Simulator ESP32 via PTY")
    parser.add_argument(
        "--settings",
        default=None,
        help="Path settings.json. Default: settings.json di root proyek.",
    )
    parser.add_argument(
        "--palang",
        action="store_true",
        help="Mulai dengan palang TERTUTUP.",
    )
    args = parser.parse_args()

    settings = load_settings(args.settings) if args.settings else load_settings()
    simulator = SimulatedEsp32(settings)
    simulator.palang = args.palang
    print(simulator.port, flush=True)
    print("Simulator aktif. Tekan Ctrl+C untuk berhenti.", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        simulator.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
