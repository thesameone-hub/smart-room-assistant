"""Generate the firmware's original monochrome sensor artwork from editable pixel grids."""

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / "assets" / "oled" / "sensor-assets.json"
HEADER = ROOT / "components" / "cgdn1_display" / "sensor_assets.h"


def scale(rows, factor):
    if not rows or not rows[0] or any(len(row) != len(rows[0]) or set(row) - {".", "#"} for row in rows):
        raise ValueError("bitmap rows must be rectangular and use '.' and '#'")
    return tuple("".join(pixel * factor for pixel in row) for row in rows for _ in range(factor))


def join(bitmaps, gap):
    height = max(map(len, bitmaps))
    return tuple(
        ("." * gap).join(
            bitmap[y - (height - len(bitmap)) // 2]
            if 0 <= y - (height - len(bitmap)) // 2 < len(bitmap)
            else "." * len(bitmap[0])
            for bitmap in bitmaps
        )
        for y in range(height)
    )


def text(letters, value, factor):
    return join([scale(letters[character], factor) for character in value], factor)


def pack(rows):
    width = len(rows[0])
    padded = (width + 7) // 8 * 8
    return bytes(
        int(row[offset:offset + 8].replace("#", "1").replace(".", "0"), 2)
        for raw in rows
        for row in [raw.ljust(padded, ".")]
        for offset in range(0, padded, 8)
    )


def generate(recipe):
    if set(recipe) != {"letters", "symbols", "digits", "digit_scale", "labels"} or type(recipe["digit_scale"]) is not int or not 1 <= recipe["digit_scale"] <= 5:
        raise ValueError("invalid asset recipe format")
    letters = recipe["letters"]
    symbols = recipe["symbols"]
    digits = recipe["digits"]
    if len(digits) != 10 or len({(len(glyph), len(glyph[0])) for glyph in digits}) != 1:
        raise ValueError("the ten large digits must have the same dimensions")
    artwork = {f"HUGE_{i}": scale(rows, recipe["digit_scale"]) for i, rows in enumerate(digits)}
    artwork["HUGE_DOT"] = ("#####",) * 5
    artwork["PERCENT"] = text(letters, "%", 2)
    artwork["E2"] = text(letters, "NO READING", 2)
    for name, (symbol, metric, unit) in recipe["labels"].items():
        artwork[name] = join([scale(symbols[symbol], 2), text(letters, metric, 2), text(letters, unit, 1)], 6)
    for frame in range(3):
        artwork[f"LOADER_{frame}"] = join(
            [scale(symbols["loader_on" if frame == position else "loader_off"], 2) for position in range(3)], 6
        )

    lines = [
        "#pragma once",
        "// Generated from assets/oled/sensor-assets.json by tools/gen_sensor_assets.py.",
        "// SPDX-License-Identifier: MIT",
        "#include <cstdint>",
        "",
        "namespace esphome::cgdn1_display {",
        "",
        "struct SensorAsset {",
        "  uint8_t width;",
        "  uint8_t height;",
        "  const uint8_t *data;",
        "  uint8_t advance, x0, y0, x1, y1;",
        "};",
        "using StockIcon = SensorAsset;",
        "",
    ]
    if len(artwork) != 22 or sum(len(pack(bitmap)) for bitmap in artwork.values()) > 4096:
        raise ValueError("unexpected asset count or raster budget exceeded")
    for name, bitmap in artwork.items():
        width, height = len(bitmap[0]), len(bitmap)
        if width > 152 or height > 120:
            raise ValueError(f"{name} exceeds the safe canvas")
        pixels = [(x, y) for y, row in enumerate(bitmap) for x, pixel in enumerate(row) if pixel == "#"]
        xs, ys = zip(*pixels)
        metrics = f"{width + 4}, {min(xs)}, {min(ys)}, {max(xs) + 1}, {max(ys) + 1}"
        data = pack(bitmap)
        lines.append(f"inline constexpr uint8_t ICON_{name}_DATA[] = {{")
        for offset in range(0, len(data), 16):
            lines.append("    " + ", ".join(f"0x{byte:02x}" for byte in data[offset:offset + 16]) + ",")
        lines.extend(("};", f"inline constexpr SensorAsset ICON_{name}{{{width}, {height}, ICON_{name}_DATA, {metrics}}};", ""))
    for name, prefix, count in (("HUGE_DIGITS", "HUGE", 10), ("LOADER_FRAMES", "LOADER", 3)):
        refs = ", ".join(f"&ICON_{prefix}_{i}" for i in range(count))
        lines.append(f"inline constexpr const SensorAsset *{name}[{count}] = {{{refs}}};")
    lines.extend(("", "}  // namespace esphome::cgdn1_display", ""))
    return "\n".join(lines).encode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if the generated header differs")
    args = parser.parse_args()
    expected = generate(json.loads(RECIPE.read_text(encoding="utf-8")))
    if args.check:
        # Git on Windows may check tracked text out using CRLF.
        if HEADER.read_text(encoding="ascii").encode("ascii") != expected:
            parser.exit(1, "sensor_assets.h is out of date; run tools/gen_sensor_assets.py\n")
    else:
        HEADER.write_bytes(expected)


if __name__ == "__main__":
    main()