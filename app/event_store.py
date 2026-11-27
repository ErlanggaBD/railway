"""Penyimpanan event SQLite dan pelacakan status tiap objek."""

from __future__ import annotations

import csv
import json
import sqlite3
import threading
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import cv2

from .config import DB_FILE, EVENT_DIR

KOLOM_EKSPOR = [
    "id",
    "waktu",
    "tracking_id",
    "jenis",
    "zona",
    "confidence",
    "durasi_detik",
    "status_palang",
    "crop_path",
    "clip_path",
    "violation_no",
]


class EventStore:
    """Satu koneksi SQLite dengan lock untuk thread deteksi dan API."""

    def __init__(self, path: Path = DB_FILE) -> None:
        EVENT_DIR.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    waktu TEXT NOT NULL,
                    tracking_id INTEGER,
                    jenis TEXT NOT NULL,
                    zona TEXT NOT NULL,
                    confidence REAL,
                    durasi_detik REAL DEFAULT 0,
                    status_palang TEXT DEFAULT 'TERBUKA',
                    crop_path TEXT,
                    clip_path TEXT,
                    violation_no INTEGER,
                    updated_at TEXT
                )
                """
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_events_waktu ON events(waktu)"
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS hardware_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    waktu TEXT NOT NULL,
                    sumber TEXT NOT NULL DEFAULT 'hardware',
                    tipe TEXT NOT NULL,
                    level TEXT NOT NULL DEFAULT 'info',
                    pesan TEXT NOT NULL DEFAULT '',
                    detail TEXT NOT NULL DEFAULT '',
                    mode TEXT NOT NULL DEFAULT '',
                    fail_mode TEXT NOT NULL DEFAULT '',
                    port TEXT NOT NULL DEFAULT '',
                    created_at TEXT
                )
                """
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_hw_waktu ON hardware_events(waktu)"
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_hw_tipe ON hardware_events(tipe)"
            )
            self.conn.commit()

    @staticmethod
    def _now() -> str:
        return datetime.now().isoformat(timespec="seconds")

    def insert_event(
        self,
        waktu: str,
        tracking_id: int | None,
        jenis: str,
        zona: str,
        confidence: float = 0.0,
        status_palang: str = "TERBUKA",
        violation_no: int | None = None,
    ) -> int:
        with self.lock:
            cursor = self.conn.execute(
                """
                INSERT INTO events
                (waktu, tracking_id, jenis, zona, confidence, status_palang,
                 violation_no, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    waktu,
                    tracking_id,
                    jenis,
                    zona,
                    confidence,
                    status_palang,
                    violation_no,
                    self._now(),
                ),
            )
            self.conn.commit()
            return int(cursor.lastrowid)

    def update_duration(self, event_id: int, durasi: float) -> None:
        with self.lock:
            self.conn.execute(
                "UPDATE events SET durasi_detik = ?, updated_at = ? WHERE id = ?",
                (round(max(0.0, durasi), 2), self._now(), event_id),
            )
            self.conn.commit()

    def update_paths(self, event_id: int, crop: str = "", clip: str = "") -> None:
        with self.lock:
            self.conn.execute(
                "UPDATE events SET crop_path = ?, clip_path = ? WHERE id = ?",
                (crop, clip, event_id),
            )
            self.conn.commit()

    def _rows(self, where: str = "", params: tuple = ()) -> list[dict[str, Any]]:
        sql = "SELECT * FROM events"
        if where:
            sql += f" WHERE {where}"
        sql += " ORDER BY waktu DESC, id DESC"
        with self.lock:
            return [dict(row) for row in self.conn.execute(sql, params).fetchall()]

    def get_recent(self, limit: int = 5) -> list[dict[str, Any]]:
        rows = self._rows()
        return rows[:limit]

    def get_events(
        self,
        limit: int = 200,
        zona: str | None = None,
        jenis: str | None = None,
        periode: str = "semua",
        tanggal: str | None = None,
    ) -> list[dict[str, Any]]:
        syarat: list[str] = []
        params: list[Any] = []
        if zona:
            syarat.append("zona = ?")
            params.append(zona.upper())
        if jenis:
            syarat.append("jenis = ?")
            params.append(jenis)
        where = " AND ".join(syarat)
        rows = self._rows(where, tuple(params)) if syarat else self._rows()
        if periode != "semua" or tanggal:
            awal, akhir, _, _ = self._window(
                "hari_ini" if periode == "semua" else periode, tanggal
            )
            rows = self._dalam(rows, awal, akhir)
        return rows[:limit]

    # ------------------------------------------------------------------
    # Event hardware: tabel terpisah, tidak masuk statistik kendaraan.
    # ------------------------------------------------------------------
    def insert_hardware_event(self, payload: dict[str, Any]) -> int:
        """Simpan event ESP32/LoRa/MP3/alarm ke hardware_events."""
        detail = payload.get("detail", "")
        if not isinstance(detail, str):
            detail = json.dumps(detail, ensure_ascii=False, default=str)
        with self.lock:
            cursor = self.conn.execute(
                """
                INSERT INTO hardware_events
                (waktu, sumber, tipe, level, pesan, detail, mode, fail_mode,
                 port, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(payload.get("waktu") or self._now()),
                    str(payload.get("sumber") or "hardware"),
                    str(payload.get("type") or payload.get("tipe") or "info"),
                    str(payload.get("level") or "info"),
                    str(payload.get("message") or payload.get("pesan") or ""),
                    detail,
                    str(payload.get("mode") or ""),
                    str(payload.get("fail_mode") or ""),
                    str(payload.get("port") or ""),
                    self._now(),
                ),
            )
            self.conn.commit()
            return int(cursor.lastrowid)

    def _hardware_rows(
        self, where: str = "", params: tuple = ()
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM hardware_events"
        if where:
            sql += f" WHERE {where}"
        sql += " ORDER BY waktu DESC, id DESC"
        with self.lock:
            return [dict(row) for row in self.conn.execute(sql, params).fetchall()]

    @staticmethod
    def _normalisasi_hardware(row: dict[str, Any]) -> dict[str, Any]:
        hasil = dict(row)
        hasil.update(
            {
                "sumber": "hardware",
                "kunci": f"h-{row['id']}",
                "zona": "",
                "jenis": row.get("tipe", ""),
                "durasi_detik": 0.0,
                "status_palang": "",
                "tracking_id": None,
                "crop_path": "",
                "clip_path": "",
                "violation_no": None,
                "confidence": 0.0,
            }
        )
        return hasil

    def _dalam_periode(
        self, rows: list[dict[str, Any]], periode: str, tanggal: str | None
    ) -> list[dict[str, Any]]:
        if periode == "semua" and not tanggal:
            return rows
        awal, akhir, _, _ = self._window(
            "hari_ini" if periode == "semua" else periode, tanggal
        )
        return self._dalam(rows, awal, akhir)

    def get_hardware_events(
        self,
        limit: int = 50,
        periode: str = "semua",
        tanggal: str | None = None,
        tipe: str | None = None,
        sumber: str | None = None,
    ) -> list[dict[str, Any]]:
        syarat: list[str] = []
        params: list[Any] = []
        if tipe:
            syarat.append("tipe = ?")
            params.append(tipe.upper())
        if sumber and sumber.lower() == "kendaraan":
            return []
        where = " AND ".join(syarat)
        rows = (
            self._hardware_rows(where, tuple(params))
            if syarat
            else self._hardware_rows()
        )
        rows = self._dalam_periode(rows, periode, tanggal)
        return [self._normalisasi_hardware(row) for row in rows[:limit]]

    def get_all_events(
        self,
        limit: int = 50,
        zona: str | None = None,
        jenis: str | None = None,
        periode: str = "semua",
        tanggal: str | None = None,
        sumber: str | None = None,
        tipe: str | None = None,
    ) -> list[dict[str, Any]]:
        """Gabungkan event kendaraan dan hardware untuk Event History."""
        pilihan = (sumber or "semua").lower()
        hasil: list[dict[str, Any]] = []

        if pilihan in {"semua", "", "kendaraan"}:
            kendaraan = self.get_events(
                limit=limit * 2,
                zona=zona,
                jenis=jenis,
                periode=periode,
                tanggal=tanggal,
            )
            for row in kendaraan:
                item = dict(row)
                item.update(
                    {
                        "sumber": "kendaraan",
                        "kunci": f"k-{row['id']}",
                        "tipe": "",
                        "level": "",
                        "pesan": "",
                        "detail": "",
                    }
                )
                hasil.append(item)

        if pilihan in {"semua", "", "hardware"} and not zona:
            hardware = self.get_hardware_events(
                limit=limit * 2,
                periode=periode,
                tanggal=tanggal,
                tipe=tipe,
                sumber=pilihan,
            )
            if jenis:
                hardware = [row for row in hardware if row["jenis"] == jenis]
            hasil.extend(hardware)

        hasil.sort(key=lambda row: (row.get("waktu", ""), row.get("kunci", "")), reverse=True)
        return hasil[:limit]

    def count_violations(self) -> int:
        rows = self._rows()
        return sum(
            1
            for r in rows
            if r["zona"] == "CRITICAL"
            and r["status_palang"] == "TERTUTUP"
            and r["tracking_id"] is not None
        )

    def export_csv(self, path: Path) -> Path:
        """Ekspor seluruh event ke rekap_kendaraan.csv."""
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=KOLOM_EKSPOR)
            writer.writeheader()
            for row in self._rows()[::-1]:
                writer.writerow({key: row.get(key, "") for key in KOLOM_EKSPOR})
        return path

    def _window(
        self, periode: str, tanggal: str | None = None
    ) -> tuple[datetime, datetime, datetime, datetime]:
        sekarang = datetime.now()
        if tanggal:
            try:
                awal = datetime.strptime(tanggal, "%Y-%m-%d")
                akhir = awal + timedelta(days=1)
                return awal, akhir, awal - timedelta(days=1), awal
            except ValueError:
                pass
        if periode == "7_hari":
            awal = (sekarang - timedelta(days=6)).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            akhir = sekarang
            awal_sebelum = awal - timedelta(days=7)
            akhir_sebelum = awal
        elif periode == "kemarin":
            awal = (sekarang - timedelta(days=1)).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            akhir = awal + timedelta(days=1)
            awal_sebelum = awal - timedelta(days=1)
            akhir_sebelum = awal
        elif periode == "minggu_ini":
            awal = (sekarang - timedelta(days=sekarang.weekday())).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            akhir = sekarang
            awal_sebelum = awal - timedelta(days=7)
            akhir_sebelum = awal
        else:
            awal = sekarang.replace(hour=0, minute=0, second=0, microsecond=0)
            akhir = sekarang
            awal_sebelum = awal - timedelta(days=1)
            akhir_sebelum = awal
        return awal, akhir, awal_sebelum, akhir_sebelum

    @staticmethod
    def _dalam(rows: list[dict[str, Any]], awal: datetime, akhir: datetime) -> list[dict[str, Any]]:
        hasil = []
        for row in rows:
            try:
                waktu = datetime.fromisoformat(row["waktu"])
            except (ValueError, TypeError):
                continue
            if awal <= waktu <= akhir:
                hasil.append(row)
        return hasil

    @staticmethod
    def _delta(sekarang: int, sebelumnya: int) -> float:
        if sebelumnya == 0:
            return 100.0 if sekarang > 0 else 0.0
        return round((sekarang - sebelumnya) / sebelumnya * 100, 1)

    def get_stats(
        self, periode: str = "hari_ini", tanggal: str | None = None
    ) -> dict[str, Any]:
        """Semua angka dihitung dari database event."""
        semua = self._rows()
        awal, akhir, awal_sebelum, akhir_sebelum = self._window(periode, tanggal)
        aktif = self._dalam(semua, awal, akhir)
        sebelum = self._dalam(semua, awal_sebelum, akhir_sebelum)

        def hitung(rows: list[dict[str, Any]]) -> dict[str, int]:
            kendaraan = [r for r in rows if r["zona"] != "CLEAR"]
            jenis = Counter(r["jenis"] for r in kendaraan)
            zona = Counter(r["zona"] for r in kendaraan)
            pelanggaran = sum(
                1
                for r in kendaraan
                if r["zona"] == "CRITICAL" and r["status_palang"] == "TERTUTUP"
            )
            return {
                "Mobil": jenis.get("Mobil", 0),
                "Motor": jenis.get("Motor", 0),
                "TruckBus": jenis.get("Truk", 0) + jenis.get("Bus", 0),
                "PejalanKaki": jenis.get("Pejalan Kaki", 0),
                "Pelanggaran": pelanggaran,
                "Peringatan": zona.get("WARNING", 0),
                "Total": len(kendaraan),
            }

        nilai = hitung(aktif)
        lama = hitung(sebelum)
        kpi = {
            key: {"value": value, "delta": self._delta(value, lama[key])}
            for key, value in nilai.items()
        }

        zona = Counter(r["zona"] for r in aktif if r["zona"] != "CLEAR")
        trend: dict[str, dict[str, int]] = defaultdict(
            lambda: {
                "Total": 0,
                "Mobil": 0,
                "Motor": 0,
                "TruckBus": 0,
                "Pelanggaran": 0,
            }
        )
        for row in aktif:
            if row["zona"] == "CLEAR":
                continue
            try:
                jam = datetime.fromisoformat(row["waktu"]).strftime("%H")
            except (ValueError, TypeError):
                continue
            item = trend[jam]
            item["Total"] += 1
            if row["jenis"] == "Mobil":
                item["Mobil"] += 1
            elif row["jenis"] == "Motor":
                item["Motor"] += 1
            elif row["jenis"] in ("Truk", "Bus"):
                item["TruckBus"] += 1
            if row["zona"] == "CRITICAL" and row["status_palang"] == "TERTUTUP":
                item["Pelanggaran"] += 1

        harian: dict[str, dict[str, int]] = defaultdict(
            lambda: {"Mobil": 0, "Motor": 0, "TruckBus": 0, "Total": 0}
        )
        for row in aktif:
            if row["zona"] == "CLEAR":
                continue
            try:
                hari = datetime.fromisoformat(row["waktu"]).strftime("%a")
            except (ValueError, TypeError):
                continue
            item = harian[hari]
            item["Total"] += 1
            if row["jenis"] == "Mobil":
                item["Mobil"] += 1
            elif row["jenis"] == "Motor":
                item["Motor"] += 1
            elif row["jenis"] in ("Truk", "Bus"):
                item["TruckBus"] += 1

        top = [
            {
                "id": r["id"],
                "waktu": r["waktu"],
                "jenis": r["jenis"],
                "durasi": r["durasi_detik"],
                "crop": r["crop_path"],
                "clip": r["clip_path"],
            }
            for r in aktif
            if r["zona"] == "CRITICAL" and r["status_palang"] == "TERTUTUP"
        ][:5]

        return {
            "periode": periode,
            "tanggal": tanggal or "",
            "kosong": not aktif,
            "kpi": kpi,
            "zona": {
                "warning": zona.get("WARNING", 0),
                "critical": zona.get("CRITICAL", 0),
                "pelanggaran": nilai["Pelanggaran"],
            },
            "trend": [
                {"jam": key, **trend[key]} for key in sorted(trend)
            ],
            "komposisi": {
                "Mobil": nilai["Mobil"],
                "Motor": nilai["Motor"],
                "TruckBus": nilai["TruckBus"],
                "PejalanKaki": nilai["PejalanKaki"],
            },
            "harian": [{"hari": key, **harian[key]} for key in harian],
            "top_pelanggaran": top,
        }


class EventTracker:
    """Buka/tutup event per tracking ID dan simpan crop serta klip pendek."""

    def __init__(self, store: EventStore, fps: float = 25.0) -> None:
        self.store = store
        self.fps = max(fps, 1.0)
        self.active: dict[int, dict[str, Any]] = {}
        self.violation_ids: set[int] = set()
        self.violation_no = store.count_violations()
        self.was_occupied = False
        self.clip_buffer: deque[tuple[float, Any]] = deque(
            maxlen=max(10, int(self.fps * 10))
        )
        self._buffer_time = -1.0

    def _simpan_crop(self, event_id: int, frame: Any, det: dict[str, Any]) -> str:
        x1, y1 = max(int(det["x1"]), 0), max(int(det["y1"]), 0)
        x2 = min(int(det["x2"]), frame.shape[1])
        y2 = min(int(det["y2"]), frame.shape[0])
        if x2 <= x1 or y2 <= y1:
            return ""
        crop = frame[y1:y2, x1:x2]
        if crop.size == 0:
            return ""
        path = EVENT_DIR / f"{event_id}_crop.jpg"
        cv2.imwrite(str(path), crop)
        return str(path.relative_to(EVENT_DIR.parent))

    def _simpan_clip(self, event_id: int) -> str:
        if len(self.clip_buffer) < 2:
            return ""
        path = EVENT_DIR / f"{event_id}_clip.mp4"
        frame0 = self.clip_buffer[0][1]
        h, w = frame0.shape[:2]
        writer = cv2.VideoWriter(
            str(path), cv2.VideoWriter_fourcc(*"mp4v"), min(self.fps, 10.0), (w, h)
        )
        if writer.isOpened():
            for _, gambar in self.clip_buffer:
                writer.write(gambar)
            writer.release()
            return str(path.relative_to(EVENT_DIR.parent))
        return ""

    def _tutup(self, event_id: int, mulai: float, terakhir: float) -> None:
        self.store.update_duration(event_id, terakhir - mulai)

    def proses(
        self,
        detections: list[dict[str, Any]],
        frame: Any,
        detik_video: float,
        palang_tertutup: bool,
    ) -> None:
        """Sinkronkan event dengan kondisi frame saat ini."""
        if detik_video - self._buffer_time >= 0.2 or not self.clip_buffer:
            self.clip_buffer.append((detik_video, frame.copy()))
            self._buffer_time = detik_video

        terlihat: set[int] = set()
        ada_di_zona = False

        for det in detections:
            track_id = det.get("track_id")
            if track_id is None:
                continue
            terlihat.add(int(track_id))
            zona = det.get("zone")
            if zona:
                ada_di_zona = True

            info = self.active.get(int(track_id))
            if info is not None and info["zone"] != zona:
                self._tutup(info["id"], info["mulai"], info["terakhir"])
                del self.active[int(track_id)]
                info = None

            if info is None and zona:
                nomor = None
                if (
                    zona == "critical"
                    and palang_tertutup
                    and int(track_id) not in self.violation_ids
                ):
                    self.violation_ids.add(int(track_id))
                    self.violation_no += 1
                    nomor = self.violation_no

                status_palang = "TERTUTUP" if palang_tertutup else "TERBUKA"
                event_id = self.store.insert_event(
                    waktu=datetime.now().isoformat(timespec="seconds"),
                    tracking_id=int(track_id),
                    jenis=str(det["label"]),
                    zona=zona.upper(),
                    confidence=float(det["confidence"]),
                    status_palang=status_palang,
                    violation_no=nomor,
                )
                crop = self._simpan_crop(event_id, frame, det)
                clip = self._simpan_clip(event_id)
                if crop or clip:
                    self.store.update_paths(event_id, crop, clip)
                info = {
                    "id": event_id,
                    "zone": zona,
                    "mulai": detik_video,
                    "terakhir": detik_video,
                }
                self.active[int(track_id)] = info

            if info is not None:
                info["terakhir"] = detik_video

        for track_id, info in list(self.active.items()):
            if track_id not in terlihat:
                self._tutup(info["id"], info["mulai"], info["terakhir"])
                del self.active[track_id]

        if self.was_occupied and not ada_di_zona:
            self.store.insert_event(
                waktu=datetime.now().isoformat(timespec="seconds"),
                tracking_id=None,
                jenis="SISTEM",
                zona="CLEAR",
                confidence=0.0,
                status_palang="TERTUTUP" if palang_tertutup else "TERBUKA",
            )
        self.was_occupied = ada_di_zona

    def tutup_semua(self) -> None:
        """Tutup event yang masih aktif saat aplikasi berhenti."""
        for info in self.active.values():
            self._tutup(info["id"], info["mulai"], info["terakhir"])
        self.active.clear()
