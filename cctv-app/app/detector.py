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
            },
            "palang": "TERBUKA",
            "mode": "AKTIF",
            "zona_status": "CLEAR",
            "alarm": {"aktif": False, "sirine": False, "lamp": False},
            "komunikasi": "Terhubung",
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
        self.thread = threading.Thread(target=self._loop, daemon=True, name="detector")
        self.thread.start()

    def stop(self) -> None:
        self.running = False
        if self.thread is not None:
            self.thread.join(timeout=3)
        self._tutup_writer()
        self.tracker.tutup_semua()

    def set_zones(self, zones: Any) -> None:
        with self.lock:
            self.zones = zones
            from .config import save_zones

            save_zones(zones)

    def set_gate(self, closed: bool) -> None:
        with self.lock:
            self.palang_tertutup = bool(closed)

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
            "MENUNGGU SUMBER VIDEO",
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
        self._device_cache = {
            "kamera": "Online" if config.DETECTION_ENABLED else "Simulasi",
            "ai": self.ai_status,
            "io": "Simulasi (GPIO siap)",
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
        palang = "TERTUTUP" if self.palang_tertutup else "TERBUKA"
        alarm = self.palang_tertutup and critical > 0 and self.mode == "AKTIF"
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
                    "mode": self.mode,
                    "zona_status": "OBJEK DI ZONA KRITIS" if critical else "CLEAR",
                    "alarm": {"aktif": alarm, "sirine": alarm, "lamp": alarm},
                    "komunikasi": "Terhubung",
                    "objek": objek,
                    "statistik_hari_ini": self._stats_cache,
                    "perangkat": self._device_info(),
                    "waktu": datetime.now().isoformat(timespec="seconds"),
                    "recording": self.recording,
                }
            )
            self.current_frame = frame.copy()

    def _loop(self) -> None:
        model = None
        cap = None
        if config.DETECTION_ENABLED:
            try:
                from ultralytics import YOLO

                model = YOLO(config.MODEL_PATH)
                src: int | str = (
                    int(config.SOURCE) if config.SOURCE.isdigit() else config.SOURCE
                )
                cap = cv2.VideoCapture(src)
                if cap.isOpened():
                    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
                    self.fps = fps if np.isfinite(fps) and fps > 0 else 25.0
                else:
                    self.ai_status = "Kamera tidak tersedia"
            except Exception as exc:  # model bisa gagal dimuat
                self.ai_status = f"Error: {type(exc).__name__}"

        try:
            while self.running:
                frame = None
                if cap is not None and cap.isOpened():
                    ok, dibaca = cap.read()
                    if ok:
                        frame = dibaca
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
                if mode == "AKTIF":
                    self.tracker.proses(
                        detections, frame, detik, self.palang_tertutup
                    )

                critical = sum(1 for d in detections if d["zone"] == "critical")
                status_sementara = {
                    "recording": rekam,
                    "zone_status": "OBJEK DI ZONA KRITIS" if critical else "CLEAR",
                    "alarm": self.palang_tertutup and critical > 0 and mode == "AKTIF",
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
