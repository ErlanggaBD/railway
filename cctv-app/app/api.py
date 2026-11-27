"""API FastAPI untuk UI web Railway Crossing AI System."""

from __future__ import annotations

import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from . import __version__, config
from .paths import first_run_seed

first_run_seed()

from .config import (
    ZONE_HISTORY_FILE,
    ZoneConfig,
    ZoneRect,
    load_history,
    save_history,
)
from .detector import DetectionService
from .event_store import EventStore

store = EventStore()
service = DetectionService(store)

app = FastAPI(title="Railway Crossing AI System", version=__version__)
app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")
app.mount("/events", StaticFiles(directory=config.EVENT_DIR), name="events")
templates = Jinja2Templates(directory=config.TEMPLATE_DIR)


class ZonePayload(BaseModel):
    warning: Any
    critical: Any
    admin: str = "Administrator"
    apply: bool = True


class GatePayload(BaseModel):
    closed: bool


class ModePayload(BaseModel):
    mode: str


class RecPayload(BaseModel):
    active: bool


def _daftar_zona(data: Any) -> list[ZoneRect]:
    """Terima satu zona atau list zona dari request API."""
    items = data if isinstance(data, list) else [data]
    return [ZoneRect.from_dict(item) for item in items if isinstance(item, dict)]


def _naik_versi(versi: str) -> str:
    cocok = re.match(r"V(\d+)\.(\d+)", versi)
    if not cocok:
        return "V1.05"
    return f"V{cocok.group(1)}.{int(cocok.group(2)) + 1:02d}"


@app.on_event("startup")
def startup() -> None:
    service.start()


@app.on_event("shutdown")
def shutdown() -> None:
    service.stop()


@app.get("/")
def index(request: Request) -> Any:
    html = templates.env.get_template("index.html").render(
        {
            "request": request,
            "version": __version__,
            "location": f"{config.LOCATION_ID} | {config.LOCATION_NAME}",
            "camera": config.CAMERA_ID,
            "desktop": config.DESKTOP,
        }
    )
    return HTMLResponse(html)


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "versi": __version__, "deteksi": config.DETECTION_ENABLED}


@app.get("/api/state")
def api_state() -> dict[str, Any]:
    state = dict(service.state)
    state["events"] = store.get_recent(5)
    state["zones"] = service.zones.to_dict()
    state["versi"] = __version__
    return state


@app.get("/api/events")
def api_events(limit: int = 50) -> dict[str, Any]:
    return {"events": store.get_events(limit)}


@app.get("/api/stats")
def api_stats(periode: str = "hari_ini", tanggal: str | None = None) -> dict[str, Any]:
    return store.get_stats(periode, tanggal)


@app.get("/api/export")
def api_export() -> Any:
    path = store.export_csv(config.EVENT_DIR / "rekap_kendaraan.csv")
    return FileResponse(str(path), filename="rekap_kendaraan.csv", media_type="text/csv")


@app.get("/video_feed")
def video_feed() -> StreamingResponse:
    def generator():
        while True:
            frame = service.get_frame()
            if frame is not None:
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
                )
            time.sleep(0.05)

    return StreamingResponse(
        generator(), media_type="multipart/x-mixed-replace; boundary=frame"
    )


@app.get("/api/zones")
def api_zones() -> dict[str, Any]:
    return service.zones.to_dict()


@app.post("/api/zones")
def api_zones_save(payload: ZonePayload) -> dict[str, Any]:
    with service.lock:
        lama = service.zones
        versi = _naik_versi(lama.version) if payload.apply else lama.version
        riwayat = load_history()
        if payload.apply:
            riwayat.append(lama.to_dict())
            save_history(riwayat)
        baru = ZoneConfig(
            warning=_daftar_zona(payload.warning),
            critical=_daftar_zona(payload.critical),
            version=versi,
            updated_at=datetime.now().isoformat(timespec="seconds"),
            admin=payload.admin,
            camera_id=config.CAMERA_ID,
        )
        service.set_zones(baru)
        return baru.to_dict()


@app.post("/api/zones/previous")
def api_zones_previous() -> dict[str, Any]:
    riwayat = load_history()
    if not riwayat:
        return {"error": "Belum ada versi sebelumnya."}
    data = riwayat.pop()
    save_history(riwayat)
    baru = ZoneConfig(
        warning=_daftar_zona(data.get("warning")),
        critical=_daftar_zona(data.get("critical")),
        version=str(data.get("version", "V1.04")),
        updated_at=datetime.now().isoformat(timespec="seconds"),
        admin=str(data.get("admin", "Administrator")),
        camera_id=config.CAMERA_ID,
    )
    service.set_zones(baru)
    return baru.to_dict()


@app.post("/api/gate")
def api_gate(payload: GatePayload) -> dict[str, Any]:
    service.set_gate(payload.closed)
    return {"palang": "TERTUTUP" if payload.closed else "TERBUKA"}


@app.post("/api/mode")
def api_mode(payload: ModePayload) -> dict[str, str]:
    service.set_mode(payload.mode)
    return {"mode": service.mode}


@app.post("/api/rec")
def api_rec(payload: RecPayload) -> dict[str, bool]:
    service.set_recording(payload.active)
    return {"recording": service.recording}


@app.post("/api/screenshot")
def api_screenshot() -> dict[str, str]:
    return {"path": service.screenshot()}
