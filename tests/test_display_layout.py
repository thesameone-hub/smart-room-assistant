"""Targeted OLED Info page layout & anti-overlap tests (Task 3.1)."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DISPLAY_DIR = ROOT / "components" / "cgdn1_display"
PROD_YAML = ROOT / "cgdn1_prod.yaml"


def test_info_page_layout_and_worst_case_widths_cpp(tmp_path):
    cxx = shutil.which("g++") or shutil.which("clang++") or shutil.which("c++")
    if not cxx:
        pytest.skip("no host C++ compiler on PATH")

    harness = tmp_path / "test_text_layout.cpp"
    harness.write_text(
        r"""
#include <cassert>
#include <cmath>
#include <cstring>
#include <string>
#include "text_layout.h"

using namespace esphome::cgdn1_display;

// Conservative Roboto Condensed Bold 14px glyph width model (upper bound per character).
static int measure_rc14(const std::string &s) {
  int w = 0;
  for (unsigned char c : s) {
    if (c == ' ' || c == '.' || c == ':' || c == 'i' || c == 'l' || c == 'I' || c == '1') {
      w += 4;
    } else if (c == 'm' || c == 'M' || c == 'W' || c == '%') {
      w += 10;
    } else if (c >= 'A' && c <= 'Z') {
      w += 8;
    } else {
      w += 7;
    }
  }
  return w;
}

static void assert_no_overlap(const TwoColLayout &lay, int canvas_w, int margin, int min_gap) {
  assert(lay.left_x == margin);
  assert(lay.right_x == canvas_w - margin);
  const int left_end = lay.left_x + lay.left_w;
  const int right_start = lay.right_x - lay.right_w;
  if (!lay.left.empty() && !lay.right.empty()) {
    assert(left_end + min_gap <= right_start);
  } else if (!lay.left.empty()) {
    assert(left_end <= canvas_w - margin);
  } else if (!lay.right.empty()) {
    assert(right_start >= margin);
  }
}

int main() {
  static constexpr int W = 160, MARGIN = 2, GAP = 6;

  // 1. All 7 Info page rows at worst-case maximum field lengths must fit WITHOUT truncation or overlap.
  char up_buf[24], bat_buf[32];
  format_uptime_compact(999u * 1440u + 23u * 60u + 59u, up_buf, sizeof(up_buf));
  assert(std::strcmp(up_buf, "999d 23h") == 0);

  format_battery_compact(4.23f, 100.0f, bat_buf, sizeof(bat_buf));
  assert(std::strcmp(bat_buf, "Bat 4.23V 100%") == 0);

  const struct { const char *l; const char *r; } rows[7] = {
      {"CGDN1 v0.1.1", "IDF 5.5"},
      {"ESPHome 2026.10.2", ""},
      {"255.255.255.255", "-100 dBm"},
      {bat_buf, "USB"},
      {"NVS avail 504", "E:99 W:99"},
      {"BLE off", "Safe: RTC"},
      {"Uptime", up_buf},
  };

  for (int i = 0; i < 7; ++i) {
    const auto lay = layout_two_col(rows[i].l, rows[i].r, W, MARGIN, GAP, measure_rc14);
    assert_no_overlap(lay, W, MARGIN, GAP);
    assert(!lay.truncated);
    // Vertical bounds: 7 rows starting at y=18, pitch=15, font height=14 -> bottom=122 <= 128
    const int y_top = 18 + 15 * i;
    assert(y_top >= 17);          // clear of page dots at y=12
    assert(y_top + 14 <= 128);    // clear of canvas bottom
  }

  // 2. Regression check: the old colliding row MUST truncate safely instead of overlapping.
  const auto old_row = layout_two_col("BLE off / SafeMode RTC", "up 999h59m", W, MARGIN, GAP, measure_rc14);
  assert_no_overlap(old_row, W, MARGIN, GAP);
  assert(old_row.truncated);
  assert(old_row.left.size() >= 2 && old_row.left.substr(old_row.left.size() - 2) == "..");

  // 3. Compact uptime formatting across minutes, hours, and days.
  format_uptime_compact(0, up_buf, sizeof(up_buf));
  assert(std::strcmp(up_buf, "0m") == 0);
  format_uptime_compact(59, up_buf, sizeof(up_buf));
  assert(std::strcmp(up_buf, "59m") == 0);
  format_uptime_compact(60, up_buf, sizeof(up_buf));
  assert(std::strcmp(up_buf, "1h 00m") == 0);
  format_uptime_compact(24 * 60, up_buf, sizeof(up_buf));
  assert(std::strcmp(up_buf, "1d 00h") == 0);

  // 4. Battery formatting handles NaN cleanly.
  format_battery_compact(NAN, NAN, bat_buf, sizeof(bat_buf));
  assert(std::strcmp(bat_buf, "Bat --") == 0);
  format_battery_compact(3.95f, NAN, bat_buf, sizeof(bat_buf));
  assert(std::strcmp(bat_buf, "Bat 3.95V") == 0);

  return 0;
}
""",
        encoding="utf-8",
    )
    exe = tmp_path / "test_text_layout.exe"
    subprocess.run(
        [
            cxx,
            "-std=c++17",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{DISPLAY_DIR}",
            str(harness),
            "-o",
            str(exe),
        ],
        check=True,
    )
    subprocess.run([str(exe)], check=True)


def test_prod_yaml_uses_measured_info_layout():
    text = PROD_YAML.read_text(encoding="utf-8")
    assert "layout_two_col(" in text
    assert "get_text_bounds(" in text
    assert "BLE off / SafeMode RTC" not in text
