"""
railway_cctv.py
===============
Deteksi objek (mobil, motor, bus, truk, orang) yang memasuki area virtual
perlintasan kereta api. Tracking ByteTrack memberi ID unik per objek.

Sumber gambar yang didukung:
    - File video (.mov / .mp4)          -> default
    - Kamera USB / webcam               -> --source 0
    - RTSP kamera IP PoE                -> --source rtsp://user:pass@IP:554/...
    - Video YouTube                     -> unduh dulu (lihat README), lalu pakai file hasilnya

Alur kerja:
    1. Setiap frame dideteksi dengan YOLO (Ultralytics).
    2. Titik acuan kendaraan = titik tengah bagian bawah bounding box.
    3. Titik acuan diuji terhadap dua zona polygon ternormalisasi (0-1)
       memakai cv2.pointPolygonTest.
    4. Zona A = Warning (kuning), Zona B = Critical (merah).
       Kendaraan di Zona B -> bounding box merah + label "ALERT".

     5. Rekap per jenis ditulis ke CSV dan ringkasan akhir ke JSON.
        Kolom status palang dan flag pelanggaran disiapkan untuk integrasi.

Event masuk zona dicatat ke events.csv. Crop objek disimpan ke folder events/.

Instalasi:
    pip install opencv-python ultralytics numpy pyyaml lap>=0.5.12

Cara menjalankan:
    python railway_cctv.py
    python railway_cctv.py --source videos/yt_RDVK6hu3zsU.mp4 --save
    python railway_cctv.py --source rtsp://user:pass@IP:554/Streaming/Channels/101

Jalankan `python railway_cctv.py --help` untuk daftar opsi.
"""

from __future__ import annotations

import argparse
import csv
import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from ultralytics import YOLO

# ---------------------------------------------------------------------------
# Konfigurasi
# ---------------------------------------------------------------------------

# Sumber tunggal. Ganti ke URL RTSP IP camera bila sudah tersedia.
SOURCE = "videos/yt_RDVK6hu3zsU.mp4"
DEFAULT_SOURCE = SOURCE

DEFAULT_MODEL = "yolov8n.pt"      # otomatis diunduh Ultralytics bila belum ada
TRACKER = "bytetrack.yaml"        # tracker bawaan Ultralytics
DEFAULT_CONF = 0.35               # ambang confidence deteksi
DEFAULT_IMG_SIZE = 960            # ukuran inference YOLO
DEFAULT_PROCESS_WIDTH = 1280      # frame diperkecil ke lebar ini; 0 = resolusi asli
DEFAULT_OUTPUT = "output.mp4"
DEFAULT_EVENTS_FILE = "events.csv"
DEFAULT_EVENT_DIR = "events"
DEFAULT_ZONES_FILE = "zones.json"   # koordinat zona hasil kalibrasi per kamera
DEFAULT_REKAP_FILE = "rekap_kendaraan.csv"
DEFAULT_REKAP_RINGKASAN = "rekap_ringkasan.json"
STATUS_BELUM_ADA = "belum_tersedia"  # diganti saat input palang tersedia
DEFAULT_SEG_MODEL = "rail_seg.pt"   # bobot segmentasi area rel, hasil training
DEFAULT_SEG_CONF = 0.50             # ambang confidence mask hasil segmentasi
DEFAULT_SEG_IMGSZ = 640             # ukuran inference model segmentasi
MAX_SUGGESTED_POINTS = 10           # batas titik polygon hasil auto-suggest
MIN_AUTO_CONF = 0.10               # fallback conf bila mask belum lengkap
MIN_AUTO_IMGSZ = 320               # fallback imgsz bila mask belum lengkap

# Nama kelas dari model segmentasi yang dikenal sebagai Zona A/B.
# Tambah alias bila model memakai nama kelas lain.
ZONE_NAME_ALIASES: dict[str, set[str]] = {
    "a": {"a", "zone_a", "zona_a", "warning", "approach", "approach_area", "road"},
    "b": {"b", "zone_b", "zona_b", "critical", "track", "track_area", "rail", "rel"},
}

# ID kelas COCO yang dipakai YOLO -> nama kelas yang ditampilkan.
VEHICLE_CLASSES = {
    2: "car",
    3: "motorcycle",
    5: "bus",
    7: "truck",
    0: "person",
}

# Zona virtual dengan koordinat ternormalisasi (0-1). Konversi ke piksel
# dilakukan per frame agar tetap valid untuk resolusi berapa pun.
# Preset dibuat dari posisi titik acuan kendaraan pada video CCTV yang dipakai.
ZONE_PRESETS = {
    "default": {
        "title": "Zona generik (spesifikasi awal)",
        "a": [[0.08, 0.32], [0.92, 0.32], [0.98, 0.93], [0.02, 0.93]],
        "b": [[0.20, 0.50], [0.80, 0.50], [0.88, 0.84], [0.12, 0.84]],
    },
    "shorts": {
        "title": "CCTV vertikal - 6I_EFT5iWSI (720x1280)",
        "a": [[0.00, 0.45], [1.00, 0.45], [1.00, 0.88], [0.00, 0.88]],
        "b": [[0.00, 0.60], [0.32, 0.60], [0.32, 0.76], [0.00, 0.76]],
    },
    "hunting": {
        "title": "Hunting perlintasan - Z3pCcfNjZu0 (1280x626)",
        "a": [[0.20, 0.55], [0.90, 0.55], [0.95, 0.99], [0.15, 0.99]],
        "b": [[0.32, 0.73], [0.72, 0.73], [0.76, 0.94], [0.28, 0.94]],
    },
    "pramuka": {
        "title": "CCTV Pramuka Raya - RDVK6hu3zsU (1280x720)",
        "a": [[0.03, 0.50], [0.97, 0.50], [0.99, 0.99], [0.01, 0.99]],
        "b": [[0.15, 0.72], [0.90, 0.72], [0.93, 0.92], [0.12, 0.92]],
    },
    "motor_palang": {
        "title": "Motor tabrak palang - QZviAqaiXAM (400x226)",
        "a": [[0.40, 0.02], [0.95, 0.02], [0.98, 0.35], [0.35, 0.35]],
        "b": [[0.55, 0.12], [0.80, 0.12], [0.82, 0.24], [0.52, 0.24]],
    },
}

# Pemetaan otomatis dari nama file/video ke preset zona.
SOURCE_PRESETS = {
    "6I_EFT5iWSI": "shorts",
    "Z3pCcfNjZu0": "hunting",
    "RDVK6hu3zsU": "pramuka",
    "QZviAqaiXAM": "motor_palang",
}


def resolve_preset(requested: str, source: str) -> str:
    """Pilih preset zona: eksplisit, otomatis dari nama sumber, atau default."""
    if requested != "auto":
        if requested not in ZONE_PRESETS:
            pilihan = ", ".join(ZONE_PRESETS)
            raise SystemExit(
                f"[ERROR] Preset '{requested}' tidak dikenal. Pilihan: {pilihan}"
            )
        return requested

    for video_id, preset in SOURCE_PRESETS.items():
        if video_id.lower() in source.lower():
            return preset
    return "default"


def get_zone_arrays(preset: str) -> tuple[np.ndarray, np.ndarray]:
    """Ambil dua polygon ternormalisasi dari preset dalam bentuk array numpy."""
    data = ZONE_PRESETS[preset]
    zone_a = np.array(data["a"], dtype=np.float32)
    zone_b = np.array(data["b"], dtype=np.float32)
    return zone_a, zone_b


def load_zones_config(path: str) -> dict:
    """Baca zones.json. File kosong/rusak dianggap tidak ada konfigurasi."""
    file = Path(path)
    if not file.exists():
        return {}
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[WARN] Gagal membaca {file}: {exc}. Pakai preset bawaan.")
        return {}
    if not isinstance(data, dict):
        print(f"[WARN] Format {file} bukan objek JSON. Pakai preset bawaan.")
        return {}
    return data


def _polygon_from_config(points: object, name: str) -> np.ndarray | None:
    """Validasi polygon dari JSON; minimal 3 titik (x, y)."""
    if not isinstance(points, list) or len(points) < 3:
        print(f"[WARN] {name} harus punya minimal 3 titik (x, y).")
        return None
    try:
        array = np.array(points, dtype=np.float32)
    except (TypeError, ValueError) as exc:
        print(f"[WARN] {name} tidak valid: {exc}")
        return None
    if array.ndim != 2 or array.shape[1] != 2:
        print(f"[WARN] {name} harus berupa daftar pasangan [x, y].")
        return None
    return array


def _polygons_from_config(value: object, name: str) -> list[np.ndarray]:
    """Baca satu polygon (format lama) atau beberapa polygon (format baru)."""
    if value is None:
        return []

    # Format baru: daftar polygon, tiap polygon berisi pasangan [x, y].
    if (
        isinstance(value, list)
        and value
        and isinstance(value[0], (list, tuple))
        and value[0]
        and isinstance(value[0][0], (list, tuple))
    ):
        hasil: list[np.ndarray] = []
        for index, polygon in enumerate(value):
            array = _polygon_from_config(polygon, f"{name}[{index}]")
            if array is not None:
                hasil.append(array)
        return hasil

    # Format lama: satu polygon berupa daftar pasangan [x, y].
    array = _polygon_from_config(value, name)
    return [array] if array is not None else []


def select_zones_from_config(
    config: dict, camera: str | None, source: str
) -> tuple[str, list[np.ndarray], list[np.ndarray]] | None:
    """Pilih zona dari JSON berdasarkan --camera atau kecocokan sumber."""
    if not config:
        return None

    selected: str | None = None
    data: dict = {}

    if camera:
        if camera in config and isinstance(config[camera], dict):
            selected = camera
            data = config[camera]
        else:
            print(f"[WARN] Kamera '{camera}' tidak ada di zones.json. Pakai preset.")
            return None
    else:
        for name, entry in config.items():
            if not isinstance(entry, dict):
                continue
            match = str(entry.get("source_match", ""))
            if match and match.lower() in source.lower():
                selected = name
                data = entry
                break

    if selected is None:
        return None

    zone_a = _polygons_from_config(data.get("zone_a"), "zone_a")
    zone_b = _polygons_from_config(data.get("zone_b"), "zone_b")
    if not zone_a or not zone_b:
        print(f"[WARN] Zona kamera '{selected}' tidak valid. Pakai preset.")
        return None

    title = str(data.get("title", "zona hasil kalibrasi"))
    return f"{selected} - {title}", zone_a, zone_b


def save_zone_entry(
    path: str,
    camera: str,
    source: str,
    source_match: str,
    zone_a_norm: list[list[float]],
    zone_b_norm: list[list[float]],
) -> None:
    """Simpan hasil kalibrasi satu kamera ke zones.json."""
    config = load_zones_config(path)
    config[camera] = {
        "title": f"Kalibrasi {camera}",
        "source_match": source_match,
        "zone_a": zone_a_norm,
        "zone_b": zone_b_norm,
    }
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(
        json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"[INFO] Zona kamera '{camera}' disimpan ke: {file}")
    print(f"[INFO] Sumber asli: {source}")


# Warna dalam format BGR (urutan OpenCV).
COLOR_ZONE_A = (0, 255, 255)      # kuning
COLOR_ZONE_B = (0, 0, 255)        # merah
COLOR_OK = (0, 255, 0)            # hijau untuk kendaraan normal
COLOR_ALERT = (0, 0, 255)         # merah untuk kendaraan di Zona B
COLOR_TEXT = (255, 255, 255)

WINDOW_NAME = "Railway CCTV - Vehicle Zone Monitor"
MAX_RECONNECT = 5                 # percobaan reconnect untuk sumber jaringan
FONT = cv2.FONT_HERSHEY_SIMPLEX


# ---------------------------------------------------------------------------
# Struktur data
# ---------------------------------------------------------------------------


@dataclass
class Detection:
    """Hasil deteksi satu kendaraan pada satu frame."""

    x1: int
    y1: int
    x2: int
    y2: int
    class_name: str
    confidence: float
    ref_point: tuple[int, int]
    alert: bool
    track_id: int | None = None
    zone: str | None = None  # "a", "b", atau None


@dataclass
class FrameStats:
    """Ringkasan jumlah kendaraan pada frame yang sedang diproses."""

    total: int = 0
    warning: int = 0   # titik acuan di Zona A
    alert: int = 0     # titik acuan di Zona B
    by_class: dict[str, int] = field(default_factory=dict)
    alert_by_class: dict[str, int] = field(default_factory=dict)


class RekapWriter:
    """Tulis rekap kendaraan per frame ke CSV dan ringkasan akhir ke JSON."""

    KOLOM = [
        "waktu",
        "detik_video",
        "kamera",
        "sumber",
        "jenis",
        "jumlah",
        "di_zona_kritis",
        "status_palang",
        "flag_pelanggaran",
    ]

    def __init__(self, path: str, ringkasan_path: str, camera: str, source: str) -> None:
        self.ringkasan_path = Path(ringkasan_path)
        self.camera = camera
        self.source = source
        self.frame = 0
        self.frame_alert = 0
        self.mulai = datetime.now().isoformat(timespec="seconds")
        self.total_per_jenis: dict[str, int] = {}
        self.alert_per_jenis: dict[str, int] = {}

        self._file = None
        self._writer: csv.DictWriter | None = None
        try:
            out = Path(path)
            out.parent.mkdir(parents=True, exist_ok=True)
            self._file = out.open("w", newline="", encoding="utf-8")
            self._writer = csv.DictWriter(self._file, fieldnames=self.KOLOM)
            self._writer.writeheader()
            print(f"[INFO] Rekap CSV   : {out}")
        except OSError as exc:
            print(f"[WARN] Gagal membuka rekap CSV {path}: {exc}")
            self._file = None
            self._writer = None

    def tulis_frame(self, stats: FrameStats, detik_video: float) -> None:
        """Tulis satu baris per jenis kendaraan yang muncul pada frame ini."""
        self.frame += 1
        if stats.alert > 0:
            self.frame_alert += 1

        waktu = datetime.now().isoformat(timespec="seconds")
        for jenis, jumlah in sorted(stats.by_class.items()):
            di_kritis = stats.alert_by_class.get(jenis, 0)
            self.total_per_jenis[jenis] = (
                self.total_per_jenis.get(jenis, 0) + jumlah
            )
            self.alert_per_jenis[jenis] = (
                self.alert_per_jenis.get(jenis, 0) + di_kritis
            )

            if self._writer is None:
                continue
            self._writer.writerow({
                "waktu": waktu,
                "detik_video": f"{detik_video:.2f}",
                "kamera": self.camera,
                "sumber": self.source,
                "jenis": jenis,
                "jumlah": jumlah,
                "di_zona_kritis": di_kritis,
                "status_palang": STATUS_BELUM_ADA,
                "flag_pelanggaran": STATUS_BELUM_ADA,
            })

        if self._file is not None and self.frame % 30 == 0:
            self._file.flush()

    def selesai(self) -> None:
        """Tutup CSV, tulis ringkasan JSON, lalu tampilkan di terminal."""
        if self._file is not None:
            self._file.close()
            self._file = None
            self._writer = None

        ringkasan = {
            "kamera": self.camera,
            "sumber": self.source,
            "mulai": self.mulai,
            "selesai": datetime.now().isoformat(timespec="seconds"),
            "frame_diproses": self.frame,
            "frame_ada_alert": self.frame_alert,
            "status_palang": STATUS_BELUM_ADA,
            "total_per_jenis": dict(sorted(self.total_per_jenis.items())),
            "alert_per_jenis": dict(sorted(self.alert_per_jenis.items())),
        }
        try:
            self.ringkasan_path.parent.mkdir(parents=True, exist_ok=True)
            self.ringkasan_path.write_text(
                json.dumps(ringkasan, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            print(f"[INFO] Rekap ringkasan: {self.ringkasan_path}")
        except OSError as exc:
            print(f"[WARN] Gagal menulis ringkasan {self.ringkasan_path}: {exc}")

        if not self.total_per_jenis:
            print("[INFO] Rekap: tidak ada kendaraan terdeteksi.")
            return
        print("[INFO] Rekap per jenis:")
        for jenis, jumlah in ringkasan["total_per_jenis"].items():
            kritis = ringkasan["alert_per_jenis"].get(jenis, 0)
            print(f"[INFO]   {jenis:12s} total {jumlah:5d} | kritis {kritis:5d}")


class EventLogger:
    """Catat event masuk zona per tracking ID dan simpan crop objek."""

    KOLOM = [
        "waktu",
        "tracking_id",
        "jenis_kendaraan",
        "zona",
        "confidence",
        "durasi_di_zona",
        "nomor_pelanggaran",
    ]

    def __init__(
        self,
        path: str = DEFAULT_EVENTS_FILE,
        crop_dir: str = DEFAULT_EVENT_DIR,
    ) -> None:
        self.path = Path(path)
        self.crop_dir = Path(crop_dir)
        self.events: list[dict] = []
        self.aktif: dict[int, dict] = {}
        self.violation_ids: set[int] = set()
        self.jumlah_pelanggaran = 0

        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.crop_dir.mkdir(parents=True, exist_ok=True)
            self._tulis_semua()
            print(f"[INFO] Event CSV     : {self.path}")
            print(f"[INFO] Crop event    : {self.crop_dir}/")
        except OSError as exc:
            print(f"[WARN] Gagal menyiapkan event {path}: {exc}")

    def _tulis_semua(self) -> None:
        """Tulis ulang seluruh event agar durasi terakhir selalu tersimpan."""
        try:
            with self.path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=self.KOLOM)
                writer.writeheader()
                for event in self.events:
                    writer.writerow({key: event.get(key, "") for key in self.KOLOM})
        except OSError as exc:
            print(f"[WARN] Gagal menulis {self.path}: {exc}")

    @staticmethod
    def _tutup(event: dict, detik_video: float) -> None:
        """Isi durasi saat objek keluar zona atau hilang."""
        durasi = max(0.0, detik_video - event["_mulai"])
        event["durasi_di_zona"] = f"{durasi:.2f}"

    def _simpan_crop(
        self, frame: np.ndarray, det: Detection, track_id: int, kamera: str
    ) -> None:
        """Simpan crop bounding box saat objek pertama kali masuk zona."""
        x1, y1 = max(det.x1, 0), max(det.y1, 0)
        x2 = min(det.x2, frame.shape[1])
        y2 = min(det.y2, frame.shape[0])
        if x2 <= x1 or y2 <= y1:
            return
        crop = frame[y1:y2, x1:x2]
        if crop.size == 0:
            return

        aman = "".join(
            char if char.isalnum() or char in ("-", "_") else "_" for char in kamera
        )
        cap = datetime.now().strftime("%Y%m%dT%H%M%S_%f")
        nama = f"{aman}_id{track_id}_{det.zone}_{cap}.jpg"
        try:
            cv2.imwrite(str(self.crop_dir / nama), crop)
        except cv2.error as exc:
            print(f"[WARN] Gagal menyimpan crop event: {exc}")

    def proses(
        self,
        detections: list[Detection],
        frame: np.ndarray,
        detik_video: float,
        kamera: str,
    ) -> None:
        """Buka event baru saat masuk zona, tutup saat keluar atau hilang."""
        terlihat: set[int] = set()

        for det in detections:
            if det.track_id is None:
                continue

            track_id = det.track_id
            terlihat.add(track_id)
            aktif = self.aktif.get(track_id)

            if aktif is not None and aktif["_zone"] != det.zone:
                self._tutup(aktif, detik_video)
                del self.aktif[track_id]
                aktif = None

            if aktif is None and det.zone is not None:
                nomor_pelanggaran: int | str = ""
                if det.zone == "b" and track_id not in self.violation_ids:
                    self.violation_ids.add(track_id)
                    self.jumlah_pelanggaran += 1
                    nomor_pelanggaran = self.jumlah_pelanggaran

                event = {
                    "waktu": datetime.now().isoformat(timespec="seconds"),
                    "tracking_id": track_id,
                    "jenis_kendaraan": det.class_name,
                    "zona": det.zone.upper(),
                    "confidence": f"{det.confidence:.3f}",
                    "durasi_di_zona": "",
                    "nomor_pelanggaran": nomor_pelanggaran,
                    "_zone": det.zone,
                    "_mulai": detik_video,
                    "_terakhir": detik_video,
                }
                self.events.append(event)
                self.aktif[track_id] = event
                self._simpan_crop(frame, det, track_id, kamera)
                self._tulis_semua()

        for track_id, event in list(self.aktif.items()):
            if track_id not in terlihat:
                self._tutup(event, event["_terakhir"])
                del self.aktif[track_id]
                self._tulis_semua()
            else:
                event["_terakhir"] = detik_video

    def selesai(self) -> None:
        """Tutup event yang masih aktif saat program berhenti."""
        if self.aktif:
            for event in self.aktif.values():
                self._tutup(event, event["_terakhir"])
            self.aktif.clear()
            self._tulis_semua()
        print(f"[INFO] Event masuk zona : {len(self.events)}")
        print(f"[INFO] Pelanggaran (B)   : {self.jumlah_pelanggaran}")


# ---------------------------------------------------------------------------
# Utilitas sumber video
# ---------------------------------------------------------------------------


def is_network_source(source: str) -> bool:
    """True bila sumber berupa stream jaringan (RTSP/HTTP), bukan file lokal."""
    return isinstance(source, str) and source.lower().startswith(
        ("rtsp://", "http://", "https://")
    )


def open_capture(source: str) -> cv2.VideoCapture:
    """
    Buka sumber video.

    - "0", "1", ...        -> index kamera (webcam / capture card)
    - path file .mov/.mp4  -> file video
    - rtsp:// / http://    -> stream kamera IP
    """
    src: int | str = int(source) if source.isdigit() else source
    network = is_network_source(source)

    if network:
        cap = cv2.VideoCapture(src, cv2.CAP_FFMPEG)
        # Buffer kecil = latency lebih rendah untuk stream langsung.
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    else:
        cap = cv2.VideoCapture(src)

    if not cap.isOpened():
        hint = (
            "Periksa URL, kredensial, dan koneksi jaringan."
            if network
            else "Periksa path file dan index kamera."
        )
        raise SystemExit(f"[ERROR] Gagal membuka sumber video: {source}. {hint}")
    return cap


def resize_frame(frame: np.ndarray, target_width: int) -> np.ndarray:
    """Perkecil frame ke lebar target (menjaga aspek rasio).

    Frame kecil tidak diperbesar agar tidak membuang waktu inference.
    """
    if target_width <= 0:
        return frame
    h, w = frame.shape[:2]
    if w <= target_width:
        return frame
    scale = target_width / w
    return cv2.resize(
        frame, (target_width, int(round(h * scale))), interpolation=cv2.INTER_AREA
    )


def create_writer(path: str, fps: float, frame: np.ndarray) -> cv2.VideoWriter | None:
    """Buat VideoWriter untuk menyimpan video hasil anotasi."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    h, w = frame.shape[:2]
    writer = cv2.VideoWriter(
        str(out), cv2.VideoWriter_fourcc(*"mp4v"), max(fps, 1.0), (w, h)
    )
    if not writer.isOpened():
        print(f"[WARN] Gagal membuat file video: {out}")
        return None
    print(f"[INFO] Merekam video hasil ke: {out}")
    return writer


# ---------------------------------------------------------------------------
# Geometri zona
# ---------------------------------------------------------------------------


def normalized_to_pixels(
    points: np.ndarray, width: int, height: int
) -> np.ndarray:
    """Konversi polygon ternormalisasi (0-1) ke koordinat piksel."""
    scaled = points * np.array([width, height], dtype=np.float32)
    return np.round(scaled).astype(np.int32).reshape(-1, 1, 2)


def bottom_center(x1: int, y1: int, x2: int, y2: int) -> tuple[int, int]:
    """Titik acuan kendaraan: tengah bagian bawah bounding box."""
    return (int((x1 + x2) / 2), int(y2))


def point_in_polygon(point: tuple[int, int], polygon: np.ndarray) -> bool:
    """True bila titik berada di dalam atau tepat pada tepi polygon."""
    return (
        cv2.pointPolygonTest(
            polygon, (float(point[0]), float(point[1])), measureDist=False
        )
        >= 0
    )


# ---------------------------------------------------------------------------
# Penggambaran
# ---------------------------------------------------------------------------


def draw_text_with_background(
    frame: np.ndarray,
    text: str,
    x: int,
    y: int,
    background: tuple[int, int, int],
    scale: float = 0.55,
    text_color: tuple[int, int, int] = COLOR_TEXT,
) -> None:
    """Tulis teks dengan latar solid agar tetap terbaca di semua kondisi."""
    (tw, th), baseline = cv2.getTextSize(text, FONT, scale, 1)
    y = max(y, th + baseline + 4)
    x = min(max(x, 0), max(frame.shape[1] - tw - 8, 0))
    cv2.rectangle(
        frame, (x, y - th - baseline - 2), (x + tw + 6, y + 2), background, -1
    )
    cv2.putText(
        frame,
        text,
        (x + 3, y - baseline),
        FONT,
        scale,
        text_color,
        1,
        cv2.LINE_AA,
    )


def draw_zone(
    frame: np.ndarray,
    polygon: np.ndarray,
    color: tuple[int, int, int],
    label: str,
    alpha: float = 0.15,
) -> None:
    """Gambar polygon zona: isi semi-transparan + garis tepi + label."""
    overlay = frame.copy()
    cv2.fillPoly(overlay, [polygon], color)
    cv2.addWeighted(overlay, alpha, frame, 1.0 - alpha, 0, dst=frame)
    cv2.polylines(
        frame, [polygon], isClosed=True, color=color, thickness=2, lineType=cv2.LINE_AA
    )

    x, y = int(polygon[0][0][0]), int(polygon[0][0][1])
    draw_text_with_background(frame, label, x + 8, y + 26, background=color, scale=0.6)


def draw_detection(frame: np.ndarray, det: Detection) -> None:
    """Gambar bbox, label kelas/conf/ID, dan titik acuan satu objek."""
    if det.zone == "b":
        color = COLOR_ALERT
        thickness = 3
    elif det.zone == "a":
        color = COLOR_ZONE_A
        thickness = 2
    else:
        color = COLOR_OK
        thickness = 2

    identitas = f"ID:{det.track_id}" if det.track_id is not None else "ID:-"
    label = f"{det.class_name} {det.confidence:.2f} {identitas}"

    cv2.rectangle(frame, (det.x1, det.y1), (det.x2, det.y2), color, thickness)
    draw_text_with_background(frame, label, det.x1, det.y1 - 4, background=color)

    # Titik acuan (bottom-center) diberi penanda agar mudah diperiksa.
    cv2.circle(frame, det.ref_point, 4, color, -1, cv2.LINE_AA)
    cv2.circle(frame, det.ref_point, 6, (0, 0, 0), 1, cv2.LINE_AA)


def draw_alert_banner(frame: np.ndarray, alert_count: int) -> None:
    """Banner merah di bagian atas layar saat ada kendaraan di Zona B."""
    if alert_count <= 0:
        return

    text = f"ALERT - {alert_count} KENDARAAN DI ZONA B"
    scale = 0.75
    (tw, th), baseline = cv2.getTextSize(text, FONT, scale, 2)
    box_w = tw + 30
    x0 = max((frame.shape[1] - box_w) // 2, 0)
    cv2.rectangle(frame, (x0, 8), (x0 + box_w, 8 + th + baseline + 12), COLOR_ALERT, -1)
    cv2.putText(
        frame, text, (x0 + 15, 8 + th + 6), FONT, scale, COLOR_TEXT, 2, cv2.LINE_AA
    )


def draw_hud(
    frame: np.ndarray,
    stats: FrameStats,
    fps: float,
    preset: str,
    *,
    recording: bool = False,
    pelanggaran: int = 0,
    obstruction: bool = False,
) -> None:
    """Panel kanan atas, status zona, LIVE/REC, dan jumlah pelanggaran."""
    status = "OBSTRUCTION" if obstruction else "CLEAR"
    status_color = COLOR_ALERT if obstruction else COLOR_OK

    lines = [
        (f"Preset: {preset}", COLOR_TEXT),
        (f"FPS: {fps:5.1f}", COLOR_TEXT),
        (f"Kendaraan: {stats.total}", COLOR_TEXT),
        (f"Warning (A): {stats.warning}", COLOR_ZONE_A),
        (f"Critical (B): {stats.alert}", COLOR_ZONE_B),
        (f"Status: {status}", status_color),
        (f"Pelanggaran: {pelanggaran}", COLOR_ALERT),
    ]

    scale = 0.55
    sizes = [cv2.getTextSize(t, FONT, scale, 1) for t, _ in lines]
    line_h = max(th + base for (_, th), base in sizes) + 6
    panel_w = max(tw for (tw, _), _ in sizes) + 20
    panel_h = line_h * len(lines) + 12
    x0 = max(frame.shape[1] - panel_w - 10, 0)
    y0 = 10

    overlay = frame.copy()
    cv2.rectangle(overlay, (x0, y0), (x0 + panel_w, y0 + panel_h), (0, 0, 0), -1)
    cv2.addWeighted(overlay, 0.55, frame, 0.45, 0, dst=frame)

    y = y0 + 8 + max(th for (_, th), _ in sizes)
    for text, color in lines:
        cv2.putText(frame, text, (x0 + 10, y), FONT, scale, color, 1, cv2.LINE_AA)
        y += line_h

    if recording:
        cv2.circle(frame, (16, 22), 6, COLOR_ALERT, -1, cv2.LINE_AA)
        draw_text_with_background(
            frame, "REC", 28, 27, (0, 0, 0), scale=0.6, text_color=COLOR_ALERT
        )
    draw_text_with_background(frame, "LIVE", 10, 56, (0, 0, 0), scale=0.6)


# ---------------------------------------------------------------------------
# Kalibrasi zona (klik titik pada frame)
# ---------------------------------------------------------------------------


class ZoneCollector:
    """Menampung titik klik untuk dua polygon saat kalibrasi."""

    def __init__(self) -> None:
        self.zones: dict[str, list[tuple[int, int]]] = {"a": [], "b": []}
        self.pending: list[tuple[int, int]] = []
        self.active = "b"  # Zona B (merah, area rel) dikalibrasi lebih dulu.

    def seed(
        self,
        zone_a_norm: list[list[float]] | None,
        zone_b_norm: list[list[float]] | None,
        width: int,
        height: int,
    ) -> None:
        """Isi titik awal dari hasil auto-suggest agar bisa diedit pengguna."""
        def to_pixels(points: list[list[float]] | None) -> list[tuple[int, int]]:
            if not points:
                return []
            array = np.asarray(points, dtype=np.float32).reshape(-1, 2)
            array[:, 0] *= width
            array[:, 1] *= height
            return [
                (
                    int(np.clip(round(x), 0, width - 1)),
                    int(np.clip(round(y), 0, height - 1)),
                )
                for x, y in array
            ]

        self.zones["a"] = to_pixels(zone_a_norm)
        self.zones["b"] = to_pixels(zone_b_norm)
        self.active = "b"
        self.pending = list(self.zones["b"])

    def on_mouse(self, event: int, x: int, y: int, flags: int, param: object) -> None:
        if event == cv2.EVENT_LBUTTONDOWN:
            self.pending.append((x, y))

    def switch(self, name: str) -> None:
        """Pindah zona aktif sambil menyimpan titik yang sudah diklik."""
        self.zones[self.active] = list(self.pending)
        self.active = name
        self.pending = list(self.zones[name])

    def undo(self) -> None:
        if self.pending:
            self.pending.pop()

    def reset(self) -> None:
        self.pending = []
        self.zones[self.active] = []

    def commit(self) -> bool:
        """Simpan titik aktif. True bila kedua zona punya minimal 3 titik."""
        self.zones[self.active] = list(self.pending)
        return all(len(points) >= 3 for points in self.zones.values())


def normalize_clicked_points(
    points: list[tuple[int, int]], width: int, height: int
) -> list[list[float]]:
    """Ubah titik piksel hasil klik menjadi koordinat ternormalisasi 0-1."""
    return [
        [round(x / width, 4), round(y / height, 4)]
        for x, y in points
    ]


def zone_key_from_name(name: object) -> str | None:
    """Petakan nama kelas model segmentasi ke kunci zona a atau b."""
    normalized = str(name).strip().lower().replace("-", "_").replace(" ", "_")
    for key, aliases in ZONE_NAME_ALIASES.items():
        if normalized in aliases:
            return key
    return None


def simplify_polygon(
    points: np.ndarray, max_points: int = MAX_SUGGESTED_POINTS
) -> np.ndarray:
    """Sederhanakan polygon mask menjadi maksimal `max_points` titik."""
    array = np.asarray(points, dtype=np.float32).reshape(-1, 2)
    if len(array) < 3:
        return np.empty((0, 2), dtype=np.float32)

    contour = array.reshape(-1, 1, 2)
    epsilon = 0.005 * cv2.arcLength(contour, True)
    for _ in range(12):
        approx = cv2.approxPolyDP(contour, epsilon, True).reshape(-1, 2)
        if 3 <= len(approx) <= max_points:
            return approx
        if len(approx) < 3:
            break
        epsilon *= 1.5

    count = min(max_points, len(array))
    if count < 3:
        return np.empty((0, 2), dtype=np.float32)
    index = np.linspace(0, len(array) - 1, count, dtype=np.int32)
    return array[index]


def polygon_from_mask(mask: np.ndarray) -> np.ndarray:
    """Ambil kontur terbesar dari mask biner sebagai polygon."""
    array = np.asarray(mask)
    if hasattr(array, "detach"):
        array = array.detach().cpu().numpy()
    binary = (array > 0.5).astype(np.uint8) * 255
    contours, _ = cv2.findContours(
        binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
    )
    if not contours:
        return np.empty((0, 2), dtype=np.float32)
    largest = max(contours, key=cv2.contourArea)
    if cv2.contourArea(largest) <= 0:
        return np.empty((0, 2), dtype=np.float32)
    return largest.reshape(-1, 2).astype(np.float32)


def _class_name(model: object, class_id: int) -> str:
    """Ambil nama kelas dari objek model Ultralytics."""
    names = getattr(model, "names", {})
    if isinstance(names, dict):
        return str(names.get(class_id, class_id))
    if isinstance(names, (list, tuple)) and class_id < len(names):
        return str(names[class_id])
    return str(class_id)


def track_id_from_box(box: object) -> int | None:
    """Ambil tracking ID dari box hasil model.track, bila tersedia."""
    raw = getattr(box, "id", None)
    if raw is None:
        return None
    try:
        return int(np.asarray(raw).reshape(-1)[0].item())
    except (IndexError, TypeError, ValueError):
        return None


def _mask_polygon(result: object, index: int) -> np.ndarray:
    """Ambil polygon satu mask dari Results Ultralytics."""
    masks = getattr(result, "masks", None)
    if masks is None:
        return np.empty((0, 2), dtype=np.float32)

    try:
        xy_list = getattr(masks, "xy", None)
        if xy_list is not None and index < len(xy_list):
            polygon = np.asarray(xy_list[index], dtype=np.float32).reshape(-1, 2)
            if len(polygon) >= 3:
                return polygon
    except (TypeError, ValueError):
        pass

    try:
        data = getattr(masks, "data", None)
        if data is not None and index < len(data):
            return polygon_from_mask(data[index])
    except (TypeError, ValueError):
        pass

    return np.empty((0, 2), dtype=np.float32)


def _zone_candidates_from_result(
    result: object, seg_model: object
) -> dict[str, list[tuple[float, float, np.ndarray]]]:
    """Kumpulkan mask per zona dari satu hasil Ultralytics."""
    candidates: dict[str, list[tuple[float, float, np.ndarray]]] = {"a": [], "b": []}
    boxes = getattr(result, "boxes", None)
    masks = getattr(result, "masks", None)
    if boxes is None or masks is None or len(boxes) == 0:
        return candidates

    for index in range(len(boxes)):
        box = boxes[index]
        class_id = int(box.cls[0])
        score = float(box.conf[0])
        key = zone_key_from_name(_class_name(seg_model, class_id))
        if key is None:
            continue

        polygon = _mask_polygon(result, index)
        if len(polygon) < 3:
            continue
        area = abs(cv2.contourArea(polygon.reshape(-1, 1, 2)))
        if area <= 0:
            continue
        candidates[key].append((area, score, polygon))
    return candidates


def _candidate_zone_count(
    candidates: dict[str, list[tuple[float, float, np.ndarray]]]
) -> int:
    """Jumlah zona yang punya minimal satu kandidat mask."""
    return sum(1 for key in ("a", "b") if candidates[key])


def suggest_zones_from_frame(
    frame: np.ndarray,
    seg_model: object,
    conf: float,
    imgsz: int,
) -> tuple[list[list[float]] | None, list[list[float]] | None] | None:
    """Usulkan Zona A/B dari mask segmentasi pada satu frame."""
    def predict_candidates(
        score: float, size: int
    ) -> dict[str, list[tuple[float, float, np.ndarray]]]:
        results = seg_model.predict(frame, imgsz=size, conf=score, verbose=False)
        if not results:
            return {"a": [], "b": []}
        return _zone_candidates_from_result(results[0], seg_model)

    candidates = predict_candidates(conf, imgsz)
    if _candidate_zone_count(candidates) < 2 and conf > MIN_AUTO_CONF:
        fallback = predict_candidates(MIN_AUTO_CONF, imgsz)
        if _candidate_zone_count(fallback) > _candidate_zone_count(candidates):
            print(
                f"[INFO] Auto-suggest: fallback conf {MIN_AUTO_CONF:.2f} "
                "karena mask belum lengkap."
            )
            candidates = fallback

    if _candidate_zone_count(candidates) < 2 and imgsz > MIN_AUTO_IMGSZ:
        fallback = predict_candidates(MIN_AUTO_CONF, MIN_AUTO_IMGSZ)
        if _candidate_zone_count(fallback) > _candidate_zone_count(candidates):
            print(
                f"[INFO] Auto-suggest: fallback imgsz {MIN_AUTO_IMGSZ} "
                "karena mask belum lengkap."
            )
            candidates = fallback

    if _candidate_zone_count(candidates) == 0:
        print("[WARN] Auto-suggest: tidak ada mask kendaraan/area yang terdeteksi.")
        return None

    h, w = frame.shape[:2]
    suggested: dict[str, list[list[float]]] = {}
    for key in ("a", "b"):
        if not candidates[key]:
            print(f"[WARN] Auto-suggest: kelas zona {key.upper()} tidak terdeteksi.")
            continue
        _, score, polygon = max(candidates[key], key=lambda item: (item[0], item[1]))
        simplified = simplify_polygon(polygon)
        if len(simplified) < 3:
            print(f"[WARN] Auto-suggest: polygon zona {key.upper()} terlalu sederhana.")
            continue
        pixels = [
            (
                int(np.clip(round(x), 0, w - 1)),
                int(np.clip(round(y), 0, h - 1)),
            )
            for x, y in simplified
        ]
        suggested[key] = normalize_clicked_points(pixels, w, h)
        print(
            f"[INFO] Auto-suggest zona {key.upper()}: "
            f"{len(pixels)} titik, conf {score:.2f}"
        )

    if not suggested:
        return None
    return suggested.get("a"), suggested.get("b")


def draw_calibration_preview(
    frame: np.ndarray,
    collector: ZoneCollector,
    camera: str,
    auto_suggested: bool = False,
) -> np.ndarray:
    """Tampilkan frame dengan polygon yang sedang dikalibrasi."""
    preview = frame.copy()

    for name, color in (("a", COLOR_ZONE_A), ("b", COLOR_ZONE_B)):
        points = list(collector.zones[name])
        if name == collector.active:
            points = list(collector.pending)

        if not points:
            continue

        array = np.array(points, dtype=np.int32).reshape(-1, 1, 2)
        if len(points) >= 3:
            overlay = preview.copy()
            cv2.fillPoly(overlay, [array], color)
            cv2.addWeighted(overlay, 0.18, preview, 0.82, 0, dst=preview)
            cv2.polylines(
                preview, [array], True, color, 2, cv2.LINE_AA
            )

        for index, (x, y) in enumerate(points, start=1):
            cv2.circle(preview, (x, y), 5, color, -1, cv2.LINE_AA)
            cv2.putText(
                preview,
                str(index),
                (x + 7, y - 7),
                FONT,
                0.45,
                COLOR_TEXT,
                1,
                cv2.LINE_AA,
            )

    active_name = "ZONA B - MERAH (AREA REL)" if collector.active == "b" \
        else "ZONA A - KUNING (AREA PENDEKATAN)"
    active_color = COLOR_ZONE_B if collector.active == "b" else COLOR_ZONE_A
    count_a = len(collector.pending) if collector.active == "a" else len(collector.zones["a"])
    count_b = len(collector.pending) if collector.active == "b" else len(collector.zones["b"])

    instructions = [
        (f"KALIBRASI ZONA - {camera}", COLOR_TEXT),
    ]
    if auto_suggested:
        instructions.append(("Auto-suggest aktif - periksa titik", COLOR_ZONE_A))
    instructions.extend([
        (f"Aktif: {active_name}", active_color),
        ("Klik kiri = tambah titik", COLOR_TEXT),
        ("A / B = pindah zona", COLOR_TEXT),
        ("Enter / S = simpan", COLOR_TEXT),
        ("U = undo | R = reset zona aktif", COLOR_TEXT),
        ("Q / ESC = keluar tanpa simpan", COLOR_TEXT),
        (f"Titik: A={count_a} B={count_b}", COLOR_TEXT),
    ])
    y = 14
    for text, color in instructions:
        draw_text_with_background(preview, text, 10, y, background=(0, 0, 0), scale=0.5, text_color=color)
        y += 22
    return preview


def calibrate_zones(
    source: str,
    camera: str,
    zones_file: str,
    width: int,
    frame_index: int,
    seg_model_path: str | None = None,
    seg_conf: float = DEFAULT_SEG_CONF,
    seg_imgsz: int = DEFAULT_SEG_IMGSZ,
) -> None:
    """Kalibrasi polygon Zona A/B lewat klik mouse pada satu frame."""
    cap = open_capture(source)
    cap.set(cv2.CAP_PROP_POS_FRAMES, max(frame_index, 0))
    ok, frame = cap.read()
    if not ok:
        # Untuk stream jaringan, seeking sering gagal. Coba frame pertama.
        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        ok, frame = cap.read()
    cap.release()
    if not ok:
        raise SystemExit("[ERROR] Tidak ada frame yang bisa dipakai untuk kalibrasi.")

    frame = resize_frame(frame, width)
    h, w = frame.shape[:2]
    source_match = source if is_network_source(source) else Path(source).name

    suggested = None
    if seg_model_path:
        if not Path(seg_model_path).exists():
            raise SystemExit(
                f"[ERROR] Model segmentasi tidak ditemukan: {seg_model_path}. "
                "Latih dulu dengan train_rail_seg.py atau pakai --zones manual."
            )
        print(f"[INFO] Model segmentasi: {seg_model_path}")
        seg_model = YOLO(seg_model_path)
        suggested = suggest_zones_from_frame(frame, seg_model, seg_conf, seg_imgsz)

    collector = ZoneCollector()
    if suggested is not None:
        collector.seed(suggested[0], suggested[1], w, h)
    cv2.namedWindow(WINDOW_NAME)
    cv2.setMouseCallback(WINDOW_NAME, collector.on_mouse)

    print(f"[INFO] Kalibrasi kamera: {camera}")
    print("[INFO] Klik titik Zona B (merah, area rel), lalu tekan A untuk Zona A.")
    print("[INFO] Enter/S = simpan, U = undo, R = reset, Q = keluar.")
    if suggested is not None:
        print("[INFO] Auto-suggest aktif. Periksa titik, lalu simpan bila sudah tepat.")

    try:
        while True:
            preview = draw_calibration_preview(
                frame, collector, camera, auto_suggested=suggested is not None
            )
            cv2.imshow(WINDOW_NAME, preview)
            key = cv2.waitKey(1) & 0xFF

            if key in (ord("a"), ord("A")):
                collector.switch("a")
            elif key in (ord("b"), ord("B")):
                collector.switch("b")
            elif key in (ord("u"), ord("U")):
                collector.undo()
            elif key in (ord("r"), ord("R")):
                collector.reset()
            elif key in (13, 10, ord("s"), ord("S")):
                if not collector.commit():
                    print("[WARN] Zona A dan B masing-masing butuh minimal 3 titik.")
                    continue
                zone_a_norm = normalize_clicked_points(collector.zones["a"], w, h)
                zone_b_norm = normalize_clicked_points(collector.zones["b"], w, h)
                save_zone_entry(
                    zones_file, camera, source, source_match,
                    zone_a_norm, zone_b_norm,
                )
                break
            elif key in (27, ord("q"), ord("Q")):
                print("[INFO] Kalibrasi dibatalkan.")
                break
    finally:
        cv2.destroyAllWindows()


# ---------------------------------------------------------------------------
# Pemrosesan frame
# ---------------------------------------------------------------------------


def process_frame(
    frame: np.ndarray,
    model: YOLO,
    conf: float,
    imgsz: int,
    zones_a_norm: list[np.ndarray],
    zones_b_norm: list[np.ndarray],
    *,
    event_logger: EventLogger | None = None,
    detik_video: float = 0.0,
    kamera: str = "",
) -> FrameStats:
    """
    Deteksi + tracking objek pada satu frame, uji zona, gambar overlay, catat event.

    Frame dimodifikasi langsung (in-place) dan ringkasan dikembalikan.
    """
    stats = FrameStats()
    h, w = frame.shape[:2]

    zone_a = [normalized_to_pixels(poly, w, h) for poly in zones_a_norm]
    zone_b = [normalized_to_pixels(poly, w, h) for poly in zones_b_norm]

    # Inference pada frame bersih (belum ada overlay). persist=True menjaga ID.
    results = model.track(
        frame,
        imgsz=imgsz,
        conf=conf,
        classes=list(VEHICLE_CLASSES),
        tracker=TRACKER,
        persist=True,
        verbose=False,
    )

    detections: list[Detection] = []
    for result in results:
        for box in result.boxes:
            x1, y1, x2, y2 = (int(v) for v in box.xyxy[0].tolist())
            cls_id = int(box.cls[0])
            score = float(box.conf[0])
            class_name = VEHICLE_CLASSES.get(cls_id, str(cls_id))
            track_id = track_id_from_box(box)

            ref_point = bottom_center(x1, y1, x2, y2)
            in_zone_b = any(
                point_in_polygon(ref_point, poly) for poly in zone_b
            )
            in_zone_a = any(
                point_in_polygon(ref_point, poly) for poly in zone_a
            )

            # Zona B diprioritaskan bila titik masuk dua polygon.
            if in_zone_b:
                zone = "b"
                stats.alert += 1
            elif in_zone_a:
                zone = "a"
                stats.warning += 1
            else:
                zone = None
            stats.total += 1

            stats.by_class[class_name] = stats.by_class.get(class_name, 0) + 1
            if in_zone_b:
                stats.alert_by_class[class_name] = (
                    stats.alert_by_class.get(class_name, 0) + 1
                )

            detections.append(
                Detection(
                    x1=x1,
                    y1=y1,
                    x2=x2,
                    y2=y2,
                    class_name=class_name,
                    confidence=score,
                    ref_point=ref_point,
                    alert=in_zone_b,
                    track_id=track_id,
                    zone=zone,
                )
            )

    # Event dicatat sebelum overlay supaya crop berasal dari frame bersih.
    if event_logger is not None:
        event_logger.proses(detections, frame, detik_video, kamera)

    # Gambar zona lebih dulu agar bounding box tetap terlihat jelas.
    for index, poly in enumerate(zone_a, start=1):
        label = "ZONA A - WARNING" if len(zone_a) == 1 \
            else f"ZONA A - WARNING {index}"
        draw_zone(frame, poly, COLOR_ZONE_A, label)
    for index, poly in enumerate(zone_b, start=1):
        label = "ZONA B - CRITICAL" if len(zone_b) == 1 \
            else f"ZONA B - CRITICAL {index}"
        draw_zone(frame, poly, COLOR_ZONE_B, label)

    for det in detections:
        draw_detection(frame, det)

    draw_alert_banner(frame, stats.alert)
    return stats


# ---------------------------------------------------------------------------
# Program utama
# ---------------------------------------------------------------------------


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Deteksi kendaraan di zona virtual perlintasan kereta api.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
        epilog=(
            "Contoh:\n"
            "  python railway_cctv.py\n"
            "  python railway_cctv.py --source videos/yt_Z3pCcfNjZu0.mp4 --save\n"
            "  python railway_cctv.py --source video.mov --preset default\n"
            "  python railway_cctv.py --source CAM1.mp4 --calibrate --camera CAM1\n"
            "  python railway_cctv.py --source CAM1.mp4 --auto-zones --camera CAM1\n"
            "  python railway_cctv.py --source CAM1.mp4 --camera CAM1 --save\n"
            '  python railway_cctv.py --source "rtsp://user:pass@10.0.0.5:554/Streaming/Channels/101" --camera CAM1\n'
        ),
    )
    parser.add_argument(
        "--source",
        default=SOURCE,
        help="Path video, index kamera (0, 1, ...), atau URL RTSP/HTTP",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Bobot YOLO Ultralytics")
    parser.add_argument(
        "--conf", type=float, default=DEFAULT_CONF, help="Ambang confidence deteksi"
    )
    parser.add_argument(
        "--imgsz",
        type=int,
        default=DEFAULT_IMG_SIZE,
        help="Ukuran inference YOLO; naikkan ke 1280 bila objek kecil terlewat",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=DEFAULT_PROCESS_WIDTH,
        help="Lebar frame untuk diproses; 0 = resolusi asli (lebih lambat)",
    )
    parser.add_argument(
        "--save", action="store_true", help="Simpan video hasil anotasi ke --output"
    )
    parser.add_argument(
        "--output", default=DEFAULT_OUTPUT, help="Path file video hasil anotasi"
    )
    parser.add_argument(
        "--rekap",
        default=DEFAULT_REKAP_FILE,
        help="Path CSV rekap kendaraan per jenis",
    )
    parser.add_argument(
        "--rekap-ringkasan",
        default=DEFAULT_REKAP_RINGKASAN,
        help="Path JSON ringkasan total per jenis",
    )
    parser.add_argument(
        "--events",
        default=DEFAULT_EVENTS_FILE,
        help="Path CSV event masuk zona per tracking ID",
    )
    parser.add_argument(
        "--events-dir",
        default=DEFAULT_EVENT_DIR,
        help="Folder crop objek saat masuk zona",
    )
    parser.add_argument(
        "--no-show",
        action="store_true",
        help="Jangan buka jendela video (untuk server headless)",
    )
    parser.add_argument(
        "--loop", action="store_true", help="Ulangi video file dari awal setelah selesai"
    )
    parser.add_argument(
        "--preset",
        default="auto",
        help="Preset zona (auto, default, shorts, hunting, pramuka, motor_palang)",
    )
    parser.add_argument(
        "--list-presets", action="store_true", help="Tampilkan daftar preset lalu keluar"
    )
    parser.add_argument(
        "--calibrate",
        action="store_true",
        help="Mode klik titik untuk membuat polygon zona baru",
    )
    parser.add_argument(
        "--camera",
        default=None,
        help="ID kamera di zones.json, misalnya CAM1 (default untuk kalibrasi: CAM1)",
    )
    parser.add_argument(
        "--zones",
        default=DEFAULT_ZONES_FILE,
        help="File JSON berisi zona hasil kalibrasi per kamera",
    )
    parser.add_argument(
        "--frame-index",
        type=int,
        default=0,
        help="Nomor frame yang dipakai saat --calibrate (0 = frame pertama)",
    )
    parser.add_argument(
        "--auto-zones",
        action="store_true",
        help="Usulkan zona dari segmentasi, lalu setujui di jendela kalibrasi",
    )
    parser.add_argument(
        "--seg-model",
        default=DEFAULT_SEG_MODEL,
        help="Bobot model segmentasi area rel untuk --auto-zones",
    )
    parser.add_argument(
        "--seg-conf",
        type=float,
        default=DEFAULT_SEG_CONF,
        help="Ambang confidence mask segmentasi",
    )
    parser.add_argument(
        "--seg-imgsz",
        type=int,
        default=DEFAULT_SEG_IMGSZ,
        help="Ukuran inference model segmentasi",
    )

    args = parser.parse_args()
    if args.auto_zones:
        args.calibrate = True
    if args.list_presets:
        for name, data in ZONE_PRESETS.items():
            print(f"{name:14s} {data['title']}")
        raise SystemExit(0)
    return args


def main() -> None:
    args = parse_args()

    if args.calibrate:
        camera = args.camera or "CAM1"
        seg_model_path = args.seg_model if args.auto_zones else None
        calibrate_zones(
            args.source,
            camera,
            args.zones,
            args.width,
            args.frame_index,
            seg_model_path=seg_model_path,
            seg_conf=args.seg_conf,
            seg_imgsz=args.seg_imgsz,
        )
        return

    if args.no_show and not args.save:
        print("[WARN] --no-show tanpa --save: video tidak ditampilkan maupun disimpan.")

    preset = resolve_preset(args.preset, args.source)
    zone_a_arr, zone_b_arr = get_zone_arrays(preset)
    zones_a_norm = [zone_a_arr]
    zones_b_norm = [zone_b_arr]
    zone_label = f"{preset} - {ZONE_PRESETS[preset]['title']}"
    zone_source = "preset bawaan"

    config_zones = select_zones_from_config(
        load_zones_config(args.zones), args.camera, args.source
    )
    if config_zones is not None:
        zone_label, zones_a_norm, zones_b_norm = config_zones
        zone_source = args.zones

    if args.camera:
        camera_id = args.camera
    elif is_network_source(args.source) or args.source.isdigit():
        camera_id = "CAM1"
    else:
        camera_id = Path(args.source).stem

    print(f"[INFO] Model  : {args.model}")
    print(f"[INFO] Sumber : {args.source}")
    print(f"[INFO] Kamera : {camera_id}")
    print(f"[INFO] Zona   : {zone_label} ({zone_source})")

    model = YOLO(args.model)
    cap = open_capture(args.source)

    source_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    if not np.isfinite(source_fps) or source_fps <= 0:
        source_fps = 25.0

    network = is_network_source(args.source)
    writer: cv2.VideoWriter | None = None
    rekap = RekapWriter(
        args.rekap, args.rekap_ringkasan, camera_id, args.source
    )
    events = EventLogger(args.events, args.events_dir)

    fps_smooth = 0.0
    last_time = time.perf_counter()
    frames_processed = 0
    frames_with_alert = 0
    reconnects = 0

    try:
        while True:
            ok, frame = cap.read()

            if not ok:
                # Stream jaringan terputus -> coba sambung ulang.
                if network and reconnects < MAX_RECONNECT:
                    reconnects += 1
                    print(
                        f"[WARN] Gagal membaca frame, reconnect "
                        f"{reconnects}/{MAX_RECONNECT}..."
                    )
                    cap.release()
                    time.sleep(1.0)
                    cap = open_capture(args.source)
                    continue
                # Video file selesai -> ulangi bila diminta.
                if args.loop and not network:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    continue
                break
            reconnects = 0

            frame = resize_frame(frame, args.width)
            detik_video = frames_processed / source_fps
            stats = process_frame(
                frame,
                model,
                args.conf,
                args.imgsz,
                zones_a_norm,
                zones_b_norm,
                event_logger=events,
                detik_video=detik_video,
                kamera=camera_id,
            )

            # Hitung FPS dengan smoothing eksponensial agar angka stabil.
            now = time.perf_counter()
            delta = now - last_time
            last_time = now
            if delta > 0:
                instant_fps = 1.0 / delta
                fps_smooth = (
                    instant_fps
                    if fps_smooth == 0.0
                    else 0.9 * fps_smooth + 0.1 * instant_fps
                )

            draw_hud(
                frame,
                stats,
                fps_smooth,
                zone_label,
                recording=args.save,
                pelanggaran=events.jumlah_pelanggaran,
                obstruction=stats.alert > 0,
            )
            rekap.tulis_frame(stats, detik_video)

            frames_processed += 1
            if stats.alert > 0:
                frames_with_alert += 1

            if args.save:
                if writer is None:
                    writer = create_writer(args.output, source_fps, frame)
                if writer is not None:
                    writer.write(frame)

            if not args.no_show:
                cv2.imshow(WINDOW_NAME, frame)
                key = cv2.waitKey(1) & 0xFF
                if key in (27, ord("q")):  # ESC atau q untuk keluar
                    break

    except KeyboardInterrupt:
        print("\n[INFO] Dihentikan oleh pengguna.")
    finally:
        cap.release()
        if writer is not None:
            writer.release()
            print(f"[INFO] Video disimpan: {args.output}")
        cv2.destroyAllWindows()
        rekap.selesai()
        events.selesai()

    print(f"[INFO] Frame diproses : {frames_processed}")
    print(f"[INFO] Frame ada ALERT: {frames_with_alert}")


if __name__ == "__main__":
    main()
