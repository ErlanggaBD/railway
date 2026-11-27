"""Protokol teks untuk komunikasi PC <-> ESP32.

Satu frame berupa satu baris:

    TYPE|k=v;...*CS

``CS`` adalah CRC16-CCITT-FALSE 4 digit hex dari seluruh teks sebelum ``*``.
Modul ini satu-satunya tempat encode dan decode frame.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Mapping

__all__ = [
    "ALLOWED_TYPES",
    "DEFAULT_FORMAT",
    "Message",
    "ProtocolError",
    "ProtocolFormat",
    "crc16_ccitt",
    "decode",
    "encode",
    "format_from_mapping",
]


class ProtocolError(ValueError):
    """Frame tidak sesuai protokol."""


ALLOWED_TYPES = frozenset(
    {"STATE", "HEART", "MODULE", "ACK", "CMD", "PING", "PONG"}
)

REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    "STATE": ("palang", "alarm"),
    "HEART": ("seq",),
    "MODULE": ("module", "status"),
    "ACK": ("cmd", "status"),
    "CMD": ("cmd",),
    "PING": (),
    "PONG": (),
}

_TYPE_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
_KEY_RE = re.compile(r"^[A-Za-z0-9_]+$")


@dataclass(frozen=True)
class ProtocolFormat:
    """Pemisah dan batas frame. Nilai default mengikuti spesifikasi protokol."""

    type_separator: str = "|"
    assignment: str = "="
    field_separator: str = ";"
    checksum_prefix: str = "*"
    checksum_width: int = 4
    line_terminator: str = "\n"
    max_line_length: int = 256


DEFAULT_FORMAT = ProtocolFormat()


@dataclass(frozen=True)
class Message:
    """Pesan hasil decode, atau pesan yang siap diencode."""

    type: str
    fields: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "fields": dict(self.fields)}

    def __str__(self) -> str:
        return encode(self.type, self.fields)


def crc16_ccitt(data: bytes) -> int:
    """Hitung CRC16-CCITT-FALSE: poly 0x1021, init 0xFFFF, xorout 0x0000."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def format_from_mapping(config: Mapping[str, Any]) -> ProtocolFormat:
    """Bangun ProtocolFormat dari bagian ``protocol`` di settings.json."""
    return ProtocolFormat(
        type_separator=str(config["type_separator"]),
        assignment=str(config["assignment"]),
        field_separator=str(config["field_separator"]),
        checksum_prefix=str(config["checksum_prefix"]),
        checksum_width=int(config["checksum_width"]),
        line_terminator=str(config["line_terminator"]),
        max_line_length=int(config["max_line_length"]),
    )


def _validate_format(fmt: ProtocolFormat) -> None:
    for name in (
        "type_separator",
        "assignment",
        "field_separator",
        "checksum_prefix",
    ):
        value = getattr(fmt, name)
        if len(value) != 1:
            raise ProtocolError(f"{name} harus satu karakter")
    if fmt.line_terminator not in {"", "\n", "\r\n"}:
        raise ProtocolError("line_terminator harus '', '\\n', atau '\\r\\n'")
    if fmt.checksum_width != 4:
        raise ProtocolError("CRC16 memakai checksum_width 4")
    if int(fmt.max_line_length) < 16:
        raise ProtocolError("max_line_length terlalu kecil")


def _normalize_type(msg_type: Any) -> str:
    nama = str(msg_type).strip().upper()
    if not _TYPE_RE.fullmatch(nama):
        raise ProtocolError(f"tipe pesan tidak valid: {msg_type!r}")
    if nama not in ALLOWED_TYPES:
        raise ProtocolError(f"tipe pesan tidak dikenal: {nama}")
    return nama


def _field_text(value: Any, fmt: ProtocolFormat) -> str:
    if value is None:
        raise ProtocolError("nilai field tidak boleh None")
    if isinstance(value, bool):
        teks = "1" if value else "0"
    else:
        teks = str(value)
    if any(char in teks for char in ("\r", "\n")):
        raise ProtocolError("nilai field tidak boleh mengandung baris baru")
    terlarang = (
        fmt.type_separator,
        fmt.assignment,
        fmt.field_separator,
        fmt.checksum_prefix,
    )
    if any(char and char in teks for char in terlarang):
        raise ProtocolError(f"nilai field mengandung pemisah: {teks!r}")
    return teks


def _check_missing(msg_type: str, fields: Mapping[str, str]) -> None:
    kurang = [name for name in REQUIRED_FIELDS.get(msg_type, ()) if name not in fields]
    if kurang:
        daftar = ", ".join(kurang)
        raise ProtocolError(f"{msg_type} wajib punya field: {daftar}")


def encode(
    msg_type: str,
    fields: Mapping[str, Any] | None = None,
    *,
    fmt: ProtocolFormat = DEFAULT_FORMAT,
) -> str:
    """Encode pesan jadi frame tanpa terminator baris."""
    _validate_format(fmt)
    nama = _normalize_type(msg_type)
    bersih: dict[str, str] = {}
    for key, value in (fields or {}).items():
        kunci = str(key)
        if not _KEY_RE.fullmatch(kunci):
            raise ProtocolError(f"nama field tidak valid: {kunci!r}")
        bersih[kunci] = _field_text(value, fmt)
    _check_missing(nama, bersih)

    pasangan = [
        f"{kunci}{fmt.assignment}{nilai}" for kunci, nilai in bersih.items()
    ]
    body = nama + fmt.type_separator + fmt.field_separator.join(pasangan)
    if len(body) + len(fmt.checksum_prefix) + fmt.checksum_width > fmt.max_line_length:
        raise ProtocolError("frame melebihi max_line_length")
    checksum = crc16_ccitt(body.encode("ascii"))
    return f"{body}{fmt.checksum_prefix}{checksum:0{fmt.checksum_width}X}"


def decode(
    frame: str | bytes,
    *,
    fmt: ProtocolFormat = DEFAULT_FORMAT,
) -> Message:
    """Decode satu frame. CRC salah, field rusak, atau tipe asing ditolak."""
    _validate_format(fmt)
    if isinstance(frame, bytes):
        try:
            frame = frame.decode("ascii")
        except UnicodeDecodeError as exc:
            raise ProtocolError("frame bukan ASCII") from exc
    baris = str(frame).strip()
    if not baris:
        raise ProtocolError("frame kosong")
    if len(baris) > fmt.max_line_length:
        raise ProtocolError("frame melebihi max_line_length")
    if fmt.checksum_prefix not in baris:
        raise ProtocolError("checksum tidak ada")

    body, checksum = baris.rsplit(fmt.checksum_prefix, 1)
    pola = rf"[0-9A-Fa-f]{{{fmt.checksum_width}}}"
    if not re.fullmatch(pola, checksum):
        raise ProtocolError("format checksum tidak valid")
    sesuai = crc16_ccitt(body.encode("ascii"))
    if int(checksum, 16) != sesuai:
        raise ProtocolError(
            f"checksum tidak cocok: baca {checksum.upper()}, hitung {sesuai:04X}"
        )

    if fmt.type_separator not in body:
        raise ProtocolError("pemisah tipe tidak ada")
    nama_mentah, bagian_field = body.split(fmt.type_separator, 1)
    nama = _normalize_type(nama_mentah)

    fields: dict[str, str] = {}
    if bagian_field:
        for item in bagian_field.split(fmt.field_separator):
            if not item:
                raise ProtocolError("field kosong")
            if fmt.assignment not in item:
                raise ProtocolError(f"field bukan k=v: {item!r}")
            kunci, nilai = item.split(fmt.assignment, 1)
            if not _KEY_RE.fullmatch(kunci):
                raise ProtocolError(f"nama field tidak valid: {kunci!r}")
            if kunci in fields:
                raise ProtocolError(f"field ganda: {kunci}")
            fields[kunci] = _field_text(nilai, fmt)
    _check_missing(nama, fields)
    return Message(nama, fields)
