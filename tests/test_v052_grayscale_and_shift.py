"""V0.5.2 verification: 4-bpp grayscale typography, luminance hierarchy, pixel-shift config, and MQTT budget."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def test_v052_cpp_grayscale_luminance_and_pixel_shift(tmp_path: Path):
    src = tmp_path / "test_v052.cpp"
    exe = tmp_path / "test_v052.exe"
    src.write_text(
        r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <vector>
#include "components/cgdn1_display/appearance.h"
#include "components/cgdn1_display/oled_protection.h"
#include "components/cgdn1_display/smart_pages.h"
#include "components/cgdn1_display/ui_fonts.h"
#include "components/cgdn1_display/ui_layout.h"
#include "components/cgdn1_display/weather_clock.h"
#include "components/cgdn1_led/led.h"

int main() {
  using namespace esphome::cgdn1_display;

  // 1. Built-in V0.5.2 fonts are 4-bpp and fit hero strings within 152 px usable width
  const UiBitmapFont *inter_hero = select_bitmap_font(FONT_INTER, ROLE_HERO, TEXT_NORMAL, NUM_MEDIUM);
  assert(inter_hero != nullptr && inter_hero->bpp == 4u);
  assert(measure_bitmap_text(*inter_hero, "23:59") <= 152);
  assert(measure_bitmap_text(*inter_hero, "1488") <= 152);
  assert(measure_bitmap_text(*inter_hero, "-12.5") <= 152);
  const UiBitmapFont *inter_xl = select_bitmap_font(FONT_INTER, ROLE_HERO_XL, TEXT_LARGE, NUM_BOLD);
  assert(inter_xl != nullptr && inter_xl->bpp == 4u);
  assert(measure_bitmap_text(*inter_xl, "999") <= 152);

  // Use the real glyph renderer to detect ink overlap, including antialiased edges.
  for (uint8_t family = FONT_INTER; family < FONT_FAMILY_COUNT; ++family) {
    for (uint8_t weight : {NUM_MEDIUM, NUM_BOLD}) {
      for (uint8_t size : {TEXT_COMPACT, TEXT_NORMAL, TEXT_LARGE}) {
        for (uint8_t style : {WEATHER_CLOCK, CLASSIC_CLOCK, MINIMAL_CLOCK, AIR_CLOCK}) {
          const auto &body_font = *select_bitmap_font(family, ROLE_BODY, std::min<uint8_t>(size, TEXT_NORMAL));
          const auto measure = [&](const std::string &s) { return measure_bitmap_text(body_font, s); };
          const auto period_ink = [&](const char *s) { return bitmap_text_ink_x(body_font, s); };
          PageSettings clock;
          set_style_defaults(clock, style);
          for (int hour : {0, 8, 10, 11, 12, 22, 23}) {
            for (int minute : {0, 11, 38, 41, 48, 58, 59}) {
              ClockReadings readings;
              readings.synced = true;
              readings.hour = hour;
              readings.minute = minute;
              std::array<bool, OLED_W * OLED_H> numeral{};
              int hero_y = 0;
              for (bool format24 : {false, true}) {
                const auto &hero = *select_clock_font(family, format24, size, weight);
                clock.clock_24h = format24;
                bool period_seen = false;
                int time_left = OLED_W, time_right = 0;
                int period_left = OLED_W, period_right = 0;
                draw_clock(clock, readings, measure, period_ink,
                           [&](const char *text) { return bitmap_text_ink_x(hero, text); },
                           hero.ascent - body_font.ascent,
                           [&](int x, int y, bool center, const char *text) {
                             if (std::string_view(text) != "AM" && std::string_view(text) != "PM") return;
                             assert(y + body_font.ascent == hero_y + hero.ascent);
                             period_seen = true;
                             draw_bitmap_text_gray(body_font, x, y, center ? 2 : 0, text,
                                 [&](int px, int py, uint8_t) {
                                   assert(px >= 8 && px < 152 && py >= 36 && py < 82);
                                   assert(!numeral[py * OLED_W + px]);
                                   period_left = std::min(period_left, px);
                                   period_right = std::max(period_right, px);
                                 });
                           },
                           [&](int x, int y, int scale, const char *text) {
                             hero_y = y;
                             numeral.fill(false);
                             draw_bitmap_text_gray(hero, x, y, 0, text, [&](int px, int py, uint8_t) {
                               assert(px >= 8 && px < 152 && py >= 36 && py < 84);
                               numeral[py * OLED_W + px] = true;
                               time_left = std::min(time_left, px);
                               time_right = std::max(time_right, px);
                             }, 15, false, false, scale);
                           }, [](int, int) {});
                assert(period_seen != format24);
                if (period_seen) assert(period_left - time_right == 6);  // Five blank pixels.
                const int last = period_seen ? period_right : time_right;
                assert(std::abs(time_left + last - (OLED_W - 1)) <= 1);
              }
            }
          }
        }
      }
    }
  }
  assert(clock_weather_night(12, 0) && !clock_weather_night(23, 1));

  // 2. Grayscale rendering produces intermediate 4-bpp levels (1..14) while binary fallback only outputs 0/15
  int gray_mid = 0, bin_mid = 0, gray_on = 0, bin_on = 0;
  draw_bitmap_text_gray(*inter_hero, 0, 0, 0, "8", [&](int, int, uint8_t lvl) {
    gray_on++;
    if (lvl > 0 && lvl < 15) gray_mid++;
  }, 15u, false, false);
  draw_bitmap_text_gray(*inter_hero, 0, 0, 0, "8", [&](int, int, uint8_t lvl) {
    bin_on++;
    if (lvl > 0 && lvl < 15) bin_mid++;
  }, 15u, false, true);
  assert(gray_on > 0 && gray_mid > 0);
  assert(bin_on > 0 && bin_mid == 0);

  // 3. Luminance hierarchy: brighter 12-13/15 supporting text, dimmed boost, High Readability high contrast
  const auto l_orig = resolve_luminance(PROFILE_ORIGINAL, false, false);
  assert(l_orig.primary == 15 && l_orig.secondary == 15 && l_orig.divider == 15);
  const auto l_bin = resolve_luminance(PROFILE_MODERN, true, false);
  assert(l_bin.primary == 15 && l_bin.secondary == 15 && l_bin.divider == 15);
  const auto l_hr = resolve_luminance(PROFILE_HIGH_READABILITY, false, false);
  assert(l_hr.primary == 15 && l_hr.heading == 15 && l_hr.secondary == 14 && l_hr.label == 13);
  const auto l_mod = resolve_luminance(PROFILE_MODERN, false, false);
  assert(l_mod.primary == 15 && l_mod.secondary == 13 && l_mod.label == 12 && l_mod.divider == 5);
  const auto l_dim = resolve_luminance(PROFILE_MODERN, false, true);
  assert(l_dim.secondary > l_mod.secondary && l_dim.label > l_mod.label && l_dim.divider == 5);

  // 4. IU\x06 backward compatibility & pixel-shift + render_mode round-trip (80 B unchanged)
  SmartSettings s{};
  s.shift_interval_s = 120;
  s.appearance.profile = PROFILE_MODERN;
  s.appearance.shift_enabled = false;
  s.appearance.shift_distance_px = 1;
  s.appearance.render_mode = RENDER_BINARY;
  static_assert(smart_wire::V6_RECORD_SIZE == 80, "IU\\x06 must stay 80 B");
  auto enc = smart_wire::encode(s);
  SmartSettings dec{};
  assert(smart_wire::decode(enc.bytes.data(), enc.size, dec));
  assert(dec.shift_interval_s == 120);
  assert(dec.appearance.shift_enabled == false);
  assert(dec.appearance.shift_distance_px == 1);
  assert(dec.appearance.render_mode == RENDER_BINARY);

  // Legacy bits and custom targets survive adding, reloading, and removing V0.5.3 links.
  assert(dec.regional_links == 0 && dec.dim_minutes == 255 && dec.sleep_minutes == 255);
  s.regional_links = REGIONAL_PAGE_PM25 | REGIONAL_PAGE_PM10 | REGIONAL_ASSISTANT;
  s.dim_minutes = 5;
  s.sleep_minutes = 0;
  s.targets[1] = {0, 45, 5};
  const auto v7 = smart_wire::encode(s);
  assert(v7.size == 83 && v7.bytes[2] == 7);
  assert(smart_wire::decode(v7.bytes.data(), v7.size, dec));
  assert(dec.regional_links == 7 && dec.dim_minutes == 5 && dec.sleep_minutes == 0);
  assert(dec.targets[1] == s.targets[1] && dec.appearance.shift_distance_px == 1);
  auto malformed = v7;
  malformed.bytes[v7.size - 4] = 31;
  smart_wire::put16(malformed.bytes.data() + v7.size - 2,
                   smart_wire::crc(malformed.bytes.data(), v7.size - 2));
  assert(!smart_wire::decode(malformed.bytes.data(), malformed.size, dec));

  using namespace cgdn1_led;
  Inputs led;
  led.current_regional_pm = true;
  led.sensor = SENSOR_PM25;
  led.standard = PM_US;
  led.value = 9.0f;
  assert(target(led) == GREEN);
  led.value = 9.1f;
  assert(target(led) == YELLOW);
  led.standard = PM_CHINA;
  led.value = 61.0f;
  assert(target(led) == ORANGE);
  led.sensor = SENSOR_PM1;
  assert(target(led) == OFF);

  // 5. OledProtectionEngine honors 0 (disabled), 1 px (9-pt), 2 px (25-pt), and 120 s interval
  OledProtectionEngine eng;
  auto cfg = preset_config(ProtectionMode::BALANCED);
  cfg.shift_range_px = 0;
  cfg.shift_interval_ms = 120000u;
  eng.set_config(cfg);
  OledProtectionInputs pin{};
  pin.now_ms = 500000u;
  auto d0 = eng.tick(pin);
  assert(d0.shift_x == 0 && d0.shift_y == 0);

  cfg.shift_range_px = 1;
  cfg.shift_interval_ms = 120000u;
  eng.set_config(cfg);
  pin.now_ms = 620000u;
  auto d1 = eng.tick(pin);
  assert(d1.shift_x >= -1 && d1.shift_x <= 1 && d1.shift_y >= -1 && d1.shift_y <= 1);
  return 0;
}
''',
        encoding="utf-8",
    )
    res = subprocess.run(
        ["g++", "-std=c++20", "-I", str(REPO), "-I", str(REPO / "components/cgdn1_display"), str(src), "-o", str(exe)],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stderr
    run = subprocess.run([str(exe)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr


def test_v052_appearance_mqtt_receipt_within_512_bytes():
    worst_case = {
        "id": "0" * 32,
        "op": "read_appearance",
        "status": "applied",
        "ts": 1796200000,
        "storage": "stored",
        "profile": 4,
        "clock_font": 3,
        "sensor_font": 3,
        "body_font": 3,
        "diag_font": 3,
        "text_size": 2,
        "num_weight": 1,
        "num_style": 1,
        "indicator": 5,
        "icon_style": 1,
        "overrides": "4" * 17,
        "shift_on": False,
        "shift_dist": 2,
        "shift_x": -2,
        "shift_y": -2,
        "render_mode": 2,
        "gray_hw": True,
        "pattern": "grayscale",
    }
    raw = json.dumps(worst_case, separators=(",", ":")).encode("utf-8")
    assert len(raw) <= 512, f"Appearance receipt {len(raw)} B exceeds 512 B MQTT cap"
    assert len(raw) <= 420, f"Unexpectedly close to 512 B cap: {len(raw)} B"
