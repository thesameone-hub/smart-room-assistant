#!/usr/bin/env python3
"""Deterministic 1/2/4-bpp OLED bitmap font generator for Smart Room Assistant (CGDN1).

Generates flash-resident C++ bitmap font headers (components/cgdn1_display/ui_font_data.h),
compact browser preview font data (integrations/dashboard/oled-fonts.js), and validated
custom build-time font packages from local TTF/OTF files.

Uses only Python stdlib + Pillow (already in .venv) — zero external dependencies.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
MAX_FONT_FILE_BYTES = 5 * 1024 * 1024  # 5 MiB safety cap for custom TTF/OTF inputs

# Required glyph subsets
HERO_CHARS = "0123456789:.-+%° "
HERO_XL_CHARS = "0123456789.- "
CLOCK12_CHARS = "0123456789:- "
# ASCII 32..126 plus degree, micro, superscript 3, middle dot, en-dash, arrow
TEXT_CHARS = (
    "".join(chr(c) for c in range(32, 127))
    + "\u00b0\u00b5\u00b3\u00b7\u2013\u2192"
)

# Built-in font catalog: calibrated per family based on measured cap-height & glyph bounds.
# V0.5.2: Substantially larger hero numerals (56 px Inter/Atkinson, 50 px Plex Mono) with
# native 4-bpp anti-aliasing for Panel B (CH1120) and automatic 1-bpp fallback for Panel A.
BUILTIN_SPECS = [
    # Inter (OFL-1.1, Rasmus Andersson)
    {
        "id": "inter_hero_med",
        "family": "Inter",
        "role": "hero_medium",
        "ttf": "assets/fonts/inter/Inter-Variable.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/inter/OFL.txt",
        "size": 50,
        "axes": [32, 600],  # opsz=32, wght=600
        "chars": HERO_CHARS,
        "tabular_digits": True,
        "threshold": 115,
    },
    {
        "id": "inter_hero_bold",
        "family": "Inter",
        "role": "hero_bold",
        "ttf": "assets/fonts/inter/Inter-Variable.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/inter/OFL.txt",
        "size": 48,
        "axes": [32, 800],  # ExtraBold
        "chars": HERO_CHARS,
        "tabular_digits": True,
        "threshold": 110,
    },
    {
        "id": "inter_hero_xl",
        "family": "Inter",
        "role": "hero_xl",
        "ttf": "assets/fonts/inter/Inter-Variable.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/inter/OFL.txt",
        "size": 62,
        "axes": [32, 700],  # Format-specific XL numerals for short sensors (PM/RH) under Large preset
        "chars": HERO_XL_CHARS,
        "tabular_digits": True,
        "threshold": 112,
    },
    {
        "id": "inter_clock12_med",
        "family": "Inter",
        "role": "clock12_medium",
        "ttf": "assets/fonts/inter/Inter-Variable.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/inter/OFL.txt",
        "size": 41,
        "axes": [32, 600],
        "chars": CLOCK12_CHARS,
        "tabular_digits": True,
        "threshold": 115,
        "firmware_only": True,
    },
    {
        "id": "inter_clock12_bold",
        "family": "Inter",
        "role": "clock12_bold",
        "ttf": "assets/fonts/inter/Inter-Variable.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/inter/OFL.txt",
        "size": 39,
        "axes": [32, 800],
        "chars": CLOCK12_CHARS,
        "tabular_digits": True,
        "threshold": 110,
        "firmware_only": True,
    },
    {
        "id": "inter_heading",
        "family": "Inter",
        "role": "heading",
        "ttf": "assets/fonts/inter/Inter-Variable.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/inter/OFL.txt",
        "size": 15,
        "axes": [18, 700],
        "chars": TEXT_CHARS,
        "tabular_digits": True,
        "threshold": 118,
    },
    {
        "id": "inter_body_lg",
        "family": "Inter",
        "role": "body_large",
        "ttf": "assets/fonts/inter/Inter-Variable.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/inter/OFL.txt",
        "size": 14,
        "axes": [14, 500],
        "chars": TEXT_CHARS,
        "tabular_digits": True,
        "threshold": 118,
    },
    {
        "id": "inter_body_md",
        "family": "Inter",
        "role": "body_normal",
        "ttf": "assets/fonts/inter/Inter-Variable.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/inter/OFL.txt",
        "size": 12,
        "axes": [14, 550],
        "chars": TEXT_CHARS,
        "tabular_digits": True,
        "threshold": 115,
    },
    {
        "id": "inter_body_sm",
        "family": "Inter",
        "role": "body_compact",
        "ttf": "assets/fonts/inter/Inter-Variable.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/inter/OFL.txt",
        "size": 11,
        "axes": [14, 550],
        "chars": TEXT_CHARS,
        "tabular_digits": True,
        "threshold": 112,
    },
    # Atkinson Hyperlegible Next (OFL-1.1, Braille Institute)
    {
        "id": "atkinson_hero_med",
        "family": "Atkinson Hyperlegible Next",
        "role": "hero_medium",
        "ttf": "assets/fonts/atkinson/AtkinsonHyperlegibleNext-Variable.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/atkinson/OFL.txt",
        "size": 50,
        "axes": [600],
        "chars": HERO_CHARS,
        "tabular_digits": True,
        "threshold": 115,
    },
    {
        "id": "atkinson_hero_bold",
        "family": "Atkinson Hyperlegible Next",
        "role": "hero_bold",
        "ttf": "assets/fonts/atkinson/AtkinsonHyperlegibleNext-Variable.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/atkinson/OFL.txt",
        "size": 48,
        "axes": [800],
        "chars": HERO_CHARS,
        "tabular_digits": True,
        "threshold": 110,
    },
    {
        "id": "atkinson_hero_xl",
        "family": "Atkinson Hyperlegible Next",
        "role": "hero_xl",
        "ttf": "assets/fonts/atkinson/AtkinsonHyperlegibleNext-Variable.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/atkinson/OFL.txt",
        "size": 62,
        "axes": [700],
        "chars": HERO_XL_CHARS,
        "tabular_digits": True,
        "threshold": 112,
    },
    {
        "id": "atkinson_clock12_med",
        "family": "Atkinson Hyperlegible Next",
        "role": "clock12_medium",
        "ttf": "assets/fonts/atkinson/AtkinsonHyperlegibleNext-Variable.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/atkinson/OFL.txt",
        "size": 41,
        "axes": [600],
        "chars": CLOCK12_CHARS,
        "tabular_digits": True,
        "threshold": 115,
        "firmware_only": True,
    },
    {
        "id": "atkinson_clock12_bold",
        "family": "Atkinson Hyperlegible Next",
        "role": "clock12_bold",
        "ttf": "assets/fonts/atkinson/AtkinsonHyperlegibleNext-Variable.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/atkinson/OFL.txt",
        "size": 39,
        "axes": [800],
        "chars": CLOCK12_CHARS,
        "tabular_digits": True,
        "threshold": 110,
        "firmware_only": True,
    },
    {
        "id": "atkinson_heading",
        "family": "Atkinson Hyperlegible Next",
        "role": "heading",
        "ttf": "assets/fonts/atkinson/AtkinsonHyperlegibleNext-Variable.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/atkinson/OFL.txt",
        "size": 15,
        "axes": [700],
        "chars": TEXT_CHARS,
        "tabular_digits": True,
        "threshold": 115,
    },
    {
        "id": "atkinson_body_lg",
        "family": "Atkinson Hyperlegible Next",
        "role": "body_large",
        "ttf": "assets/fonts/atkinson/AtkinsonHyperlegibleNext-Variable.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/atkinson/OFL.txt",
        "size": 14,
        "axes": [550],
        "chars": TEXT_CHARS,
        "tabular_digits": True,
        "threshold": 115,
    },
    {
        "id": "atkinson_body_md",
        "family": "Atkinson Hyperlegible Next",
        "role": "body_normal",
        "ttf": "assets/fonts/atkinson/AtkinsonHyperlegibleNext-Variable.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/atkinson/OFL.txt",
        "size": 12,
        "axes": [550],
        "chars": TEXT_CHARS,
        "tabular_digits": True,
        "threshold": 112,
    },
    {
        "id": "atkinson_body_sm",
        "family": "Atkinson Hyperlegible Next",
        "role": "body_compact",
        "ttf": "assets/fonts/atkinson/AtkinsonHyperlegibleNext-Variable.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/atkinson/OFL.txt",
        "size": 11,
        "axes": [550],
        "chars": TEXT_CHARS,
        "tabular_digits": True,
        "threshold": 110,
    },
    # IBM Plex Mono (OFL-1.1, IBM Corp.)
    {
        "id": "plex_hero_med",
        "family": "IBM Plex Mono",
        "role": "hero_medium",
        "ttf": "assets/fonts/ibm_plex_mono/IBMPlexMono-Medium.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/ibm_plex_mono/OFL.txt",
        "size": 46,
        "axes": None,
        "chars": HERO_CHARS,
        "tabular_digits": True,
        "threshold": 115,
    },
    {
        "id": "plex_hero_bold",
        "family": "IBM Plex Mono",
        "role": "hero_bold",
        "ttf": "assets/fonts/ibm_plex_mono/IBMPlexMono-Bold.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/ibm_plex_mono/OFL.txt",
        "size": 46,
        "axes": None,
        "chars": HERO_CHARS,
        "tabular_digits": True,
        "threshold": 110,
    },
    {
        "id": "plex_hero_xl",
        "family": "IBM Plex Mono",
        "role": "hero_xl",
        "ttf": "assets/fonts/ibm_plex_mono/IBMPlexMono-Bold.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/ibm_plex_mono/OFL.txt",
        "size": 58,
        "axes": None,
        "chars": HERO_XL_CHARS,
        "tabular_digits": True,
        "threshold": 112,
    },
    {
        "id": "plex_clock12_med",
        "family": "IBM Plex Mono",
        "role": "clock12_medium",
        "ttf": "assets/fonts/ibm_plex_mono/IBMPlexMono-Medium.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/ibm_plex_mono/OFL.txt",
        "size": 40,
        "axes": None,
        "chars": CLOCK12_CHARS,
        "tabular_digits": True,
        "threshold": 115,
        "firmware_only": True,
    },
    {
        "id": "plex_clock12_bold",
        "family": "IBM Plex Mono",
        "role": "clock12_bold",
        "ttf": "assets/fonts/ibm_plex_mono/IBMPlexMono-Bold.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/ibm_plex_mono/OFL.txt",
        "size": 40,
        "axes": None,
        "chars": CLOCK12_CHARS,
        "tabular_digits": True,
        "threshold": 110,
        "firmware_only": True,
    },
    {
        "id": "plex_heading",
        "family": "IBM Plex Mono",
        "role": "heading",
        "ttf": "assets/fonts/ibm_plex_mono/IBMPlexMono-Bold.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/ibm_plex_mono/OFL.txt",
        "size": 14,
        "axes": None,
        "chars": TEXT_CHARS,
        "tabular_digits": True,
        "threshold": 115,
    },
    {
        "id": "plex_body_lg",
        "family": "IBM Plex Mono",
        "role": "body_large",
        "ttf": "assets/fonts/ibm_plex_mono/IBMPlexMono-Medium.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/ibm_plex_mono/OFL.txt",
        "size": 13,
        "axes": None,
        "chars": TEXT_CHARS,
        "tabular_digits": True,
        "threshold": 115,
    },
    {
        "id": "plex_body_md",
        "family": "IBM Plex Mono",
        "role": "body_normal",
        "ttf": "assets/fonts/ibm_plex_mono/IBMPlexMono-Medium.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/ibm_plex_mono/OFL.txt",
        "size": 11,
        "axes": None,
        "chars": TEXT_CHARS,
        "tabular_digits": True,
        "threshold": 110,
    },
    {
        "id": "plex_body_sm",
        "family": "IBM Plex Mono",
        "role": "body_compact",
        "ttf": "assets/fonts/ibm_plex_mono/IBMPlexMono-Medium.ttf",
        "license": "OFL-1.1",
        "license_file": "assets/fonts/ibm_plex_mono/OFL.txt",
        "size": 10,
        "axes": None,
        "chars": TEXT_CHARS,
        "tabular_digits": True,
        "threshold": 108,
    },
]


@dataclass
class GlyphEntry:
    codepoint: int
    w: int
    h: int
    x_off: int
    y_off: int
    x_adv: int
    bitmap: bytes


@dataclass
class RasterFont:
    id: str
    family: str
    role: str
    size: int
    line_height: int
    ascent: int
    bpp: int
    glyphs: List[GlyphEntry]
    source_sha256: str
    license: str
    missing_chars: List[str]

    @property
    def bitmap_bytes(self) -> int:
        return sum(len(g.bitmap) for g in self.glyphs)

    @property
    def flash_bytes(self) -> int:
        # 12 bytes per UiGlyph + bitmap payload + 24 byte UiBitmapFont struct
        return 24 + len(self.glyphs) * 12 + self.bitmap_bytes


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def validate_font_file(path: Path) -> None:
    if not path.is_file():
        raise ValueError(f"Font file not found: {path}")
    ext = path.suffix.lower()
    if ext not in (".ttf", ".otf"):
        raise ValueError(f"Unsupported font extension '{ext}'; expected .ttf or .otf")
    size = path.stat().st_size
    if size == 0 or size > MAX_FONT_FILE_BYTES:
        raise ValueError(f"Font file size {size} B outside allowed (1..{MAX_FONT_FILE_BYTES} B)")
    head = path.read_bytes()[:4]
    if head not in (b"\x00\x01\x00\x00", b"OTTO", b"true", b"ttcf"):
        raise ValueError(f"Invalid TTF/OTF magic header: {head!r}")


def load_font(path: Path, size: int, axes: Optional[Sequence[float]] = None) -> ImageFont.FreeTypeFont:
    # Basic layout on every platform: raqm (default on Linux wheels) rounds some advances differently.
    font = ImageFont.truetype(str(path), size=size, layout_engine=ImageFont.Layout.BASIC)
    if axes:
        try:
            font.set_variation_by_axes(list(axes))
        except Exception:
            pass
    return font


def has_glyph(font: ImageFont.FreeTypeFont, ch: str) -> bool:
    if ch == " ":
        return True
    try:
        mask = font.getmask(ch, mode="L")
        if mask.size[0] == 0 and mask.size[1] == 0:
            return False
        # Compare against U+FFFD/.notdef if distinct
        notdef = font.getmask("\ufffd", mode="L")
        if ch != "\ufffd" and mask.size == notdef.size and bytes(mask) == bytes(notdef):
            return False
        return True
    except Exception:
        return False


def rasterize_font(
    *,
    font_id: str,
    family: str,
    role: str,
    ttf_path: Path,
    size: int,
    chars: str,
    axes: Optional[Sequence[float]] = None,
    tabular_digits: bool = True,
    threshold: int = 115,
    bpp: int = 4,
    license_name: str = "Unknown",
    fallback_ttf: Optional[Path] = None,
    fallback_axes: Optional[Sequence[float]] = None,
) -> RasterFont:
    if bpp not in (1, 2, 4):
        raise ValueError(f"Unsupported bpp={bpp}; expected 1, 2, or 4")
    validate_font_file(ttf_path)
    font = load_font(ttf_path, size, axes)
    fb_font = load_font(fallback_ttf, size, fallback_axes) if fallback_ttf else None
    src_sha = sha256_file(ttf_path)

    ascent_px, descent_px = font.getmetrics()
    # Compute baseline-referenced metrics using representative tall/descender chars
    ref_chars = [c for c in ("H", "0", "8", "g", "y") if c in chars] or ["0"]
    top_min = 999
    bot_max = -999
    for rc in ref_chars:
        bb = font.getbbox(rc, anchor="ls")
        if bb:
            top_min = min(top_min, bb[1])
            bot_max = max(bot_max, bb[3])
    if top_min == 999:
        top_min, bot_max = -ascent_px, descent_px
    # Baseline sits at (-top_min) below y=0 so cap-top is at y=0
    baseline_from_top = max(1, -top_min)
    line_height = max(size, bot_max - top_min + 2)

    # First pass: compute uniform tabular digit advance if requested
    digit_adv = 0
    if tabular_digits:
        for d in "0123456789":
            if d in chars:
                adv = int(round(font.getlength(d)))
                bb = font.getbbox(d, anchor="lt")
                bw = (bb[2] - bb[0]) if bb else adv
                digit_adv = max(digit_adv, adv, bw + 1)

    unique_cps = sorted({ord(c) for c in chars})
    glyphs: List[GlyphEntry] = []
    missing: List[str] = []

    for cp in unique_cps:
        ch = chr(cp)
        active_font = font
        if not has_glyph(font, ch):
            if fb_font is not None and has_glyph(fb_font, ch):
                active_font = fb_font
            else:
                missing.append(ch)
                continue
        raw_adv = max(1, int(round(active_font.getlength(ch))))
        if ch == " ":
            glyphs.append(GlyphEntry(cp, 0, 0, 0, 0, raw_adv, b""))
            continue

        # Render onto padded canvas aligned to a common typographic baseline (anchor="ls")
        pad = 8
        cw = max(size * 2 + pad * 2, raw_adv + pad * 2)
        ch_h = size * 2 + pad * 2
        base_y = pad + baseline_from_top
        img = Image.new("L", (cw, ch_h), 0)
        draw = ImageDraw.Draw(img)
        draw.text((pad, base_y), ch, fill=255, font=active_font, anchor="ls")

        # Quantize alpha to requested bit depth (1, 2, or 4 bpp)
        if bpp == 1:
            eff_thresh = min(threshold, 98) if size <= 13 else threshold
            q_img = img.point(lambda p: 255 if p >= eff_thresh else 0, mode="L")
        elif bpp == 2:
            # 4 levels: 0, 1, 2, 3 (mapped to 0, 85, 170, 255); prune faint <24 halo
            q_img = img.point(lambda p: 0 if p < 24 else min(3, (p * 3 + 127) // 255), mode="L")
        else:
            # 16 levels: 0..15 (native CH1120 4-bpp); prune faint <12 halo
            q_img = img.point(lambda p: 0 if p < 12 else min(15, (p * 15 + 127) // 255), mode="L")

        bbox = q_img.getbbox()
        if not bbox:
            adv = digit_adv if (tabular_digits and ch.isdigit()) else raw_adv
            glyphs.append(GlyphEntry(cp, 0, 0, 0, 0, adv, b""))
            continue

        x0, y0, x1, y1 = bbox
        gw = x1 - x0
        gh = y1 - y0
        x_off = x0 - pad
        y_off = y0 - pad  # relative to y=0 (cap-top); baseline is at baseline_from_top

        adv = raw_adv
        if tabular_digits and ch.isdigit():
            adv = digit_adv
            # Center narrower digits (like '1') inside the tabular cell
            x_off = max(0, (adv - gw) // 2)

        # Pack row-major MSB-first, byte-aligned per row
        px = q_img.load()
        if bpp == 1:
            stride = (gw + 7) // 8
            buf = bytearray(stride * gh)
            for r in range(gh):
                for c in range(gw):
                    if px[x0 + c, y0 + r]:
                        buf[r * stride + (c >> 3)] |= 0x80 >> (c & 7)
        elif bpp == 2:
            stride = (gw + 3) // 4
            buf = bytearray(stride * gh)
            for r in range(gh):
                for c in range(gw):
                    v = px[x0 + c, y0 + r] & 0x03
                    if v:
                        buf[r * stride + (c >> 2)] |= v << (6 - 2 * (c & 3))
        else:
            stride = (gw + 1) // 2
            buf = bytearray(stride * gh)
            for r in range(gh):
                for c in range(gw):
                    v = px[x0 + c, y0 + r] & 0x0F
                    if v:
                        buf[r * stride + (c >> 1)] |= v << (4 if (c & 1) == 0 else 0)

        glyphs.append(
            GlyphEntry(
                codepoint=cp,
                w=gw,
                h=gh,
                x_off=max(-128, min(127, x_off)),
                y_off=max(-128, min(127, y_off)),
                x_adv=max(1, min(255, adv)),
                bitmap=bytes(buf),
            )
        )

    return RasterFont(
        id=font_id,
        family=family,
        role=role,
        size=size,
        line_height=line_height,
        ascent=baseline_from_top,
        bpp=bpp,
        glyphs=glyphs,
        source_sha256=src_sha,
        license=license_name,
        missing_chars=missing,
    )


def emit_cpp_header(fonts: Sequence[RasterFont], out_path: Path, header_guard_comment: str) -> None:
    lines: List[str] = [
        f"// {out_path.name} — {header_guard_comment}",
        "// AUTO-GENERATED by tools/cgdn1_font_gen.py. Do not edit manually.",
        "// Flash-resident 1-bpp monochrome bitmap fonts (zero runtime DRAM allocation).",
        "#pragma once",
        "",
        "#include <cstdint>",
        "#include <cstddef>",
        "",
        "namespace esphome::cgdn1_display {",
        "",
        "struct UiGlyph {",
        "  uint16_t codepoint;",
        "  uint8_t w;",
        "  uint8_t h;",
        "  int8_t x_off;",
        "  int8_t y_off;",
        "  uint8_t x_adv;",
        "  uint8_t pad;",
        "  uint32_t data_off;",
        "};",
        "",
        "struct UiBitmapFont {",
        "  const char *id;",
        "  uint8_t size;",
        "  uint8_t line_height;",
        "  uint8_t ascent;",
        "  uint8_t bpp;",
        "  uint16_t glyph_count;",
        "  const UiGlyph *glyphs;",
        "  const uint8_t *bitmap;",
        "};",
        "",
    ]

    total_flash = 0
    for f in fonts:
        total_flash += f.flash_bytes
        lines.append(
            f"// {f.family} ({f.role}, {f.size}px, {f.bpp}-bpp, {f.license}, sha256={f.source_sha256[:12]}, ~{f.flash_bytes} B)"
        )
        # Emit bitmap byte array
        blob = bytearray()
        offsets: List[int] = []
        for g in f.glyphs:
            offsets.append(len(blob))
            blob.extend(g.bitmap)
        if not blob:
            blob.append(0)

        lines.append(f"inline constexpr uint8_t FONT_BMP_{f.id.upper()}[{len(blob)}] = {{")
        for i in range(0, len(blob), 16):
            chunk = ", ".join(f"0x{b:02X}" for b in blob[i : i + 16])
            lines.append(f"    {chunk},")
        lines.append("};")

        lines.append(f"inline constexpr UiGlyph FONT_GLYPHS_{f.id.upper()}[{len(f.glyphs)}] = {{")
        for g, off in zip(f.glyphs, offsets):
            lines.append(
                f"    {{0x{g.codepoint:04X}u, {g.w}u, {g.h}u, {g.x_off}, {g.y_off}, {g.x_adv}u, 0u, {off}u}},"
            )
        lines.append("};")

        lines.append(
            f"inline constexpr UiBitmapFont FONT_{f.id.upper()} = {{"
            f'"{f.id}", {f.size}u, {f.line_height}u, {f.ascent}u, {f.bpp}u, {len(f.glyphs)}u, '
            f"FONT_GLYPHS_{f.id.upper()}, FONT_BMP_{f.id.upper()}"
            "};"
        )
        lines.append("")

    lines.append(f"inline constexpr uint32_t UI_FONT_DATA_TOTAL_BYTES = {total_flash}u;")
    lines.append("")
    lines.append("}  // namespace esphome::cgdn1_display")
    lines.append("")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def emit_js_font_pack(
    fonts: Sequence[RasterFont],
    out_path: Path,
    extra_entries: Optional[Dict[str, dict]] = None,
) -> None:
    """Emit compact JS bitmap font pack for pixel-accurate browser OLED preview."""
    pack: Dict[str, dict] = {}
    for f in fonts:
        blob = bytearray()
        glyph_map: Dict[str, List[int]] = {}
        for g in f.glyphs:
            off = len(blob)
            blob.extend(g.bitmap)
            glyph_map[str(g.codepoint)] = [g.w, g.h, g.x_off, g.y_off, g.x_adv, off]
        pack[f.id] = {
            "s": f.size,
            "lh": f.line_height,
            "a": f.ascent,
            "bpp": f.bpp,
            "g": glyph_map,
            "b": base64.b64encode(bytes(blob)).decode("ascii"),
        }
    if extra_entries:
        for k, v in extra_entries.items():
            if k not in pack:
                pack[k] = v
    js = (
        '"use strict";\n'
        "/* AUTO-GENERATED by tools/cgdn1_font_gen.py — OLED bitmap fonts (1/2/4-bpp) for oled-preview.js */\n"
        f"window.CGDN1_OLED_FONTS = {json.dumps(pack, separators=(',', ':'))};\n"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(js, encoding="utf-8", newline="\n")


def js_pack_specs(specs: Sequence[dict] = BUILTIN_SPECS) -> List[dict]:
    """Return built-in font specs included in oled-fonts.js (excludes firmware-only 12h clock fonts)."""
    return [s for s in specs if not s.get("firmware_only")]


def _raster_ink_width(rf: RasterFont, text: str) -> int:
    gmap = {g.codepoint: g for g in rf.glyphs}
    cursor = 0
    left = None
    right = None
    for ch in text:
        g = gmap.get(ord(ch))
        if g is None:
            continue
        if g.w:
            l = cursor + g.x_off
            r = l + g.w
            left = l if left is None else min(left, l)
            right = r if right is None else max(right, r)
        cursor += g.x_adv
    return 0 if left is None or right is None else right - left


def _load_existing_legacy_js_entries(path: Path) -> Dict[str, dict]:
    if not path.is_file():
        return {}
    raw = path.read_text(encoding="utf-8")
    idx = raw.find("window.CGDN1_OLED_FONTS = ")
    if idx < 0:
        return {}
    payload = raw[idx + len("window.CGDN1_OLED_FONTS = ") :].strip()
    if payload.endswith(";"):
        payload = payload[:-1]
    try:
        data = json.loads(payload)
    except Exception:
        return {}
    return {k: v for k, v in data.items() if k.startswith("legacy_")}


def render_custom_preview_png(rf: RasterFont, out_png: Path) -> None:
    """Render a 160x128 1-bpp OLED sample card using the exact rasterized glyphs."""
    img = Image.new("RGB", (160, 128), (10, 15, 13))
    px = img.load()
    fg = (237, 246, 240)
    gmap = {g.codepoint: g for g in rf.glyphs}

    def draw_str(text: str, x: int, y: int) -> None:
        cx = x
        for ch in text:
            g = gmap.get(ord(ch)) or gmap.get(ord("?"))
            if not g:
                cx += max(4, rf.size // 2)
                continue
            stride = (g.w + 7) // 8
            for r in range(g.h):
                for c in range(g.w):
                    if g.bitmap[r * stride + (c >> 3)] & (0x80 >> (c & 7)):
                        xx = cx + g.x_off + c
                        yy = y + g.y_off + r
                        if 2 <= xx < 158 and 2 <= yy < 126:
                            px[xx, yy] = fg
            cx += g.x_adv

    if rf.role.startswith("hero"):
        draw_str("23:59", 10, 16)
        draw_str("1488", 10, 66)
    else:
        draw_str(f"{rf.family[:18]}", 6, 12)
        draw_str("CO2 1488 ppm  25.8°C", 6, 36)
        draw_str("PM2.5 34 µg/m³  52%", 6, 60)
        draw_str("0123456789  OK  WARN", 6, 84)
        draw_str("Run purifier · 12:45", 6, 106)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png)


def build_builtin(
    mode: str = "4",
    cpp_out: Optional[Path] = None,
    js_out: Optional[Path] = None,
) -> int:
    fonts: List[RasterFont] = []
    js_fonts: List[RasterFont] = []
    report = []
    inter_fb = REPO_ROOT / "assets/fonts/inter/Inter-Variable.ttf"
    for spec in BUILTIN_SPECS:
        ttf = REPO_ROOT / spec["ttf"]
        use_fb = inter_fb if spec["family"] == "Atkinson Hyperlegible Next" else None
        fb_axes = [14, spec["axes"][0]] if (use_fb and spec["axes"]) else None
        is_hero = spec["role"].startswith("hero") or spec["role"].startswith("clock12")
        fw_bpp = 2 if (mode == "mixed" and is_hero) else (4 if mode == "mixed" else int(mode))
        rf = rasterize_font(
            font_id=spec["id"],
            family=spec["family"],
            role=spec["role"],
            ttf_path=ttf,
            size=spec["size"],
            chars=spec["chars"],
            axes=spec["axes"],
            tabular_digits=spec["tabular_digits"],
            threshold=spec["threshold"],
            bpp=fw_bpp,
            license_name=spec["license"],
            fallback_ttf=use_fb,
            fallback_axes=fb_axes,
        )
        fonts.append(rf)
        # Keep dashboard oled-fonts.js within the served-asset budget: firmware-only fonts
        # (e.g. native 12-hour clock sets) are omitted from the browser JS font pack.
        if not spec.get("firmware_only"):
            js_rf = rasterize_font(
                font_id=spec["id"],
                family=spec["family"],
                role=spec["role"],
                ttf_path=ttf,
                size=spec["size"],
                chars=spec["chars"],
                axes=spec["axes"],
                tabular_digits=spec["tabular_digits"],
                threshold=spec["threshold"],
                bpp=min(fw_bpp, 2),
                license_name=spec["license"],
                fallback_ttf=use_fb,
                fallback_axes=fb_axes,
            )
            js_fonts.append(js_rf)
        report.append(
            {
                "id": rf.id,
                "family": rf.family,
                "role": rf.role,
                "size": rf.size,
                "bpp": rf.bpp,
                "line_height": rf.line_height,
                "glyphs": len(rf.glyphs),
                "missing": rf.missing_chars,
                "flash_bytes": rf.flash_bytes,
                "sha256": rf.source_sha256,
                "license": rf.license,
            }
        )

    # Calibration gate: every native 12-hour clock font must fit 88:88 + 2 + 5 + max(AM, PM) <= 144 px (scale == 100%).
    by_id = {f.id: f for f in fonts}
    for fam_prefix in ("inter", "atkinson", "plex"):
        body_md = by_id[f"{fam_prefix}_body_md"]
        ampm_w = max(_raster_ink_width(body_md, "AM"), _raster_ink_width(body_md, "PM"))
        for weight_suffix in ("med", "bold"):
            c12 = by_id[f"{fam_prefix}_clock12_{weight_suffix}"]
            total = _raster_ink_width(c12, "88:88") + 2 + 5 + ampm_w
            if total > 144:
                raise ValueError(f"{c12.id} 12h calibration overflow: {total} px > 144 px")

    cpp_path = cpp_out or (REPO_ROOT / "components/cgdn1_display/ui_font_data.h")
    js_path = js_out or (REPO_ROOT / "integrations/dashboard/oled-fonts.js")
    emit_cpp_header(fonts, cpp_path, "Built-in V0.5.2 OLED typography (Inter, Atkinson Hyperlegible Next, IBM Plex Mono)")

    # Include Legacy (Roboto Condensed) 1-bpp bitmaps in browser JS pack if cached by ESPHome;
    # otherwise preserve existing legacy_* entries so oled-fonts.js stays unchanged.
    rc900 = REPO_ROOT / ".esphome/font/Roboto Condensed@900@False@v1.ttf"
    rc700 = REPO_ROOT / ".esphome/font/Roboto Condensed@700@False@v1.ttf"
    extra_legacy: Dict[str, dict] = {}
    if rc900.is_file() and rc700.is_file():
        legacy_specs = [
            ("legacy_hero_med", rc900, 42, HERO_CHARS, 115),
            ("legacy_hero_bold", rc900, 42, HERO_CHARS, 110),
            ("legacy_heading", rc900, 16, TEXT_CHARS, 118),
            ("legacy_body_lg", rc700, 15, TEXT_CHARS, 118),
            ("legacy_body_md", rc700, 13, TEXT_CHARS, 115),
            ("legacy_body_sm", rc700, 11, TEXT_CHARS, 112),
        ]
        for lid, lttf, lsz, lch, lth in legacy_specs:
            js_fonts.append(
                rasterize_font(
                    font_id=lid,
                    family="Legacy (Roboto Condensed)",
                    role=lid.replace("legacy_", ""),
                    ttf_path=lttf,
                    size=lsz,
                    chars=lch,
                    tabular_digits=False,
                    threshold=lth,
                    bpp=1,
                    license_name="Apache-2.0",
                )
            )
    else:
        extra_legacy = _load_existing_legacy_js_entries(REPO_ROOT / "integrations/dashboard/oled-fonts.js")
    emit_js_font_pack(js_fonts, js_path, extra_entries=extra_legacy)

    total_flash = sum(r["flash_bytes"] for r in report)
    js_size = js_path.stat().st_size
    print(f"Generated {cpp_path}: {len(fonts)} bitmap sets, {total_flash:,} B ({total_flash/1024:.1f} KiB) flash (mode={mode})")
    print(f"Generated {js_path}: {js_size:,} B ({js_size/1024:.1f} KiB)")
    for r in report:
        miss = f" MISSING={''.join(r['missing'])}" if r["missing"] else ""
        print(f"  {r['id']:20s} size={r['size']:2d} bpp={r['bpp']} lh={r['line_height']:2d} glyphs={r['glyphs']:3d} flash={r['flash_bytes']:6d} B{miss}")
    return 0


def build_custom(args: argparse.Namespace) -> int:
    ttf = Path(args.ttf).resolve()
    chars = HERO_CHARS if args.subset == "hero" else TEXT_CHARS
    safe_id = "".join(c if c.isalnum() or c == "_" else "_" for c in args.name.lower()).strip("_") or "custom_font"
    rf = rasterize_font(
        font_id=safe_id,
        family=args.name,
        role=args.role,
        ttf_path=ttf,
        size=args.size,
        chars=chars,
        tabular_digits=True,
        threshold=args.threshold,
        license_name=args.license,
    )
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    header_path = out_dir / f"{safe_id}.h"
    manifest_path = out_dir / f"{safe_id}_manifest.json"
    preview_path = out_dir / f"{safe_id}_preview_160x128.png"

    emit_cpp_header([rf], header_path, f"Custom build-time OLED font package ({rf.family})")
    render_custom_preview_png(rf, preview_path)

    manifest = {
        "schema": "cgdn1-custom-font-v1",
        "id": rf.id,
        "family": rf.family,
        "role": rf.role,
        "size": rf.size,
        "line_height": rf.line_height,
        "subset": args.subset,
        "glyph_count": len(rf.glyphs),
        "missing_chars": rf.missing_chars,
        "flash_bytes": rf.flash_bytes,
        "source_filename": ttf.name,
        "source_sha256": rf.source_sha256,
        "license": rf.license,
        "install_mode": "build-time-firmware-asset",
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="CGDN1 1-bpp OLED bitmap font generator")
    sub = parser.add_subparsers(dest="cmd")
    bp = sub.add_parser("builtin", help="Generate built-in Inter, Atkinson, and IBM Plex Mono assets")
    bp.add_argument("--bpp", default="4", choices=["1", "2", "4", "mixed"], help="Bit depth (default: 4)")
    cp = sub.add_parser("custom", help="Validate and generate a custom build-time font package")
    cp.add_argument("--ttf", required=True, help="Path to local TTF or OTF font file")
    cp.add_argument("--name", required=True, help="Font family display name")
    cp.add_argument("--role", default="body_normal", choices=["hero_medium", "hero_bold", "heading", "body_normal", "body_compact"])
    cp.add_argument("--size", type=int, default=12, help="Pixel size (8..64)")
    cp.add_argument("--subset", default="text", choices=["hero", "text"])
    cp.add_argument("--threshold", type=int, default=115, help="1-bpp alpha threshold (64..192)")
    cp.add_argument("--bpp", type=int, default=4, choices=[1, 2, 4], help="Bitmap bit depth (1, 2, or 4)")
    cp.add_argument("--license", default="User-supplied (verify redistribution rights)")
    cp.add_argument("--out", required=True, help="Output directory for generated header, manifest, and preview")

    args = parser.parse_args(argv)
    if args.cmd == "custom":
        if not (8 <= args.size <= 64):
            parser.error("--size must be between 8 and 64")
        if not (64 <= args.threshold <= 192):
            parser.error("--threshold must be between 64 and 192")
        return build_custom(args)
    return build_builtin(getattr(args, "bpp", "4"))


if __name__ == "__main__":
    sys.exit(main())
