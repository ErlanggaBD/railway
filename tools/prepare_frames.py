"""
prepare_frames.py
=================
Ambil frame dari video sebagai dataset awal segmentasi.

Contoh:

    python tools/prepare_frames.py \
        --sources videos/yt_RDVK6hu3zsU.mp4 videos/yt_Z3pCcfNjZu0.mp4 \
        --out dataset/frames --every 30 --limit 200
"""

from __future__ import annotations

import argparse
from pathlib import Path

import cv2


DEFAULT_SOURCES = [
    "videos/yt_6I_EFT5iWSI.mp4",
    "videos/yt_Z3pCcfNjZu0.mp4",
    "videos/yt_RDVK6hu3zsU.mp4",
    "videos/yt_QZviAqaiXAM.mp4",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Ekstrak frame video untuk dataset segmentasi zona.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--sources", nargs="+", default=DEFAULT_SOURCES)
    parser.add_argument("--out", default="dataset/frames", help="Folder keluaran frame")
    parser.add_argument(
        "--every", type=int, default=30, help="Ambil satu frame setiap N frame"
    )
    parser.add_argument("--start", type=int, default=0, help="Frame pertama yang diambil")
    parser.add_argument(
        "--limit", type=int, default=0, help="Maksimal frame per sumber; 0 = semua"
    )
    parser.add_argument(
        "--width", type=int, default=960, help="Lebar frame hasil; 0 = resolusi asli"
    )
    return parser.parse_args()


def extract_frames(source: str, out: Path, every: int, start: int, limit: int, width: int) -> int:
    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        print(f"[WARN] Gagal membuka: {source}")
        return 0

    if every <= 0:
        every = 1
    start = max(start, 0)

    frame_index = 0
    saved = 0
    stem = Path(source).stem
    while True:
        if limit > 0 and saved >= limit:
            break
        ok, frame = cap.read()
        if not ok:
            break
        if frame_index >= start and (frame_index - start) % every == 0:
            if width > 0 and frame.shape[1] > width:
                scale = width / frame.shape[1]
                height = int(round(frame.shape[0] * scale))
                frame = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
            target = out / f"{stem}_{frame_index:06d}.jpg"
            cv2.imwrite(str(target), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
            saved += 1
        frame_index += 1

    cap.release()
    print(f"[INFO] {source}: {saved} frame tersimpan")
    return saved


def main() -> None:
    args = parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    total = 0
    for source in args.sources:
        total += extract_frames(
            source, out, args.every, args.start, args.limit, args.width
        )

    print(f"[INFO] Total frame: {total}")
    print(f"[INFO] Folder: {out}")
    print("[INFO] Salin frame ke dataset/images/train atau dataset/images/val,")
    print("[INFO] lalu beri label polygon YOLO-seg.")


if __name__ == "__main__":
    main()
