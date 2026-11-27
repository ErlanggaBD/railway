"""Entrypoint aplikasi web Railway Crossing AI System.

Jalankan:
    python main.py
    DETECTION_ENABLED=0 python main.py   # mode simulasi tanpa kamera/YOLO
"""

from __future__ import annotations

import uvicorn

from app import config

if __name__ == "__main__":
    uvicorn.run(
        "app.api:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
        log_level="info",
    )
