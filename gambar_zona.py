"""
gambar_zona.py
==============
Gambar dua kotak merah dan dua kotak kuning, edit dengan klik kanan,
lalu jalankan deteksi otomatis.

Alur singkat:

    python gambar_zona.py videos/yt_RDVK6hu3zsU.mp4 --camera CAM_PRAMUKA

    # 1. Klik kiri, drag di area kosong -> kotak merah 1
    # 2. Drag lagi                      -> kotak merah 2
    # 3. Tekan A, drag dua kali         -> kotak kuning 1 dan 2
    # 4. Tekan T untuk pindah kotak 1/2 pada warna aktif
    # 5. Tekan F -> status FIX
    # 6. Klik kanan:
    #      dekat lingkaran sudut -> tarik sudut
    #      dekat kotak sisi      -> tarik sisi
    #      di dalam kotak        -> geser kotak
    # 7. Klik SUBMIT atau tekan Enter
    #    -> zones.json tersimpan
    #    -> railway_cctv.py langsung jalan, deteksi tampil di OpenCV

Kotak merah  = Zona B, area rel / kritikal.
Kotak kuning = Zona A, area pendekatan / warning.
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np


WINDOW = "Gambar Zona - 2 Merah, 2 Kuning, Enter Submit"
FONT = cv2.FONT_HERSHEY_SIMPLEX

MAX_POLI_PER_ZONA = 2

WARNA = {
    "a": (0, 255, 255),  # kuning, Zona A
    "b": (0, 0, 255),    # merah, Zona B
}

LABEL = {
    "a": "ZONA A - KUNING",
    "b": "ZONA B - MERAH",
}

PUTIH = (255, 255, 255)
HIJAU = (0, 255, 0)
ORANYE = (0, 165, 255)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Gambar 2 zona per warna, FIX dengan F, edit klik kanan."
    )
    parser.add_argument(
        "source",
        help="File video, index kamera (0), atau URL RTSP",
    )
    parser.add_argument(
        "--camera",
        default=None,
        help="ID kamera di zones.json. Default: nama file video",
    )
    parser.add_argument(
        "--frame",
        type=int,
        default=0,
        help="Nomor frame yang dipakai sebagai latar",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=1280,
        help="Lebar tampilan. 0 = resolusi asli",
    )
    parser.add_argument(
        "--zones",
        default="zones.json",
        help="File JSON tujuan",
    )
    return parser.parse_args()


def tentukan_camera(source: str, camera: str | None) -> str:
    """Buat ID kamera otomatis bila tidak diberikan."""
    if camera:
        return camera
    if source.isdigit() or source.lower().startswith(
        ("rtsp://", "http://", "https://")
    ):
        return "CAM1"
    return Path(source).stem


def source_match_dari(source: str) -> str:
    """Nilai source_match: URL utuh untuk stream, nama file untuk video lokal."""
    if source.lower().startswith(("rtsp://", "http://", "https://")):
        return source
    return Path(source).name


def nama_file_am(teks: str) -> str:
    """Buat nama file aman dari ID kamera."""
    return "".join(
        huruf if huruf.isalnum() or huruf in ("-", "_") else "_"
        for huruf in teks
    )


def baca_frame(source: str, frame_index: int, width: int):
    """Ambil satu frame dari video lalu perkecil bila terlalu besar."""
    src = int(source) if source.isdigit() else source
    cap = cv2.VideoCapture(src)
    if not cap.isOpened():
        raise SystemExit(f"[ERROR] Gagal membuka sumber video: {source}")

    if frame_index > 0:
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_index)

    ok, frame = cap.read()
    cap.release()
    if not ok:
        raise SystemExit(f"[ERROR] Tidak ada frame di nomor {frame_index}.")

    if width > 0 and frame.shape[1] > width:
        skala = width / frame.shape[1]
        tinggi = round(frame.shape[0] * skala)
        frame = cv2.resize(
            frame, (width, tinggi), interpolation=cv2.INTER_AREA
        )
    return frame


def tulis(frame, teks: str, x: int, y: int, warna, skala: float = 0.55) -> None:
    """Tulis teks dengan latar hitam agar tetap terbaca."""
    (tw, th), baseline = cv2.getTextSize(teks, FONT, skala, 1)
    y = max(y, th + baseline + 4)
    cv2.rectangle(
        frame,
        (x, y - th - baseline - 2),
        (x + tw + 8, y + 3),
        (0, 0, 0),
        -1,
    )
    cv2.putText(
        frame, teks, (x + 4, y - baseline), FONT, skala, warna, 1, cv2.LINE_AA
    )


def urutan_sudut(points: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Rapikan 4 sudut mengelilingi titik tengah agar polygon tidak silang."""
    cx = sum(p[0] for p in points) / len(points)
    cy = sum(p[1] for p in points) / len(points)
    return sorted(points, key=lambda p: math.atan2(p[1] - cy, p[0] - cx))


class EditorZona:
    """Menyimpan dua polygon per warna dan menangani mouse."""

    HANDLE = 12  # radius area klik sudut dan sisi

    def __init__(self, camera: str, lebar: int, tinggi: int) -> None:
        self.camera = camera
        self.lebar = lebar
        self.tinggi = tinggi

        # self.kotak["b"][0] = kotak merah pertama, [1] = kotak merah kedua.
        self.kotak: dict[str, list[list[tuple[int, int]] | None]] = {
            "a": [None] * MAX_POLI_PER_ZONA,
            "b": [None] * MAX_POLI_PER_ZONA,
        }
        self.indeks: dict[str, int] = {"a": 0, "b": 0}

        self.aktif = "b"  # mulai dari merah, area rel
        self.fixed = False
        self.submit = False

        self.rect_tombol = (
            max(10, lebar - 200),
            max(10, tinggi - 54),
            lebar - 10,
            tinggi - 10,
        )

        self.tombol_mouse: str | None = None
        self.mode: str | None = None  # "buat", "pindah", "sudut", "sisi"
        self.awal: tuple[int, int] | None = None
        self.kini: tuple[int, int] | None = None
        self.indeks_edit = -1
        self.indeks_sudut = -1
        self.indeks_sisi = -1
        self.points_awal: list[tuple[int, int]] = []
        self.offset: list[tuple[int, int]] = []

    def _clamp(self, x: int, y: int) -> tuple[int, int]:
        return (
            max(0, min(self.lebar - 1, x)),
            max(0, min(self.tinggi - 1, y)),
        )

    def _di_tombol(self, x: int, y: int) -> bool:
        x1, y1, x2, y2 = self.rect_tombol
        return x1 <= x <= x2 and y1 <= y <= y2

    def _dekat_sudut(self, x: int, y: int) -> tuple[int, int] | None:
        """Kembalikan (indeks_kotak, indeks_sudut)."""
        for pi, poly in enumerate(self.kotak[self.aktif]):
            if not poly:
                continue
            for ci, (px, py) in enumerate(poly):
                if math.hypot(x - px, y - py) <= self.HANDLE:
                    return pi, ci
        return None

    def _dekat_sisi(self, x: int, y: int) -> tuple[int, int] | None:
        """Kembalikan (indeks_kotak, indeks_sisi)."""
        for pi, poly in enumerate(self.kotak[self.aktif]):
            if not poly:
                continue
            for si in range(len(poly)):
                x1, y1 = poly[si]
                x2, y2 = poly[(si + 1) % len(poly)]
                mx, my = (x1 + x2) / 2, (y1 + y2) / 2
                if math.hypot(x - mx, y - my) <= self.HANDLE:
                    return pi, si
        return None

    def _di_dalam(self, x: int, y: int) -> int | None:
        """Kembalikan indeks kotak yang mengandung kursor."""
        for pi, poly in enumerate(self.kotak[self.aktif]):
            if not poly:
                continue
            array = np.array(poly, dtype=np.int32).reshape(-1, 1, 2)
            if cv2.pointPolygonTest(
                array, (float(x), float(y)), False
            ) >= 0:
                return pi
        return None

    def _reset_drag(self) -> None:
        self.tombol_mouse = None
        self.mode = None
        self.awal = None
        self.kini = None
        self.indeks_edit = -1
        self.indeks_sudut = -1
        self.indeks_sisi = -1
        self.points_awal = []
        self.offset = []

    def _pilih_dan_siap(self, pi: int, poly: list[tuple[int, int]]) -> None:
        self.indeks[self.aktif] = pi
        self.indeks_edit = pi
        self.points_awal = list(poly)

    def _mulai_edit_fix(self, x: int, y: int) -> None:
        """Pilih kotak dan mode edit saat status FIX."""
        sudut = self._dekat_sudut(x, y)
        if sudut is not None:
            pi, ci = sudut
            self._pilih_dan_siap(pi, self.kotak[self.aktif][pi])
            self.mode = "sudut"
            self.indeks_sudut = ci
            return

        sisi = self._dekat_sisi(x, y)
        if sisi is not None:
            pi, si = sisi
            self._pilih_dan_siap(pi, self.kotak[self.aktif][pi])
            self.mode = "sisi"
            self.indeks_sisi = si
            return

        dalam = self._di_dalam(x, y)
        if dalam is not None:
            poly = self.kotak[self.aktif][dalam]
            self._pilih_dan_siap(dalam, poly)
            self.mode = "pindah"
            self.offset = [(px - x, py - y) for px, py in poly]

    def _simpan_kotak_baru(self, x1: int, y1: int, x2: int, y2: int) -> None:
        """Isi slot kosong, atau timpa slot yang sedang dipilih."""
        if abs(x2 - x1) <= 10 or abs(y2 - y1) <= 10:
            print("[WARN] Tarik mouse lebih jauh.")
            return

        kiri, kanan = sorted((x1, x2))
        atas, bawah = sorted((y1, y2))
        kotak_baru = [
            (kiri, atas),
            (kanan, atas),
            (kanan, bawah),
            (kiri, bawah),
        ]

        slots = self.kotak[self.aktif]
        kosong = next(
            (i for i, isi in enumerate(slots) if isi is None), None
        )
        slot = kosong if kosong is not None else self.indeks[self.aktif]

        slots[slot] = kotak_baru
        self.indeks[self.aktif] = slot
        print(f"[INFO] {LABEL[self.aktif]} {slot + 1} dibuat.")

    def on_mouse(self, event: int, x: int, y: int, flags: int, param: object) -> None:
        x, y = self._clamp(x, y)

        if event == cv2.EVENT_LBUTTONDOWN:
            if self._di_tombol(x, y):
                self.submit = True
                return
            if self.fixed:
                print("[INFO] Status FIX. Pakai klik kanan untuk edit.")
                return

            self.tombol_mouse = "kiri"
            self.awal = (x, y)
            self.kini = (x, y)

            sudut = self._dekat_sudut(x, y)
            sisi = self._dekat_sisi(x, y)
            dalam = self._di_dalam(x, y)

            if sudut is not None:
                pi, ci = sudut
                self._pilih_dan_siap(pi, self.kotak[self.aktif][pi])
                self.mode = "sudut"
                self.indeks_sudut = ci
            elif sisi is not None:
                pi, si = sisi
                self._pilih_dan_siap(pi, self.kotak[self.aktif][pi])
                self.mode = "sisi"
                self.indeks_sisi = si
            elif dalam is not None:
                poly = self.kotak[self.aktif][dalam]
                self._pilih_dan_siap(dalam, poly)
                self.mode = "pindah"
                self.offset = [(px - x, py - y) for px, py in poly]
            else:
                self.mode = "buat"

        elif event == cv2.EVENT_RBUTTONDOWN:
            if not self.fixed:
                print("[INFO] Tekan F dulu untuk masuk status FIX.")
                return

            self.tombol_mouse = "kanan"
            self.awal = (x, y)
            self.kini = (x, y)
            self._mulai_edit_fix(x, y)
            if self.mode is None:
                print("[INFO] Klik kanan di sudut, sisi, atau dalam kotak.")
                self._reset_drag()

        elif event == cv2.EVENT_MOUSEMOVE and self.awal is not None:
            self.kini = (x, y)
            poly = None
            if self.indeks_edit >= 0:
                poly = self.kotak[self.aktif][self.indeks_edit]

            if self.mode == "sudut" and poly is not None:
                poly[self.indeks_sudut] = (x, y)

            elif self.mode == "sisi" and poly is not None:
                dx = x - self.awal[0]
                dy = y - self.awal[1]
                points = list(self.points_awal)
                i = self.indeks_sisi
                j = (i + 1) % len(points)
                points[i] = self._clamp(points[i][0] + dx, points[i][1] + dy)
                points[j] = self._clamp(points[j][0] + dx, points[j][1] + dy)
                self.kotak[self.aktif][self.indeks_edit] = points

            elif self.mode == "pindah" and poly is not None:
                self.kotak[self.aktif][self.indeks_edit] = [
                    self._clamp(x + dx, y + dy) for dx, dy in self.offset
                ]

        elif event in (cv2.EVENT_LBUTTONUP, cv2.EVENT_RBUTTONUP):
            if self.awal is None:
                return

            self.kini = (x, y)

            if self.mode == "sudut":
                self.kotak[self.aktif][self.indeks_edit] = urutan_sudut(
                    self.kotak[self.aktif][self.indeks_edit]
                )
                print("[INFO] Sudut diubah.")

            elif self.mode == "sisi":
                self.kotak[self.aktif][self.indeks_edit] = urutan_sudut(
                    self.kotak[self.aktif][self.indeks_edit]
                )
                print("[INFO] Sisi ditarik.")

            elif self.mode == "pindah":
                print(f"[INFO] {LABEL[self.aktif]} dipindah.")

            elif self.mode == "buat":
                self._simpan_kotak_baru(
                    self.awal[0], self.awal[1], self.kini[0], self.kini[1]
                )

            self._reset_drag()


def gambar_preview(frame, editor: EditorZona):
    """Tampilkan frame dengan semua kotak, handle, status, dan tombol submit."""
    preview = frame.copy()

    for kunci in ("a", "b"):
        for index, points in enumerate(editor.kotak[kunci]):
            if not points:
                continue

            poly = np.array(points, dtype=np.int32).reshape(-1, 1, 2)
            dipilih = index == editor.indeks[kunci]

            overlay = preview.copy()
            cv2.fillPoly(overlay, [poly], WARNA[kunci])
            cv2.addWeighted(overlay, 0.18, preview, 0.82, 0, dst=preview)
            cv2.polylines(preview, [poly], True, WARNA[kunci], 2, cv2.LINE_AA)

            pinggir = PUTIH if (dipilih and kunci == editor.aktif) else (0, 0, 0)

            for sudut_index, (x, y) in enumerate(points, start=1):
                cv2.circle(preview, (x, y), 5, WARNA[kunci], -1, cv2.LINE_AA)
                cv2.circle(preview, (x, y), 7, pinggir, 1, cv2.LINE_AA)
                cv2.putText(
                    preview, str(sudut_index), (x + 9, y - 9),
                    FONT, 0.4, PUTIH, 1, cv2.LINE_AA,
                )

            # Handle sisi hanya pada kotak aktif setelah FIX.
            if editor.fixed and dipilih and kunci == editor.aktif:
                for si in range(len(points)):
                    x1, y1 = points[si]
                    x2, y2 = points[(si + 1) % len(points)]
                    mx, my = int((x1 + x2) / 2), int((y1 + y2) / 2)
                    cv2.rectangle(
                        preview, (mx - 5, my - 5), (mx + 5, my + 5),
                        WARNA[kunci], -1, cv2.LINE_AA,
                    )
                    cv2.rectangle(
                        preview, (mx - 7, my - 7), (mx + 7, my + 7),
                        PUTIH, 1, cv2.LINE_AA,
                    )

            x0, y0 = points[0]
            tulis(
                preview, f"{LABEL[kunci]} {index + 1}",
                x0 + 6, max(y0 + 22, 24), WARNA[kunci], skala=0.6,
            )

    if editor.mode == "buat" and editor.awal is not None and editor.kini is not None:
        cv2.rectangle(
            preview, editor.awal, editor.kini, WARNA[editor.aktif], 2, cv2.LINE_AA
        )

    aktif_teks = "MERAH - ZONA B (REL)" if editor.aktif == "b" \
        else "KUNING - ZONA A (PENDEKATAN)"
    status_teks = "FIX - edit pakai klik kanan" if editor.fixed \
        else "EDIT - buat pakai klik kiri"
    status_warna = HIJAU if editor.fixed else ORANYE
    slot = editor.indeks[editor.aktif] + 1

    petunjuk = [
        (f"KAMERA: {editor.camera}", PUTIH),
        (f"Status: {status_teks}", status_warna),
        (f"Aktif: {aktif_teks} / kotak {slot}", WARNA[editor.aktif]),
        ("F = FIX | T = ganti kotak 1/2", PUTIH),
        ("A/B = warna | klik kanan = sudut/sisi/geser", PUTIH),
        ("U/R = hapus kotak aktif | ENTER = submit", PUTIH),
    ]
    for index, (teks, warna) in enumerate(petunjuk):
        tulis(preview, teks, 10, 26 + index * 26, warna)

    x1, y1, x2, y2 = editor.rect_tombol
    cv2.rectangle(preview, (x1, y1), (x2, y2), (0, 150, 0), -1)
    cv2.rectangle(preview, (x1, y1), (x2, y2), HIJAU, 2, cv2.LINE_AA)
    tulis(preview, "SUBMIT (ENTER)", x1 + 10, y1 + 30, PUTIH, skala=0.5)

    return preview


def kotak_ke_normal(
    points: list[tuple[int, int]], lebar: int, tinggi: int
) -> list[list[float]]:
    """Ubah 4 titik piksel menjadi koordinat ternormalisasi 0-1."""
    return [
        [round(x / lebar, 4), round(y / tinggi, 4)]
        for x, y in points
    ]


def simpan_zona(
    path: str,
    camera: str,
    source: str,
    editor: EditorZona,
    lebar: int,
    tinggi: int,
) -> None:
    """Tambah atau timpa satu entri kamera di zones.json."""
    file = Path(path)
    data: dict = {}

    if file.exists():
        try:
            isi = json.loads(file.read_text(encoding="utf-8"))
            if isinstance(isi, dict):
                data = isi
        except (OSError, json.JSONDecodeError) as exc:
            print(f"[WARN] Gagal membaca {file}: {exc}. File dibuat baru.")

    def semua(kunci: str) -> list[list[list[float]]]:
        return [
            kotak_ke_normal(poly, lebar, tinggi)
            for poly in editor.kotak[kunci]
            if poly
        ]

    data[camera] = {
        "title": f"Zona manual - {camera}",
        "source_match": source_match_dari(source),
        "zone_a": semua("a"),
        "zone_b": semua("b"),
    }

    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"[INFO] Zona disimpan ke: {file}")
    print(f"[INFO] Entri kamera: {camera}")


def jalankan_deteksi(source: str, camera: str, zones_file: str) -> None:
    """Simpan zona, lalu jalankan railway_cctv.py dengan jendela deteksi."""
    output = f"hasil_{nama_file_am(camera)}.mp4"
    perintah = [
        sys.executable,
        "railway_cctv.py",
        "--source", source,
        "--camera", camera,
        "--zones", zones_file,
        "--save",
        "--output", output,
    ]
    print("[INFO] Menjalankan deteksi otomatis...")
    print("[INFO] " + " ".join(perintah))
    try:
        subprocess.run(perintah, check=True)
    except subprocess.CalledProcessError as exc:
        print(f"[WARN] Deteksi berhenti dengan kode {exc.returncode}.")


def main() -> None:
    args = parse_args()
    camera = tentukan_camera(args.source, args.camera)
    frame = baca_frame(args.source, args.frame, args.width)
    tinggi, lebar = frame.shape[:2]

    editor = EditorZona(camera, lebar, tinggi)
    cv2.namedWindow(WINDOW)
    cv2.setMouseCallback(WINDOW, editor.on_mouse)

    print(f"[INFO] Kamera: {camera}")
    print("[INFO] Klik kiri buat 2 merah + 2 kuning. F = FIX. Enter = submit.")

    try:
        while True:
            cv2.imshow(WINDOW, gambar_preview(frame, editor))
            key = cv2.waitKey(1) & 0xFF

            if editor.submit:
                editor.submit = False
                if not any(editor.kotak["a"]) or not any(editor.kotak["b"]):
                    print("[WARN] Minimal satu zona merah dan satu kuning.")
                    continue
                simpan_zona(
                    args.zones, camera, args.source, editor, lebar, tinggi
                )
                jalankan_deteksi(args.source, camera, args.zones)
                break

            if key in (ord("f"), ord("F")):
                if not any(editor.kotak["a"]) or not any(editor.kotak["b"]):
                    print("[WARN] Buat zona dulu sebelum tekan F.")
                    continue
                editor.fixed = not editor.fixed
                print(f"[INFO] Status: {'FIX' if editor.fixed else 'EDIT'}")

            elif key in (ord("t"), ord("T")):
                editor.indeks[editor.aktif] = (
                    editor.indeks[editor.aktif] + 1
                ) % MAX_POLI_PER_ZONA
                print(
                    f"[INFO] {LABEL[editor.aktif]} aktif: "
                    f"kotak {editor.indeks[editor.aktif] + 1}"
                )

            elif key in (ord("b"), ord("B")):
                editor.aktif = "b"
                print("[INFO] Aktif: Zona B merah, area rel.")

            elif key in (ord("a"), ord("A")):
                editor.aktif = "a"
                print("[INFO] Aktif: Zona A kuning, area pendekatan.")

            elif key in (ord("u"), ord("U"), ord("r"), ord("R")):
                slot = editor.indeks[editor.aktif]
                editor.kotak[editor.aktif][slot] = None
                print(f"[INFO] {LABEL[editor.aktif]} kotak {slot + 1} dihapus.")

            elif key in (13, 10, ord("s"), ord("S")):
                if not any(editor.kotak["a"]) or not any(editor.kotak["b"]):
                    print("[WARN] Minimal satu zona merah dan satu kuning.")
                    continue
                simpan_zona(
                    args.zones, camera, args.source, editor, lebar, tinggi
                )
                jalankan_deteksi(args.source, camera, args.zones)
                break

            elif key in (27, ord("q"), ord("Q")):
                print("[INFO] Dibatalkan.")
                break
    finally:
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
