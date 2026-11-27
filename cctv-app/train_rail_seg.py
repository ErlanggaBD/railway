"""
train_rail_seg.py
=================
Fine-tune YOLOv8-seg untuk mendeteksi dua area zona perlintasan:

- track_area    -> Zona B merah, area sepanjang rel
- approach_area -> Zona A kuning, area pendekatan di luar rel

Contoh:

    python train_rail_seg.py --epochs 100 --imgsz 640

Bobot terbaik dipakai oleh railway_cctv.py lewat opsi:

    python railway_cctv.py --source CAM1.mp4 --auto-zones --camera CAM1 \
        --seg-model runs/segment/rail_seg/weights/best.pt
"""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

import yaml
from ultralytics import YOLO


DEFAULT_DATA = "rail_seg.yaml"
DEFAULT_BASE_MODEL = "yolov8n-seg.pt"
DEFAULT_PROJECT = None  # None = pakai folder default Ultralytics
DEFAULT_NAME = "rail_seg"
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".bmp", ".webp")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Latih model segmentasi area rel dan area pendekatan.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--data", default=DEFAULT_DATA, help="File YAML dataset")
    parser.add_argument(
        "--model", default=DEFAULT_BASE_MODEL, help="Bobot awal Ultralytics"
    )
    parser.add_argument("--epochs", type=int, default=100, help="Jumlah epoch")
    parser.add_argument("--imgsz", type=int, default=640, help="Ukuran gambar latih")
    parser.add_argument("--batch", type=int, default=8, help="Ukuran batch")
    parser.add_argument(
        "--device",
        default=None,
        help="Perangkat Ultralytics, misalnya cpu, 0, atau 0,1",
    )
    parser.add_argument(
        "--project",
        default=DEFAULT_PROJECT,
        help="Folder hasil training; kosong = default Ultralytics",
    )
    parser.add_argument("--name", default=DEFAULT_NAME, help="Nama eksperimen")
    parser.add_argument(
        "--patience", type=int, default=20, help="Early stopping bila tidak membaik"
    )
    parser.add_argument("--lr0", type=float, default=0.01, help="Learning rate awal")
    return parser.parse_args()


def resolve_dataset_paths(data_file: str) -> tuple[Path, Path]:
    """Ambil folder images/train dan images/val dari file YAML."""
    config = yaml.safe_load(Path(data_file).read_text(encoding="utf-8")) or {}
    if not isinstance(config, dict):
        raise SystemExit(f"[ERROR] Format YAML tidak valid: {data_file}")

    root = Path(str(config.get("path", ".")))
    if not root.is_absolute():
        root = (Path(data_file).resolve().parent / root).resolve()

    train_dir = root / str(config.get("train", "images/train"))
    val_dir = root / str(config.get("val", "images/val"))
    return train_dir, val_dir


def normalized_data_file(data_file: str) -> Path:
    """Buat YAML sementara dengan `path` absolut untuk Ultralytics."""
    config = yaml.safe_load(Path(data_file).read_text(encoding="utf-8")) or {}
    if not isinstance(config, dict):
        raise SystemExit(f"[ERROR] Format YAML tidak valid: {data_file}")

    root = Path(str(config.get("path", ".")))
    if not root.is_absolute():
        root = (Path(data_file).resolve().parent / root).resolve()
    config["path"] = str(root)

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".yaml", delete=False, encoding="utf-8"
    ) as handle:
        yaml.safe_dump(config, handle)
        return Path(handle.name)


def preflight_dataset(data_file: str) -> None:
    """Berhenti lebih awal bila gambar atau label belum siap."""
    train_dir, val_dir = resolve_dataset_paths(data_file)

    for folder in (train_dir, val_dir):
        if not folder.exists():
            raise SystemExit(
                f"[ERROR] Folder tidak ditemukan: {folder}\n"
                "Jalankan tools/prepare_frames.py, lalu salin frame ke "
                "dataset/images/train dan dataset/images/val."
            )
        images = [
            path
            for suffix in IMAGE_SUFFIXES
            for path in folder.glob(f"*{suffix}")
        ]
        if not images:
            raise SystemExit(
                f"[ERROR] Tidak ada gambar di: {folder}\n"
                "Isi folder train dan val sebelum training."
            )

        label_dir = folder.parent.parent / "labels" / folder.name
        labels = list(label_dir.glob("*.txt"))
        if not labels:
            raise SystemExit(
                f"[ERROR] Tidak ada label YOLO-seg di: {label_dir}\n"
                "Beri label polygon track_area dan approach_area. "
                "Lihat dataset/README.md."
            )


def main() -> None:
    args = parse_args()

    if not Path(args.data).exists():
        raise SystemExit(f"[ERROR] File dataset tidak ditemukan: {args.data}")
    preflight_dataset(args.data)

    data_yaml = normalized_data_file(args.data)
    try:
        model = YOLO(args.model)

        train_kwargs = {
            "data": str(data_yaml),
            "epochs": args.epochs,
            "imgsz": args.imgsz,
            "batch": args.batch,
            "name": args.name,
            "patience": args.patience,
            "lr0": args.lr0,
            "exist_ok": True,
        }
        if args.project:
            train_kwargs["project"] = args.project
        if args.device:
            train_kwargs["device"] = args.device

        print(f"[INFO] Dataset : {args.data}")
        print(f"[INFO] Model   : {args.model}")
        print(f"[INFO] Epoch   : {args.epochs}")
        print("[INFO] Mulai training segmentasi...")

        model.train(**train_kwargs)

        save_dir = Path(str(getattr(model.trainer, "save_dir", "")))
        candidates = []
        if args.project:
            candidates.append(Path(args.project) / args.name / "weights" / "best.pt")
        if str(save_dir) not in ("", "."):
            candidates.append(save_dir / "weights" / "best.pt")
        candidates.extend([
            Path("runs") / "segment" / args.name / "weights" / "best.pt",
            Path("runs") / args.name / "weights" / "best.pt",
        ])
        best = next((path for path in candidates if path.exists()), None)

        val_kwargs = {"data": str(data_yaml), "imgsz": args.imgsz}
        if args.device:
            val_kwargs["device"] = args.device

        try:
            metrics = model.val(**val_kwargs)
            seg_metrics = getattr(metrics, "seg", None)
            map50 = getattr(seg_metrics, "map50", None)
            if map50 is not None:
                print(f"[INFO] segment mAP50: {float(map50):.4f}")
        except Exception as exc:  # validasi gagal tidak membatalkan training
            print(f"[WARN] Validasi otomatis gagal: {exc}")

        if best is not None:
            print(f"[INFO] Bobot terbaik: {best}")
            print(f"[INFO] Pakai: --seg-model {best}")
            print(f"[INFO] Agar default --seg-model: cp {best} rail_seg.pt")
        else:
            print("[WARN] File best.pt tidak ditemukan. Periksa folder hasil training.")
    finally:
        data_yaml.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
