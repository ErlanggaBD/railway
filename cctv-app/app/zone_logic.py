"""Logika polygon zona dan gambar overlay OpenCV."""

from __future__ import annotations

import math
from typing import Any

import cv2
import numpy as np

from .config import ZoneRect

WARNA_ZONA = {
    "warning": (0, 255, 255),   # kuning BGR
    "critical": (0, 0, 255),    # merah BGR
}
WARNA_OBJEK = {
    None: (0, 220, 0),          # hijau: luar zona
    "warning": (0, 255, 255),   # kuning: Warning
    "critical": (0, 0, 255),    # merah: Critical
}
FONT = cv2.FONT_HERSHEY_SIMPLEX


def rect_to_polygon(rect: ZoneRect, perspective: float = 0.06) -> list[list[float]]:
    """Pakai 4 titik bebas bila ada; jika tidak, bangun trapesium dari X/Y/W/H."""
    if rect.points and len(rect.points) >= 3:
        return [
            [round(float(p[0]), 4), round(float(p[1]), 4)]
            for p in rect.points
        ]
    x, y = rect.x, rect.y
    w, h = rect.w, rect.h
    inset = min(w * perspective, w / 3)
    return [
        [round(min(1.0, x + inset), 4), round(y, 4)],
        [round(min(1.0, x + w - inset), 4), round(y, 4)],
        [round(min(1.0, x + w), 4), round(min(1.0, y + h), 4)],
        [round(max(0.0, x), 4), round(min(1.0, y + h), 4)],
    ]


def polygon_to_pixels(
    points: list[list[float]] | None, width: int, height: int
) -> np.ndarray:
    """Konversi titik ternormalisasi ke array piksel OpenCV."""
    if not points:
        return np.empty((0, 1, 2), dtype=np.int32)
    arr = np.array(points, dtype=np.float32)
    arr[:, 0] *= width
    arr[:, 1] *= height
    return np.round(arr).astype(np.int32).reshape(-1, 1, 2)


def point_in_polygon(point: tuple[float, float], polygon: np.ndarray) -> bool:
    """Uji titik dengan cv2.pointPolygonTest."""
    if polygon.size == 0:
        return False
    return cv2.pointPolygonTest(polygon, (float(point[0]), float(point[1])), False) >= 0


def zone_of_point(
    point: tuple[float, float],
    polygons: dict[str, list[np.ndarray]],
) -> str | None:
    """Critical diprioritaskan bila titik masuk beberapa zona."""
    for nama in ("critical", "warning"):
        for poly in polygons.get(nama, []):
            if point_in_polygon(point, poly):
                return nama
    return None


def _tulis(
    frame: np.ndarray,
    text: str,
    x: int,
    y: int,
    color: tuple[int, int, int] = (255, 255, 255),
    scale: float = 0.5,
    bg: tuple[int, int, int] | None = (0, 0, 0),
) -> None:
    (tw, th), baseline = cv2.getTextSize(text, FONT, scale, 1)
    x = max(0, min(x, frame.shape[1] - tw - 6))
    y = max(th + baseline + 3, min(y, frame.shape[0] - 4))
    if bg is not None:
        cv2.rectangle(
            frame, (x, y - th - baseline - 2), (x + tw + 5, y + 2), bg, -1
        )
    cv2.putText(frame, text, (x + 2, y - baseline), FONT, scale, color, 1, cv2.LINE_AA)


def draw_frame(
    frame: np.ndarray,
    polygons: dict[str, list[np.ndarray]],
    rects: dict[str, list[ZoneRect]],
    detections: list[dict[str, Any]],
    status: dict[str, Any],
) -> np.ndarray:
    """Gambar semua zona, objek, dan indikator ke frame. Frame diubah in-place."""
    for nama in ("warning", "critical"):
        warna = WARNA_ZONA[nama]
        for nomor, poly in enumerate(polygons.get(nama, []), start=1):
            if poly.size == 0:
                continue
            overlay = frame.copy()
            cv2.fillPoly(overlay, [poly], warna)
            cv2.addWeighted(overlay, 0.16, frame, 0.84, 0, dst=frame)
            cv2.polylines(frame, [poly], True, warna, 2, cv2.LINE_AA)
            x0, y0 = poly[0][0]
            daftar = rects.get(nama, [])
            rect = daftar[nomor - 1] if nomor - 1 < len(daftar) else None
            ukuran = (
                f"W:{rect.w*100:.0f}% H:{rect.h*100:.0f}%" if rect else ""
            )
            _tulis(
                frame,
                f"{nama.upper()} {nomor}  {ukuran}",
                int(x0) + 6,
                int(y0) + 20,
                warna,
                0.45,
            )

    for det in detections:
        x1, y1 = int(det["x1"]), int(det["y1"])
        x2, y2 = int(det["x2"]), int(det["y2"])
        zona = det.get("zone")
        warna = WARNA_OBJEK.get(zona, WARNA_OBJEK[None])
        tebal = 2 if zona != "critical" else 3
        cv2.rectangle(frame, (x1, y1), (x2, y2), warna, tebal, cv2.LINE_AA)
        identitas = det.get("track_id")
        id_text = f"ID:{identitas}" if identitas is not None else "ID:-"
        label = f"{det['label']} {det['confidence']:.2f} {id_text}"
        _tulis(frame, label, x1, max(y1 - 5, 14), warna, 0.45)
        rx, ry = int(det.get("ref_x", x1)), int(det.get("ref_y", y2))
        cv2.circle(frame, (rx, ry), 3, warna, -1, cv2.LINE_AA)

    # Indikator LIVE / REC.
    cv2.circle(frame, (16, 20), 6, (0, 220, 0), -1, cv2.LINE_AA)
    _tulis(frame, "LIVE", 28, 26, (0, 220, 0), 0.55)
    if status.get("recording"):
        cv2.circle(frame, (92, 20), 6, (0, 0, 255), -1, cv2.LINE_AA)
        _tulis(frame, "REC", 104, 26, (0, 0, 255), 0.55)

    # Status zona dan alarm.
    status_zona = status.get("zone_status", "CLEAR")
    if status.get("alarm"):
        banner = "ALARM - SIRINE & LAMPU AKTIF"
        _tulis(
            frame, banner, (frame.shape[1] - 360) // 2, 50, (0, 0, 255), 0.65
        )
    _tulis(frame, f"ZONA: {status_zona}", 10, 52, (255, 255, 255), 0.5)

    # Legenda kiri bawah.
    legenda_y = frame.shape[0] - 22
    _tulis(frame, "KRITIS", 10, legenda_y, (0, 0, 255), 0.45)
    _tulis(frame, "WARNING", 100, legenda_y, (0, 255, 255), 0.45)
    _tulis(frame, "NORMAL", 200, legenda_y, (0, 220, 0), 0.45)

    return frame


def polygon_area_ratio(points: list[list[float]]) -> float:
    """Luas polygon ternormalisasi, dipakai untuk label persentase."""
    if not points:
        return 0.0
    arr = np.array(points, dtype=np.float64)
    x, y = arr[:, 0], arr[:, 1]
    return abs(float(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1)))) / 2
