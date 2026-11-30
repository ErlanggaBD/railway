# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir build untuk Railway Crossing AI System."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent

datas = [
    (str(ROOT / "app" / "ui" / "templates"), "app/ui/templates"),
    (str(ROOT / "app" / "ui" / "static"), "app/ui/static"),
    (str(ROOT / "yolov8n.pt"), "."),
    (str(ROOT / "bytetrack.yaml"), "."),
    (str(ROOT / "zones.json"), "."),
    (str(ROOT / "zone_history.json"), "."),
    (str(ROOT / "settings.json"), "."),
    (str(ROOT / "camera_source.json"), "."),
    (str(ROOT / "videos" / "uji_perlintasan.webm"), "videos"),
]
datas += collect_data_files("ultralytics", includes=["*.yaml", "**/*.yaml"])
datas += collect_data_files("cv2")

hiddenimports = (
    collect_submodules("uvicorn")
    + collect_submodules("webview")
    + [
        "lap",
        "jinja2",
        "fastapi",
        "pydantic",
        "ultralytics",
        "torch",
        "torchvision",
        "cv2",
        "numpy",
        "yaml",
        "PIL",
        "scipy",
        "pandas",
        "matplotlib",
        "requests",
        "psutil",
        "tqdm",
        "serial",
        "serial.tools.list_ports",
    ]
)

analysis = Analysis(
    [str(ROOT / "desktop_main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(analysis.pure)

exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="RailwayCrossingAI",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)

coll = COLLECT(
    exe,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=False,
    name="RailwayCrossingAI",
)
