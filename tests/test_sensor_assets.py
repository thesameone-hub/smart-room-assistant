"""Check deterministic generation, monochrome packing, and bundled font bytes."""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DISPLAY = ROOT / "components/cgdn1_display"
sys.path.insert(0, str(ROOT / "tools"))
from gen_sensor_assets import HEADER, RECIPE, generate, pack


def test_regeneration_is_repeatable_and_in_sync():
    recipe = json.loads(RECIPE.read_text(encoding="utf-8"))
    assert generate(recipe) == generate(json.loads(json.dumps(recipe)))
    subprocess.run([sys.executable, ROOT / "tools/gen_sensor_assets.py", "--check"], check=True)
    assert HEADER.read_text(encoding="ascii").encode("ascii") == generate(recipe)


def test_monochrome_rows_are_msb_first_with_zero_padding():
    assert pack(("#......#.", "........#")) == bytes([0x81, 0, 0, 0x80])


def test_distinct_filled_digital_glyphs():
    digits = json.loads(RECIPE.read_text(encoding="utf-8"))["digits"]
    assert len({tuple(rows) for rows in digits}) == 10
    assert all(24 <= sum(row.count("#") for row in rows) <= 54 for rows in digits)


def test_font_bytes_and_license_are_pinned():
    fonts = ROOT / "assets/fonts"
    hashes = {
        "RobotoCondensed-700.ttf": "35140bfdde80295fbcd04dad086f51688abca96cb8c87529daf781c4462b6e33",
        "RobotoCondensed-900.ttf": "95729fc1ce53fbd5ea47811c9df92c176762868c09a0f3366c76028ce2a06895",
    }
    for filename, pin in hashes.items():
        assert hashlib.sha256((fonts / filename).read_bytes()).hexdigest() == pin
    assert "Version 2.0, January 2004" in (fonts / "Apache-2.0.txt").read_text(encoding="utf-8")



def test_panel_formats_from_driver(tmp_path):
    from shutil import which

    compiler = which("g++") or which("clang++")
    assert compiler, "the panel format test requires a host C++ compiler"
    driver = (ROOT / "components/cgdn1_display/cgdn1_display.cpp").read_text(encoding="utf-8")
    serializers = driver[driver.index("void Cgdn1Display::write_frame_a_()"):
                         driver.index("void Cgdn1Display::fill(")]
    plot = driver[driver.index("void HOT Cgdn1Display::draw_absolute_pixel_internal("):
                  driver.index("\n}  // namespace", driver.index("void HOT Cgdn1Display::draw_absolute_pixel_internal("))]
    harness = r"""
#include <cassert>
#include <cstdint>
#include <cstddef>
#include <vector>
#define HOT

constexpr int PANEL_W = 128, PANEL_H = 160, B_LINES = 127, B_LINE_BYTES = 80;
uint8_t cgdn1_display_stream[B_LINES * B_LINE_BYTES];
struct Color {
  uint8_t r, g, b, w;
  Color() : r(0), g(0), b(0), w(0) {}
  Color(bool on) : r(on ? 255 : 0), g(on ? 255 : 0), b(on ? 255 : 0), w(0) {}
  Color(uint8_t r, uint8_t g, uint8_t b, uint8_t w = 0) : r(r), g(g), b(b), w(w) {}
  bool is_on() const { return r || g || b || w; }
};
inline uint8_t color_to_gray4(Color color) {
  uint8_t mx = color.r;
  if (color.g > mx) mx = color.g;
  if (color.b > mx) mx = color.b;
  if (color.w > mx) mx = color.w;
  return static_cast<uint8_t>(mx >> 4);
}
struct Output {
  void digital_write(bool) {}
};
struct Cgdn1Display {
  uint8_t frame[PANEL_W * PANEL_H / 8]{};
  uint8_t *buffer_ = frame;
  Output dc;
  Output *dc_pin_ = &dc;
  bool flip_x_ = false, flip_y_ = false;
  std::vector<std::vector<uint8_t>> data, commands;
  void data_(const uint8_t *bytes, size_t size) { data.emplace_back(bytes, bytes + size); }
  void write_array(const uint8_t *bytes, size_t size) { commands.emplace_back(bytes, bytes + size); }
  void command_(uint8_t command) { commands.push_back({command}); }
  void write_frame_a_();
  void write_frame_b_();
  void draw_absolute_pixel_internal(int x, int y, Color color);
};

TRANSFORMS

int main() {
  Cgdn1Display panel;
  panel.draw_absolute_pixel_internal(127, 0, {true});
  panel.draw_absolute_pixel_internal(127, 9, {true});
  panel.draw_absolute_pixel_internal(1, 159, {true});
  panel.draw_absolute_pixel_internal(1, 158, {true});
  panel.draw_absolute_pixel_internal(1, 158, {false});
  panel.draw_absolute_pixel_internal(0, 0, {true});
  panel.draw_absolute_pixel_internal(128, 159, {true});
  panel.write_frame_a_();
  assert(panel.data.size() == 20 && panel.commands.size() == 20);
  assert(panel.data[0].size() == 128 && panel.data[0][127] == 1 && panel.data[0][0] == 1);
  assert(panel.data[1][127] == 2 && panel.data[19][1] == 128);
  assert((panel.commands[19] == std::vector<uint8_t>{0xb0, 19, 0x00, 0x11}));

  panel.data.clear();
  panel.commands.clear();
  panel.write_frame_b_();
  assert(panel.data.size() == 127 && panel.commands.size() == 2);
  assert(panel.commands[0][0] == 0 && panel.commands[1][0] == 0x10);
  assert(panel.data[0].size() == 80 && panel.data[0][0] == 0x0f && panel.data[0][4] == 0xf0);
  assert(panel.data[126][79] == 0xf0 && panel.data[126][0] == 0);

  panel.flip_x_ = panel.flip_y_ = true;
  panel.draw_absolute_pixel_internal(0, 0, {true});
  assert(panel.frame[19 * 128 + 127] == 128);
}
"""
    source = tmp_path / "panel.cpp"
    source.write_text(harness.replace("TRANSFORMS", serializers + plot), encoding="utf-8")
    executable = tmp_path / ("panel.exe" if sys.platform == "win32" else "panel")
    subprocess.run([compiler, "-std=c++17", "-Wall", "-Werror", source, "-o", executable], check=True)
    subprocess.run([executable], check=True)


def test_renderer_asset_ids_exist_in_generated_headers():
    """Every OLED bitmap/icon identifier used by firmware renderers must exist in sensor_assets.h or ui_icons.h."""
    defined = set(re.findall(
        r"\b(?:ICON_[A-Z0-9_]+|UI_ICON_[A-Z0-9_]+|HUGE_DIGITS|LOADER_FRAMES)\b",
        (DISPLAY / "sensor_assets.h").read_text(encoding="utf-8")
        + "\n"
        + (DISPLAY / "ui_icons.h").read_text(encoding="utf-8"),
    ))
    sources = [p for p in DISPLAY.iterdir() if p.suffix in (".h", ".cpp") and p.name != "sensor_assets.h"]
    sources.extend(ROOT.glob("cgdn1*.yaml"))
    enum_ids = {"ICON_STANDARD", "ICON_BOLD"}
    referenced = set()
    for src in sources:
        referenced.update(re.findall(
            r"\b(?:ICON_[A-Z0-9_]+|UI_ICON_[A-Z0-9_]+|HUGE_DIGITS|LOADER_FRAMES)\b",
            src.read_text(encoding="utf-8"),
        ))
    missing = sorted((referenced - enum_ids) - defined)
    assert not missing, f"missing OLED asset definitions: {missing}"
