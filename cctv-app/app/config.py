"""Konfigurasi pusat aplikasi.

Semua path relatif terhadap folder proyek. Variabel lingkungan dipakai supaya
sumber video, ID kamera, dan mode deteksi bisa diganti tanpa menyunting kode.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .paths import DATA_DIR, FROZEN, ensure_dirs, resource

ensure_dirs()

ROOT = DATA_DIR if FROZEN else Path(__file__).resolve().parent.parent
ZONES_FILE = ROOT / "zones.json"
ZONE_HISTORY_FILE = ROOT / "zone_history.json"
SOURCE_FILE = ROOT / "camera_source.json"
DB_FILE = ROOT / "railway.db"
EVENT_DIR = ROOT / "events"
REC_DIR = ROOT / "recordings"
STATIC_DIR = resource("app", "ui", "static")
TEMPLATE_DIR = resource("app", "ui", "templates")
DESKTOP = FROZEN or os.getenv("RAILWAY_DESKTOP") == "1"

DEFAULT_SOURCE = "videos/uji_perlintasan.webm"


def _resolusi_sumber(nilai: str) -> str:
    """Kembalikan path absolut untuk video lokal; indeks/URL apa adanya."""
    if not nilai:
        return ""
    if nilai.isdigit() or "://" in nilai:
        return nilai
    lokal = Path(nilai)
    if lokal.exists():
        return str(lokal.resolve())
    calon = resource(nilai)
    return str(calon.resolve()) if calon.exists() else ""


SOURCE = _resolusi_sumber(os.getenv("SOURCE", DEFAULT_SOURCE))
SOURCE_AVAILABLE = bool(SOURCE)
CAMERA_ID = os.getenv("CAMERA_ID", "CAM_PRAMUKA")
LOCATION_ID = os.getenv("LOCATION_ID", "LC-001")
LOCATION_NAME = os.getenv("LOCATION_NAME", "Perlintasan Jl. Stasiun")
MODEL_PATH = os.getenv("YOLO_MODEL", "yolov8n.pt")
if not Path(MODEL_PATH).exists() and not Path(MODEL_PATH).is_absolute():
    calon_model = resource(MODEL_PATH)
    if calon_model.exists():
        MODEL_PATH = str(calon_model)
DETECTION_ENABLED = os.getenv("DETECTION_ENABLED", "1") != "0" and SOURCE_AVAILABLE
STREAM_WIDTH = int(os.getenv("STREAM_WIDTH", "960"))
SOURCE_FPS_FALLBACK = 25.0


def load_source_info() -> dict[str, str]:
    """Baca sumber terakhir yang dipilih dari UI. Fallback ke env/default."""
    info = {"source": SOURCE, "label": "", "updated_at": ""}
    if not SOURCE_FILE.exists():
        return info
    try:
        data = json.loads(SOURCE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return info
    if not isinstance(data, dict):
        return info
    # File ada = keputusan UI. Source kosong memang berarti "tidak ada kamera".
    if "source" in data:
        info["source"] = str(data.get("source") or "").strip()
        info["label"] = str(data.get("label") or "")
        info["updated_at"] = str(data.get("updated_at") or "")
    info["source"] = _resolusi_sumber(info["source"])
    return info


def load_source() -> str:
    """Path video, index kamera, atau URL stream yang aktif."""
    return load_source_info()["source"]


def save_source(source: str, label: str = "") -> None:
    """Simpan sumber yang dipilih supaya tetap aktif setelah restart."""
    isi = {
        "source": str(source).strip(),
        "label": str(label),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    SOURCE_FILE.write_text(
        json.dumps(isi, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


# Kelas aktif. Pejalan kaki disiapkan di struktur data, tapi belum diaktifkan.
CLASSES: dict[int, str] = {
    2: "Mobil",
    3: "Motor",
    5: "Bus",
    7: "Truk",
}
PEDESTRIAN_CLASS: dict[int, str] = {0: "Pejalan Kaki"}
TRACKER = "bytetrack.yaml"
_calon_tracker = resource("bytetrack.yaml")
if _calon_tracker.exists():
    TRACKER = str(_calon_tracker)

DEFAULT_ZONES: dict[str, dict[str, float]] = {
    "warning": {"x": 0.10, "y": 0.30, "w": 0.80, "h": 0.50},
    "critical": {"x": 0.20, "y": 0.40, "w": 0.60, "h": 0.30},
}
ZONE_LABELS = {"warning": "Warning Zone", "critical": "Critical Zone"}


@dataclass
class ZoneRect:
    """Bbox ternormalisasi 0-1 plus empat titik polygon bebas."""

    x: float
    y: float
    w: float
    h: float
    points: list[list[float]] | None = None

    def to_dict(self) -> dict[str, Any]:
        hasil = asdict(self)
        if self.points is None:
            hasil.pop("points", None)
        return hasil

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "ZoneRect":
        if not isinstance(data, dict):
            return cls(0.0, 0.0, 0.1, 0.1)
        points: list[list[float]] | None = None
        mentah = data.get("points")
        if isinstance(mentah, list) and len(mentah) >= 3:
            try:
                points = [
                    [float(p[0]), float(p[1])]
                    for p in mentah
                    if isinstance(p, (list, tuple)) and len(p) >= 2
                ]
                if len(points) < 3:
                    points = None
            except (TypeError, ValueError):
                points = None
        return cls(
            x=float(data.get("x", 0.0)),
            y=float(data.get("y", 0.0)),
            w=float(data.get("w", 0.1)),
            h=float(data.get("h", 0.1)),
            points=points,
        )


@dataclass
class ZoneConfig:
    """Kumpulan zona kuning dan merah beserta metadata versinya."""

    warning: list[ZoneRect]
    critical: list[ZoneRect]
    version: str = "V1.04"
    updated_at: str = ""
    admin: str = "Administrator"
    camera_id: str = CAMERA_ID

    def to_dict(self) -> dict[str, Any]:
        return {
            "camera_id": self.camera_id,
            "warning": [zona.to_dict() for zona in self.warning],
            "critical": [zona.to_dict() for zona in self.critical],
            "version": self.version,
            "updated_at": self.updated_at,
            "admin": self.admin,
        }


def _daftar_rect(data: Any) -> list[ZoneRect]:
    """Terima satu dict atau list dict, hasilkan list ZoneRect."""
    if isinstance(data, dict):
        return [ZoneRect.from_dict(data)]
    if isinstance(data, list):
        return [ZoneRect.from_dict(item) for item in data if isinstance(item, dict)]
    return []


def _daftar_dari_polygon(data: Any) -> list[ZoneRect]:
    """Terima satu polygon atau list polygon dari format zones.json lama."""
    if not isinstance(data, list) or not data:
        return []
    pertama = data[0]
    if isinstance(pertama, (list, tuple)) and pertama and isinstance(
        pertama[0], (list, tuple)
    ):
        return [_rect_from_polygon(poly) for poly in data]
    return [_rect_from_polygon(data)]


def _rect_from_polygon(points: Any) -> ZoneRect:
    """Ambil bbox ternormalisasi dari polygon 4 titik, titik tetap disimpan."""
    if not isinstance(points, list) or len(points) < 3:
        return ZoneRect(0.0, 0.0, 0.1, 0.1)
    bersih: list[list[float]] = []
    for p in points:
        if isinstance(p, (list, tuple)) and len(p) >= 2:
            try:
                bersih.append([float(p[0]), float(p[1])])
            except (TypeError, ValueError):
                continue
    if len(bersih) < 3:
        return ZoneRect(0.0, 0.0, 0.1, 0.1)
    xs = [p[0] for p in bersih]
    ys = [p[1] for p in bersih]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    return ZoneRect(x0, y0, max(x1 - x0, 0.01), max(y1 - y0, 0.01), points=bersih)


def _default_config() -> ZoneConfig:
    return ZoneConfig(
        warning=[ZoneRect(**DEFAULT_ZONES["warning"])],
        critical=[ZoneRect(**DEFAULT_ZONES["critical"])],
        updated_at=datetime.now().isoformat(timespec="seconds"),
    )


def load_zones() -> ZoneConfig:
    """Baca zones.json. Format lama (polygon) tetap diterima."""
    if not ZONES_FILE.exists():
        return _default_config()
    try:
        data = json.loads(ZONES_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _default_config()

    entry = data.get(CAMERA_ID) if isinstance(data, dict) else None
    if not isinstance(entry, dict):
        return _default_config()

    zones = entry.get("zones")
    if not isinstance(zones, dict):
        zones = entry
    if isinstance(zones, dict) and "warning" in zones and "critical" in zones:
        return ZoneConfig(
            warning=_daftar_rect(zones.get("warning")),
            critical=_daftar_rect(zones.get("critical")),
            version=str(entry.get("version", "V1.04")),
            updated_at=str(entry.get("updated_at", "")),
            admin=str(entry.get("admin", "Administrator")),
            camera_id=CAMERA_ID,
        )

    # Format lama: zone_a = warning, zone_b = critical.
    warning = _daftar_dari_polygon(entry.get("zone_a"))
    critical = _daftar_dari_polygon(entry.get("zone_b"))
    return ZoneConfig(
        warning=warning,
        critical=critical,
        version=str(entry.get("version", "V1.04")),
        updated_at=str(entry.get("updated_at", "")),
        admin=str(entry.get("admin", "Administrator")),
        camera_id=CAMERA_ID,
    )


def save_zones(config: ZoneConfig) -> None:
    """Tulis konfigurasi baru, tetap kompatibel dengan gambar_zona.py."""
    data: dict[str, Any] = {}
    if ZONES_FILE.exists():
        try:
            isi = json.loads(ZONES_FILE.read_text(encoding="utf-8"))
            if isinstance(isi, dict):
                data = isi
        except (OSError, json.JSONDecodeError):
            data = {}

    from .zone_logic import rect_to_polygon

    entry: dict[str, Any] = dict(config.to_dict())
    entry["title"] = f"Zona manual - {CAMERA_ID}"
    entry["source_match"] = Path(SOURCE).name
    entry["zone_a"] = (
        rect_to_polygon(config.warning[0]) if config.warning else []
    )
    entry["zone_b"] = (
        rect_to_polygon(config.critical[0]) if config.critical else []
    )
    entry["zone_a_all"] = [rect_to_polygon(z) for z in config.warning]
    entry["zone_b_all"] = [rect_to_polygon(z) for z in config.critical]
    data[CAMERA_ID] = entry

    ZONES_FILE.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def load_history() -> list[dict[str, Any]]:
    """Riwayat konfigurasi untuk tombol rollback."""
    if not ZONE_HISTORY_FILE.exists():
        return []
    try:
        isi = json.loads(ZONE_HISTORY_FILE.read_text(encoding="utf-8"))
        return isi if isinstance(isi, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_history(history: list[dict[str, Any]]) -> None:
    ZONE_HISTORY_FILE.write_text(
        json.dumps(history[-20:], indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
