"""API FastAPI untuk UI web Railway Crossing AI System."""

from __future__ import annotations

import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from . import __version__, config
from .config import (
    ZONE_HISTORY_FILE,
    ZoneConfig,
    ZoneRect,
    load_history,
    save_history,
)
from .detector import DetectionService
from .event_store import EventStore
from .serial_link import list_ports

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


class SourcePayload(BaseModel):
    source: str = ""
    label: str = ""


def _normalisasi_sumber(source: str) -> str:
    """Terima URL RTSP/HTTP(S), index kamera, atau file video yang ada."""
    nilai = str(source).strip()
    if not nilai:
        # Kosong = kosongkan monitoring, jangan balik ke video default.
        return ""
    if nilai.lower().startswith(("rtsp://", "http://", "https://")):
        return nilai
    if nilai.isdigit():
        return nilai
    if (config.ROOT / nilai).is_file() or Path(nilai).is_file():
        return nilai
    raise HTTPException(
        status_code=400,
        detail=(
            "Sumber tidak dikenali. Pakai rtsp://..., http(s)://.../index.m3u8, "
            "index kamera (0), atau path file video."
        ),
    )


def _mask_source(source: Any) -> str:
    """Samarkan user:password pada URL RTSP/HTTP sebelum dikirim ke UI."""
    nilai = str(source or "")
    return re.sub(
        r"(?i)\b([a-z][a-z0-9+.-]*://)[^/@\s]+:[^/@\s]+@",
        r"\1***:***@",
        nilai,
    )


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
        }
    )
    return HTMLResponse(html)


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "versi": __version__, "deteksi": config.DETECTION_ENABLED}


@app.get("/api/source")
def api_source() -> dict[str, Any]:
    return service.get_source()


@app.post("/api/source")
def api_source_set(payload: SourcePayload) -> dict[str, Any]:
    sumber = _normalisasi_sumber(payload.source)
    hasil = service.set_source(sumber, payload.label)
    if hasil["status"] == "Gagal":
        raise HTTPException(
            status_code=400, detail=hasil.get("error") or "Gagal membuka sumber"
        )
    config.save_source(sumber, payload.label)
    return hasil


@app.get("/api/state")
def api_state() -> dict[str, Any]:
    state = dict(service.state)
    state["events"] = store.get_recent(5)
    state["zones"] = service.zones.to_dict()
    state["versi"] = __version__
    kamera = state.get("kamera")
    if isinstance(kamera, dict):
        kamera["sumber"] = _mask_source(kamera.get("sumber"))
    return state


@app.get("/api/events")
def api_events(
    limit: int = 50,
    zona: str | None = None,
    jenis: str | None = None,
    periode: str = "semua",
    tanggal: str | None = None,
    sumber: str | None = None,
    tipe: str | None = None,
) -> dict[str, Any]:
    return {
        "events": store.get_all_events(
            limit, zona, jenis, periode, tanggal, sumber, tipe
        ),
        "filter": {
            "zona": zona or "",
            "jenis": jenis or "",
            "periode": periode,
            "tanggal": tanggal or "",
            "sumber": sumber or "semua",
            "tipe": tipe or "",
        },
    }


@app.get("/api/hardware/events")
def api_hardware_events(
    limit: int = 50,
    periode: str = "semua",
    tanggal: str | None = None,
    tipe: str | None = None,
) -> dict[str, Any]:
    return {
        "events": store.get_hardware_events(limit, periode, tanggal, tipe),
        "filter": {
            "periode": periode,
            "tanggal": tanggal or "",
            "tipe": tipe or "",
        },
    }


@app.get("/api/recordings")
def api_recordings() -> dict[str, Any]:
    config.REC_DIR.mkdir(parents=True, exist_ok=True)
    hasil = []
    for path in config.REC_DIR.iterdir():
        if not path.is_file() or path.suffix.lower() != ".mp4":
            continue
        try:
            info = path.stat()
        except OSError:
            continue
        hasil.append(
            {
                "nama": path.name,
                "ukuran": info.st_size,
                "waktu": datetime.fromtimestamp(info.st_mtime).isoformat(
                    timespec="seconds"
                ),
                "url": f"/recordings/{path.name}",
            }
        )
    hasil.sort(key=lambda item: item["waktu"], reverse=True)
    return {
        "recordings": hasil,
        "folder": str(config.REC_DIR.relative_to(config.ROOT)),
        "aktif": service.recording,
    }


@app.get("/recordings/{filename}")
def recordings_file(filename: str) -> Any:
    if not re.fullmatch(r"[A-Za-z0-9._-]+", filename):
        raise HTTPException(status_code=400, detail="Nama file tidak valid")
    path = (config.REC_DIR / filename).resolve()
    if path.parent != config.REC_DIR.resolve() or not path.is_file():
        raise HTTPException(status_code=404, detail="File rekaman tidak ditemukan")
    return FileResponse(str(path), filename=filename, media_type="video/mp4")


@app.get("/api/config")
def api_config() -> dict[str, Any]:
    sumber = config.load_source_info()
    return {
        "versi": __version__,
        "waktu": datetime.now().isoformat(timespec="seconds"),
        "lokasi": {
            "id": config.LOCATION_ID,
            "nama": config.LOCATION_NAME,
        },
        "kamera": {
            "id": config.CAMERA_ID,
            "sumber": _mask_source(sumber["source"]),
            "label": sumber["label"],
            "status": service.get_source()["status"],
            "updated_at": sumber["updated_at"],
        },
        "deteksi": config.DETECTION_ENABLED,
        "model": config.MODEL_PATH,
        "lebar_stream": config.STREAM_WIDTH,
        "zona": {
            "version": service.zones.version,
            "updated_at": service.zones.updated_at,
            "admin": service.zones.admin,
            "warning": len(service.zones.warning),
            "critical": len(service.zones.critical),
        },
        "path": {
            "database": str(config.DB_FILE.relative_to(config.ROOT)),
            "event": str(config.EVENT_DIR.relative_to(config.ROOT)),
            "rekaman": str(config.REC_DIR.relative_to(config.ROOT)),
            "sumber": str(config.SOURCE_FILE.relative_to(config.ROOT)),
        },
    }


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
    diterapkan = service.set_gate(payload.closed)
    hasil = service.get_gate()
    hasil["diterapkan"] = diterapkan
    return hasil


@app.get("/api/settings")
def api_settings() -> dict[str, Any]:
    return {
        "settings": service.hardware.get_settings(),
        "status": service.hardware.get_status(),
    }


@app.post("/api/settings")
def api_update_settings(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        settings = service.hardware.update_settings(payload)
    except (ValueError, KeyError, OSError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "settings": settings,
        "status": service.hardware.get_status(),
    }


@app.get("/api/ports")
def api_ports() -> dict[str, Any]:
    try:
        ports = list_ports()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "ports": ports,
        "current": str(service.hardware.settings["serial"].get("port", "")),
    }


@app.get("/api/hardware")
def api_hardware() -> dict[str, Any]:
    return service.hardware.get_status()


@app.post("/api/hardware/test")
def api_hardware_test() -> dict[str, Any]:
    return service.hardware.test_link()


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
