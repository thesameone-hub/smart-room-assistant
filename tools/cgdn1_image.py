"""Cross-platform ESP32 firmware image and Qingping CRC-32 validator.

Pure Python (no POSIX-only imports such as fcntl/termios) so both Windows 11
and Linux tools and pytest suites can validate CGDN1 firmware images before
flashing or OTA transfer.
"""
from __future__ import annotations

import hashlib
import struct
import zlib

APP_DESC_MAGIC = 0xABCD5432
SLOT_SIZE = 0x1E0000
MAX_SEGMENTS = 8

FLASH_MODES = {0: "QIO", 1: "QOUT", 2: "DIO", 3: "DOUT"}
FLASH_SIZES = {0: "1MB", 1: "2MB", 2: "4MB", 3: "8MB", 4: "16MB"}
FLASH_FREQS = {0: "40m", 1: "26m", 2: "20m", 0xF: "80m"}


def crc32_qp(data: bytes) -> int:
    """Qingping arch_ota_check_crc: reflected CRC-32, init 0, no final xor."""
    return ~zlib.crc32(data, 0xFFFFFFFF) & 0xFFFFFFFF


def crc_trailer_ok(data: bytes) -> bool:
    """Return True if the last 4 LE bytes match crc32_qp(data[:-4])."""
    return len(data) > 4 and struct.unpack("<I", data[-4:])[0] == crc32_qp(data[:-4])


def append_crc_trailer(data: bytes) -> bytes:
    """Append the 4-byte little-endian Qingping CRC-32 trailer."""
    return data + struct.pack("<I", crc32_qp(data))


def parse_segments(img: bytes) -> list[tuple[int, int]]:
    """Return list of (load_addr, length) tuples from an ESP32 image."""
    if len(img) < 24 or img[0] != 0xE9:
        raise ValueError("not an ESP32 app image (first byte must be 0xE9)")
    segments = img[1]
    pos = 24
    out: list[tuple[int, int]] = []
    for _ in range(segments):
        if pos + 8 > len(img):
            raise ValueError("image truncated in a segment header")
        load, size = struct.unpack_from("<II", img, pos)
        if pos + 8 + size > len(img):
            raise ValueError("image truncated in segment data")
        out.append((load, size))
        pos += 8 + size
    return out


def check_esp_image(img: bytes) -> dict:
    """Validate an ESP-IDF classic ESP32 app image (without CRC trailer).

    Raises ValueError on any structural, checksum, or SHA-256 mismatch.
    Returns a dict of parsed image facts including header fields and segment list.
    """
    if len(img) < 24 or img[0] != 0xE9:
        raise ValueError("not an ESP32 app image (first byte must be 0xE9)")
    segments = img[1]
    flash_mode_id = img[2]
    flash_size_freq = img[3]
    flash_size_id = (flash_size_freq >> 4) & 0x0F
    flash_freq_id = flash_size_freq & 0x0F
    entry = struct.unpack_from("<I", img, 4)[0]
    chip_id = struct.unpack_from("<H", img, 12)[0]
    hash_appended = img[23]
    if chip_id != 0:
        raise ValueError(f"image is for chip id {chip_id}, not the classic ESP32 (0)")

    pos = 24
    checksum = 0xEF
    first_seg: bytes | None = None
    seg_list: list[tuple[int, int]] = []
    for _ in range(segments):
        if pos + 8 > len(img):
            raise ValueError("image truncated in a segment header")
        load, size = struct.unpack_from("<II", img, pos)
        seg = img[pos + 8 : pos + 8 + size]
        if len(seg) != size:
            raise ValueError("image truncated in segment data")
        seg_list.append((load, size))
        if first_seg is None:
            first_seg = seg
        for b in seg:
            checksum ^= b
        pos += 8 + size

    pos += 15 - (pos % 16)
    if pos >= len(img) or img[pos] != checksum:
        raise ValueError("segment checksum mismatch (corrupt image)")
    end = pos + 1
    if hash_appended:
        if end + 32 > len(img):
            raise ValueError("image truncated in appended SHA-256")
        if hashlib.sha256(img[:end]).digest() != img[end : end + 32]:
            raise ValueError("appended SHA-256 mismatch (corrupt image)")
        end += 32

    facts: dict = {
        "size": len(img),
        "segments": segments,
        "segment_list": seg_list,
        "entry": hex(entry),
        "chip_id": chip_id,
        "flash_mode": FLASH_MODES.get(flash_mode_id, f"unknown({flash_mode_id})"),
        "flash_size": FLASH_SIZES.get(flash_size_id, f"unknown({flash_size_id})"),
        "flash_freq": FLASH_FREQS.get(flash_freq_id, f"unknown({flash_freq_id})"),
        "hash_appended": bool(hash_appended),
        "image_end": end,
        "extra_bytes": len(img) - end,
    }
    if first_seg and len(first_seg) >= 256 and struct.unpack_from("<I", first_seg, 0)[0] == APP_DESC_MAGIC:
        def _field(off: int, n: int) -> str:
            return first_seg[off : off + n].split(b"\0")[0].decode(errors="replace")

        facts.update(
            version=_field(16, 32),
            project=_field(48, 32),
            built=f"{_field(96, 16)} {_field(80, 16)}",
            idf=_field(112, 32),
        )
    return facts


def validate_cgdn1_image(img: bytes) -> dict:
    """Enforce all CGDN1 stock 4.8.5 + ESP-IDF 4.0.3 bootloader constraints."""
    facts = check_esp_image(img)
    if facts["extra_bytes"] != 0:
        raise ValueError(f"unexpected {facts['extra_bytes']} trailing bytes after ESP32 image")
    if not facts["hash_appended"]:
        raise ValueError("appended SHA-256 is required (hash_appended must be 1)")
    if facts["size"] > SLOT_SIZE:
        raise ValueError(f"image size {facts['size']} exceeds CGDN1 OTA slot limit {SLOT_SIZE:#x}")
    if facts["segments"] < 1 or facts["segments"] > MAX_SEGMENTS:
        raise ValueError(
            f"image has {facts['segments']} segments (must be 1..{MAX_SEGMENTS}; 9+ hangs stock OTA commit at 99%)"
        )
    if facts["flash_mode"] != "DIO":
        raise ValueError(f"flash mode is {facts['flash_mode']}, CGDN1 requires DIO")
    if facts["flash_freq"] != "80m":
        raise ValueError(f"flash freq is {facts['flash_freq']}, CGDN1 requires 80m")
    if facts["flash_size"] != "4MB":
        raise ValueError(f"flash size is {facts['flash_size']}, CGDN1 requires 4MB")

    for addr, length in facts["segment_list"]:
        end = addr + length
        if 0x40080000 <= addr <= 0x400BFFFF and end > 0x400A0000:
            raise ValueError(
                f"IRAM segment {addr:#x}+{length:#x} ends at {end:#x} (> 0x400A0000 IDF 4.0.3 bootloader limit)"
            )
        if 0x3FFAE000 <= addr <= 0x3FFFFFFF and end >= 0x3FFE0000:
            raise ValueError(
                f"DRAM segment {addr:#x}+{length:#x} reaches {end:#x} (>= 0x3FFE0000 IDF 4.0.3 bootloader limit)"
            )
    return facts
