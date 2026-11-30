"""Backend deteksi OpenCV + YOLO ByteTrack, terpisah dari UI.

Thread ini terus membaca SOURCE, menghasilkan frame MJPEG, memperbarui state,
dan menulis event ke SQLite lewat EventTracker.
"""

from __future__ import annotations

import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from . import config
from .event_store import EventStore, EventTracker
from .hardware import HardwareController
from .zone_logic import draw_frame, polygon_to_pixels, rect_to_polygon, zone_of_point


def _track_id(box: Any) -> int | None:
    """Ambil tracking ID dari Results Ultralytics."""
    raw = getattr(box, "id", None)
    if raw is None:
        return None
    try:
        return int(np.asarray(raw).reshape(-1)[0].item())
    except (IndexError, TypeError, ValueError):
        return None


def _suhu() -> float:
    """Baca suhu CPU bila tersedia."""
    for path in (
        Path("/sys/class/thermal/thermal_zone0/temp"),
        Path("/sys/class/hwmon/hwmon0/temp1_input"),
    ):
        try:
            return round(int(path.read_text().strip()) / 1000, 1)
        except (OSError, ValueError):
            continue
    return 42.0


class DetectionService:
    """State bersama antara pipeline deteksi dan API web."""

    def __init__(self, store: EventStore) -> None:
        self.store = store
        self.zones = config.load_zones()
        self.tracker = EventTracker(store)
        self.lock = threading.RLock()
        self.hardware = HardwareController(store, on_status=self._set_komunikasi)
        sumber = config.load_source_info()
        self.source = sumber["source"]
        self.source_label = sumber["label"]
        self.pending_source: str | None = None
        self.active_source: str | None = None
        self.source_status = "Belum ada sumber" if not self.source else "Menunggu"
        self.source_error = ""
        self.source_event = threading.Event()
        self.running = False
        self.thread: threading.Thread | None = None

        self.frame_jpeg: bytes | None = None
        self.current_frame: np.ndarray | None = None
        self.palang_tertutup = False
        self.mode = "AKTIF"
        self.recording = False
        self.writer: cv2.VideoWriter | None = None
        self.writer_path: Path | None = None
        self.frame_no = 0
        self.fps = config.SOURCE_FPS_FALLBACK
        self.ai_status = "Aktif"
        self._stats_cache: dict[str, Any] = {}
        self._stats_time = 0.0
        self._device_cache: dict[str, Any] = {}
        self._device_time = 0.0

        self.state: dict[str, Any] = {
            "sistem": "Online",
            "kamera": {
                "id": config.CAMERA_ID,
                "lokasi": f"{config.LOCATION_ID} | {config.LOCATION_NAME}",
                "resolusi": "2688 x 1520",
                "sumber": self.source,
                "label_sumber": self.source_label,
                "status_sumber": self.source_status,
            },
            "palang": "TERBUKA",
            "palang_sumber": self.hardware.get_status()["palang_sumber"],
            "mode": "AKTIF",
            "zona_status": "CLEAR",
            "alarm": {
                "aktif": False,
                "sirine": False,
                "lamp": False,
                "sumber": self.hardware.get_status()["palang_sumber"],
                "ack": False,
            },
            "komunikasi": self.hardware.status,
            "hardware": self.hardware.get_status(),
            "objek": [],
            "statistik_hari_ini": {},
            "perangkat": {},
            "waktu": datetime.now().isoformat(timespec="seconds"),
        }

    # ------------------------------------------------------------------
    # Kontrol dari API
    # ------------------------------------------------------------------
    def start(self) -> None:
        if self.running:
            return
        self.running = True
        self.hardware.start()
        self.thread = threading.Thread(target=self._loop, daemon=True, name="detector")
        self.thread.start()

    def stop(self) -> None:
        self.running = False
        if self.thread is not None:
            self.thread.join(timeout=3)
        self.hardware.stop()
        self._tutup_writer()
        self.tracker.tutup_semua()

    def _set_komunikasi(self, label: str) -> None:
        with self.lock:
            self.state["komunikasi"] = label

    def _palang_aktif(self) -> bool:
        """Palang yang dipakai logika: hardware di mode nyata, toggle di simulasi."""
        if self.hardware.mode == "nyata":
            return self.hardware.palang_tertutup
        return self.palang_tertutup

    def _alarm_logis(self, critical: int) -> bool:
        """Aturan lama tetap sama; emergency hardware ikut memaksa alarm."""
        if self.mode != "AKTIF":
            return False
        if self.hardware.mode == "nyata" and self.hardware.emergency:
            return True
        return self._palang_aktif() and critical > 0

    def set_zones(self, zones: Any) -> None:
        with self.lock:
            self.zones = zones
            from .config import save_zones

            save_zones(zones)

    def set_gate(self, closed: bool) -> bool:
        """Toggle palang hanya berlaku di simulasi. Return True bila diterapkan."""
        with self.lock:
            if self.hardware.mode == "nyata":
                return False
            self.palang_tertutup = bool(closed)
            return True

    def get_gate(self) -> dict[str, Any]:
        """Palang efektif yang dipakai logika deteksi."""
        with self.lock:
            tertutup = self._palang_aktif()
        nyata = self.hardware.mode == "nyata"
        return {
            "palang": "TERTUTUP" if tertutup else "TERBUKA",
            "sumber": "hardware" if nyata else "simulasi",
            "dapat_diubah": not nyata,
        }

    def set_mode(self, mode: str) -> None:
        with self.lock:
            self.mode = "STANDBY" if str(mode).upper() == "STANDBY" else "AKTIF"

    def set_recording(self, aktif: bool) -> None:
        with self.lock:
            self.recording = bool(aktif)
            if not self.recording:
                self._tutup_writer()

    def get_frame(self) -> bytes | None:
        with self.lock:
            return self.frame_jpeg

    def get_source(self) -> dict[str, Any]:
        """Sumber aktif beserta status pembukaannya."""
        with self.lock:
            return {
                "source": self.source,
                "default": config.SOURCE,
                "label": self.source_label,
                "status": self.source_status,
                "error": self.source_error,
            }

    def set_source(self, source: str, label: str = "") -> dict[str, Any]:
        """Ganti sumber stream. Dipanggil dari thread API, bukan thread detector."""
        with self.lock:
            self.source = source
            self.source_label = str(label)
            self.pending_source = source
            self.source_status = "Menghubungkan"
            self.source_error = ""
            self.source_event.clear()
            if not self.running:
                self.active_source = source
                self.source_status = "Tersimpan"
                self.source_event.set()
        self.source_event.wait(timeout=12)
        return self.get_source()

    def screenshot(self) -> str:
        with self.lock:
            frame = None if self.current_frame is None else self.current_frame.copy()
        if frame is None:
            return ""
        nama = f"screenshot_{datetime.now():%Y%m%dT%H%M%S}.jpg"
        path = config.EVENT_DIR / nama
        cv2.imwrite(str(path), frame)
        return str(path.relative_to(config.ROOT))

    # ------------------------------------------------------------------
    # Loop utama
    # ------------------------------------------------------------------
    def _tutup_writer(self) -> None:
        if self.writer is not None:
            self.writer.release()
            self.writer = None
        self.writer_path = None

    @staticmethod
    def _network_source(source: str) -> bool:
        return str(source).lower().startswith(("rtsp://", "http://", "https://"))

    def _buka_sumber(self, source: str) -> cv2.VideoCapture | None:
        """Buka file, webcam, RTSP, atau HLS. Update status untuk UI."""
        if not config.DETECTION_ENABLED:
            with self.lock:
                self.source_status = "Simulasi"
                self.source_error = ""
            return None
        try:
            src: int | str = int(source) if source.isdigit() else source
            if self._network_source(source):
                cap = cv2.VideoCapture(src, cv2.CAP_FFMPEG)
            else:
                cap = cv2.VideoCapture(src)
            if cap.isOpened():
                fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
                with self.lock:
                    self.fps = fps if np.isfinite(fps) and fps > 0 else 25.0
                    self.source_status = "Live"
                    self.source_error = ""
                    self.ai_status = "Aktif"
                return cap
            with self.lock:
                self.source_status = "Gagal"
                self.source_error = "Gagal membuka sumber video"
                self.ai_status = "Kamera tidak tersedia"
            cap.release()
        except Exception as exc:  # pragma: no cover - bergantung driver OpenCV
            with self.lock:
                self.source_status = "Gagal"
                self.source_error = f"{type(exc).__name__}: {exc}"
                self.ai_status = f"Error: {type(exc).__name__}"
        return None

    def _pastikan_writer(self, frame: np.ndarray) -> None:
        if not self.recording or self.writer is not None:
            return
        config.REC_DIR.mkdir(parents=True, exist_ok=True)
        nama = f"rekaman_{datetime.now():%Y%m%dT%H%M%S}.mp4"
        path = config.REC_DIR / nama
        h, w = frame.shape[:2]
        self.writer = cv2.VideoWriter(
            str(path), cv2.VideoWriter_fourcc(*"mp4v"), max(self.fps, 1.0), (w, h)
        )
        self.writer_path = path if self.writer.isOpened() else None

    def _placeholder(self) -> np.ndarray:
        frame = np.zeros((540, 960, 3), dtype=np.uint8)
        frame[:] = (24, 24, 38)
        cv2.putText(
            frame,
            "BELUM ADA SUMBER - ISI ALAMAT IP / URL",
            (180, 265),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.0,
            (180, 190, 220),
            2,
            cv2.LINE_AA,
        )
        return frame

    def _device_info(self) -> dict[str, Any]:
        sekarang = time.monotonic()
        if sekarang - self._device_time < 1.0 and self._device_cache:
            return self._device_cache
        usage = shutil.disk_usage(config.ROOT)
        io = (
            f"Hardware {self.hardware.status}"
            if self.hardware.mode == "nyata"
            else "Simulasi (GPIO siap)"
        )
        self._device_cache = {
            "kamera": "Online" if config.DETECTION_ENABLED else "Simulasi",
            "ai": self.ai_status,
            "io": io,
            "penyimpanan": {
                "persen": round(usage.used / usage.total * 100, 1),
                "gb": round(usage.used / (1024**3), 1),
            },
            "suhu": _suhu(),
        }
        self._device_time = sekarang
        return self._device_cache

    def _perbarui_state(
        self,
        detections: list[dict[str, Any]],
        critical: int,
        frame: np.ndarray,
    ) -> None:
        hardware = self.hardware.get_status()
        nyata = hardware["mode"] == "nyata"
        palang_tertutup = self._palang_aktif()
        palang = "TERTUTUP" if palang_tertutup else "TERBUKA"
        alarm = self._alarm_logis(critical)
        if nyata:
            if not alarm:
                alasan = "clear"
            elif hardware["emergency"]:
                alasan = "emergency"
            else:
                alasan = "critical_zone"
            self.hardware.set_alarm(alarm, reason=alasan)
            output = bool(hardware["alarm"]["ack"])
        else:
            output = alarm
        objek = []
        for det in detections:
            zona = det.get("zone")
            objek.append(
                {
                    "id": det.get("track_id"),
                    "jenis": det["label"],
                    "confidence": round(float(det["confidence"]), 2),
                    "zona": zona or "NORMAL",
                    "crop": det.get("crop", ""),
                }
            )

        sekarang = time.monotonic()
        if sekarang - self._stats_time > 1.0 or not self._stats_cache:
            self._stats_cache = self.store.get_stats("hari_ini")["kpi"]
            self._stats_time = sekarang

        with self.lock:
            self.state.update(
                {
                    "sistem": "Online",
                    "palang": palang,
                    "palang_sumber": hardware["palang_sumber"],
                    "mode": self.mode,
                    "zona_status": "OBJEK DI ZONA KRITIS" if critical else "CLEAR",
                    "alarm": {
                        "aktif": alarm,
                        "sirine": output,
                        "lamp": output,
                        "sumber": "hardware" if nyata else "simulasi",
                        "ack": bool(hardware["alarm"]["ack"]) if nyata else alarm,
                    },
                    "komunikasi": hardware["status"],
                    "hardware": hardware,
                    "objek": objek,
                    "statistik_hari_ini": self._stats_cache,
                    "perangkat": self._device_info(),
                    "waktu": datetime.now().isoformat(timespec="seconds"),
                    "recording": self.recording,
                }
            )
            self.state["kamera"].update(
                {
                    "resolusi": f"{frame.shape[1]} x {frame.shape[0]}",
                    "sumber": self.source,
                    "label_sumber": self.source_label,
                    "status_sumber": self.source_status,
                }
            )
            self.current_frame = frame.copy()

    def _loop(self) -> None:
        model = None
        cap: cv2.VideoCapture | None = None
        if config.DETECTION_ENABLED:
            try:
                from ultralytics import YOLO

                model = YOLO(config.MODEL_PATH)
            except Exception as exc:  # model bisa gagal dimuat
                self.ai_status = f"Error: {type(exc).__name__}"

        try:
            while self.running:
                self.hardware.tick()
                with self.lock:
                    pending = self.pending_source
                    self.pending_source = None

                if pending is not None:
                    # Termasuk sumber yang sama: "Tembak" ulang = reconnect.
                    if cap is not None:
                        cap.release()
                        cap = None
                    self.active_source = pending
                    self.source = pending
                    self.frame_no = 0
                    if pending:
                        cap = self._buka_sumber(pending)
                    else:
                        with self.lock:
                            self.frame_jpeg = None
                            self.current_frame = None
                            self.source_status = "Belum ada sumber"
                            self.source_error = ""
                            self.ai_status = "Menunggu sumber"
                    self.source_event.set()
                elif cap is None and self.active_source is None and self.source:
                    self.active_source = self.source
                    cap = self._buka_sumber(self.active_source)
                    self.source_event.set()

                frame = None
                if cap is not None and cap.isOpened():
                    ok, dibaca = cap.read()
                    if ok:
                        frame = dibaca
                    elif self._network_source(self.active_source or ""):
                        # RTSP/HLS putus: buka ulang, jangan seek ke frame 0.
                        cap.release()
                        cap = self._buka_sumber(self.active_source or self.source)
                        time.sleep(0.2)
                    else:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        ok, dibaca = cap.read()
                        frame = dibaca if ok else None

                if frame is None:
                    frame = self._placeholder()
                    time.sleep(0.08)

                h, w = frame.shape[:2]
                if config.STREAM_WIDTH > 0 and w > config.STREAM_WIDTH:
                    skala = config.STREAM_WIDTH / w
                    frame = cv2.resize(
                        frame,
                        (config.STREAM_WIDTH, max(1, round(h * skala))),
                        interpolation=cv2.INTER_AREA,
                    )
                    h, w = frame.shape[:2]

                with self.lock:
                    zones = self.zones
                    mode = self.mode
                    rekam = self.recording

                polygons = {
                    nama: [
                        polygon_to_pixels(rect_to_polygon(zona), w, h)
                        for zona in getattr(zones, nama)
                    ]
                    for nama in ("warning", "critical")
                }
                rects = {
                    "warning": zones.warning,
                    "critical": zones.critical,
                }

                detections: list[dict[str, Any]] = []
                if model is not None and mode == "AKTIF":
                    try:
                        results = model.track(
                            frame,
                            imgsz=640,
                            conf=0.35,
                            classes=list(config.CLASSES),
                            tracker=config.TRACKER,
                            persist=True,
                            verbose=False,
                        )
                        for result in results:
                            for box in result.boxes:
                                x1, y1, x2, y2 = (
                                    int(v) for v in box.xyxy[0].tolist()
                                )
                                cls_id = int(box.cls[0])
                                conf = float(box.conf[0])
                                label = config.CLASSES.get(cls_id, str(cls_id))
                                ref = ((x1 + x2) / 2, y2)
                                zona = zone_of_point(ref, polygons)
                                detections.append(
                                    {
                                        "x1": x1,
                                        "y1": y1,
                                        "x2": x2,
                                        "y2": y2,
                                        "label": label,
                                        "confidence": conf,
                                        "track_id": _track_id(box),
                                        "zone": zona,
                                        "ref_x": ref[0],
                                        "ref_y": ref[1],
                                    }
                                )
                    except Exception as exc:
                        self.ai_status = f"Error: {type(exc).__name__}"
                        detections = []

                detik = self.frame_no / self.fps
                palang_aktif = self._palang_aktif()
                if mode == "AKTIF":
                    self.tracker.proses(detections, frame, detik, palang_aktif)

                critical = sum(1 for d in detections if d["zone"] == "critical")
                status_sementara = {
                    "recording": rekam,
                    "zone_status": "OBJEK DI ZONA KRITIS" if critical else "CLEAR",
                    "alarm": self._alarm_logis(critical),
                }
                gambar = frame.copy()
                draw_frame(gambar, polygons, rects, detections, status_sementara)

                if rekam:
                    self._pastikan_writer(gambar)
                    if self.writer is not None:
                        self.writer.write(gambar)

                ok, jpeg = cv2.imencode(".jpg", gambar, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
                if ok:
                    with self.lock:
                        self.frame_jpeg = jpeg.tobytes()

                self._perbarui_state(detections, critical, gambar)
                self.frame_no += 1
        finally:
            if cap is not None:
                cap.release()
            self.source_event.set()
            with self.lock:
                self.source_status = "Berhenti"
