"""Check the Home/Clock layout and render it with the firmware bitmap fonts."""

import os
from pathlib import Path

from test_v030 import ROOT, compile_cpp


def test_weather_clock_rows(tmp_path):
    compile_cpp(tmp_path, r'''
#include <cassert>
#include <string>
#include <vector>
#include "components/cgdn1_display/weather_clock.h"

using namespace esphome::cgdn1_display;

int main() {
  ClockReadings summary;
  esphome::cgdn1_productivity::Engine productivity;
  char buffer[48]{};
  auto footer = [&](int field) {
    return std::string(clock_summary_footer(field, summary, buffer, NAN, 21.0f, "WAIT", productivity, 1000));
  };
  assert(footer(1) == "PM1.0 unavailable" && footer(3) == "PM10 21 ug/m3");
  assert(footer(4) == "Air: WAIT" && footer(5) == "Battery power");
  assert(footer(6) == "No cached reminder" && footer(7) == "No active session" && footer(8).empty());
  productivity.timers[0].state = esphome::cgdn1_productivity::State::Paused;
  productivity.timers[0].total = 45000;
  assert(footer(7) == "Timer Paused 45 s");
  const ClockDate date{"Wed, 30 Nov", "30 Nov", "30/11"};
  std::vector<std::string> labels;
  int date_x = 0, icon_pixels = 0;
  bool centered = false;
  const auto measure = [](const std::string &text) { return static_cast<int>(text.size()) * 6; };
  const auto print = [&](int x, int, bool center, const char *text) {
    if (labels.empty()) {
      date_x = x;
      centered = center;
    }
    labels.emplace_back(text);
  };
  const auto render = [&](int width, float outdoor, int wmo, bool temperature = true, bool icon = true) {
    labels.clear();
    icon_pixels = 0;
    draw_clock_weather(date, outdoor, wmo, false, width, 8, measure, print,
                       [&](int, int) { ++icon_pixels; }, temperature, icon);
  };
  render(160, 24, 0);
  assert(labels.front() == "Wed, 30 Nov" && date_x == 8 && !centered && icon_pixels > 0);
  render(130, -40, 0);
  assert(labels.front() == "30 Nov" && icon_pixels > 0);
  render(122, -40, 0);
  assert(labels.front() == "30/11" && icon_pixels > 0);
  render(118, -40, 0);
  assert(labels.size() == 1 && labels.front().find("Out") == 0);
  render(160, NAN, 0);
  assert(labels.size() == 1 && labels.front() == "Wed, 30 Nov" && centered && !icon_pixels);
  render(160, 24, -1);
  assert(labels.size() == 2 && !icon_pixels);
  render(160, 24, 0, false, true);
  assert(labels.size() == 1 && icon_pixels > 0);
  render(160, 24, 0, true, false);
  assert(labels.size() == 2 && !icon_pixels);
}
''', ROOT)


CASES = (
    ("modern-weather-12h", "Modern / Weather / 12 h", "Everyday readings, USB"),
    ("modern-weather-24h-battery", "Modern / Weather / 24 h", "Everyday readings, 74% battery"),
    ("readability-weather-extremes", "High Readability / Weather / 12 h", "Extreme values, 100% battery"),
    ("modern-classic-missing", "Modern / Classic / 12 h", "Humidity only, 12% battery"),
    ("readability-air-24h", "High Readability / Air / 24 h", "Modeled outdoor US AQI"),
    ("modern-minimal-12h", "Modern / Minimal / 12 h", "Centered clock, USB"),
    ("readability-minimal-24h", "High Readability / Minimal / 24 h", "Centered clock, USB"),
    ("modern-weather-missing", "Modern / Weather / 12 h", "Weather and indoor PM unavailable"),
    ("summary-reminder", "Modern / Summary", "Long reminder footer, time hidden"),
)


def clock_frames(tmp_path):
    """Render the nine Home/Clock styles with the firmware renderer; one 160x128 hex-gray frame per line."""
    output = compile_cpp(tmp_path, r'''
#include <array>
#include <cassert>
#include <iostream>
#include <string>
#include <vector>
#include "components/cgdn1_display/ui_fonts.h"
#include "components/cgdn1_display/ui_layout.h"
#include "components/cgdn1_display/weather_clock.h"

using namespace esphome::cgdn1_display;

int main() {
  const uint8_t styles[] = {WEATHER_CLOCK, WEATHER_CLOCK, WEATHER_CLOCK, CLASSIC_CLOCK,
                            AIR_CLOCK, MINIMAL_CLOCK, MINIMAL_CLOCK, WEATHER_CLOCK, WEATHER_CLOCK};
  for (int i = 0; i < 9; ++i) {
    PageSettings prefs;
    set_style_defaults(prefs, styles[i]);
    prefs.clock_24h = i == 1 || i == 4 || i == 6;
    AppearanceSettings appearance;
    apply_profile_preset(appearance, i == 2 || i == 4 || i == 6 ? PROFILE_HIGH_READABILITY : PROFILE_MODERN);
    appearance.render_mode = RENDER_GRAYSCALE;
    const auto eff = resolve_page_appearance(appearance, 0);
    const auto lum = resolve_luminance(eff.profile, false, false);
    const auto &body = *select_bitmap_font(eff.body_font, ROLE_BODY, std::min<uint8_t>(eff.text_size, TEXT_NORMAL));
    const auto &hero = *select_clock_font(eff.clock_font, prefs.clock_24h != 0, eff.text_size, eff.num_weight);
    assert(hero.bpp == 4 && body.bpp == 4);
    ClockReadings r;
    r.date = {"Wed, 30 Nov", "30 Nov", "30/11"};
    r.synced = true;
    r.hour = i == 0 ? 9 : i == 2 ? 23 : 19;
    r.minute = i == 2 ? 59 : 41;
    r.usb = i != 1 && i != 2 && i != 3;
    prefs.battery_icon = i == 3 ? BATTERY_HIDDEN : BATTERY_AUTO;
    r.battery = i == 2 ? 100 : i == 3 ? 12 : 74;
    r.wmo = 2;
    r.ambient_severity = i == 2 ? 4 : 1;
    r.outdoor = i == 2 ? -40 : 28;
    r.temperature = i == 2 ? -39.9f : 25.8f;
    r.humidity = i == 2 ? 100 : 54;
    r.indoor_pm = i == 2 ? 1000 : 18;
    r.outdoor_pm = i == 2 ? 1000 : 32;
    r.co2 = i == 2 ? 40000 : 842;
    r.aqi = 112;
    if (i == 3) r.temperature = r.co2 = NAN;
    if (i == 7) r.outdoor = r.humidity = r.indoor_pm = NAN;
    if (i == 8) {
      r.show_time = false;
      r.summary_footer = "Reminder with a long label that must fit the measured width";
    }
    std::array<uint8_t, OLED_W * OLED_H> pixels{};
    std::array<int, OLED_W * OLED_H> owners{};
    std::vector<std::string> text;
    int operation = 1;
    const auto plot = [&](int x, int y, uint8_t level) {
      // Prove bounds at every supported x/y pixel shift, including every corner.
      assert(x >= 4 && x < OLED_W - 4 && y >= 4 && y < OLED_H - 4);
      const size_t index = y * OLED_W + x;
      assert(!owners[index] || owners[index] == operation);
      owners[index] = operation;
      pixels[index] = std::max(pixels[index], level);
    };
    draw_clock(prefs, r,
        [&](const std::string &str) { return measure_bitmap_text(body, str); },
        [&](const char *str) { return bitmap_text_ink_x(body, str); },
        [&](const char *str) { return bitmap_text_ink_x(hero, str); },
        hero.ascent - body.ascent,
        [&](int x, int y, bool center, const char *str) {
          ++operation;
          text.emplace_back(str);
          draw_bitmap_text_gray(body, x, y, center ? 2 : 0, str, plot, lum.secondary);
          ++operation;
        },
        [&](int x, int y, int scale, const char *str) {
          ++operation;
          text.emplace_back(str);
          draw_bitmap_text_gray(hero, x, y, 0, str, plot, lum.primary, false, false, scale);
          ++operation;
        },
        [&](int x, int y) { plot(x, y, lum.secondary); });
    const auto contains = [&](const char *str) {
      return std::find(text.begin(), text.end(), str) != text.end();
    };
    assert(contains("AM") == (i == 0));
    assert(contains("PM") == (i != 0 && !prefs.clock_24h && r.show_time));
    if (i == 8) assert(text.back().find("Reminder") == 0 && text.back().substr(text.back().size()-2) == "..");
    assert(contains("74%") == (i == 1));
    if (i == 0 || i == 1) assert(contains("Wed, 30 Nov"));
    if (i == 2) assert(contains("30 Nov") && !contains("Wed, 30 Nov"));
    assert(contains("Out model") == (i < 3));
    assert(contains("US AQI model 112") == (i == 4));
    if (i == 3) assert(contains("54%") && contains("12%") && !contains("CO2 842 ppm") && !contains("--°"));
    if (i == 7) assert(contains("PM2.5 model 32") && !contains("Out 28°") && !contains("--%"));
    if (i == 5 || i == 6) assert(text.size() == (prefs.clock_24h ? 1u : 2u));
    std::array<bool, 16> levels{};
    for (const auto pixel : pixels) {
      levels[pixel] = true;
      std::cout << "0123456789abcdef"[pixel];
    }
    assert(std::count(levels.begin(), levels.end(), true) > 4);
    std::cout << std::endl;
    if (i == 0 || i == 4 || i == 7) {
      // MQTT-sourced outdoor PM2.5 / AQI names the model (CAMS) in the existing label.
      auto cr = r;
      cr.air_mqtt = true;
      std::vector<std::string> ctext;
      draw_clock(prefs, cr,
          [&](const std::string &str) { return measure_bitmap_text(body, str); },
          [&](const char *str) { return bitmap_text_ink_x(body, str); },
          [&](const char *str) { return bitmap_text_ink_x(hero, str); },
          hero.ascent - body.ascent,
          [&](int, int, bool, const char *str) { ctext.emplace_back(str); },
          [&](int, int, int, const char *str) { ctext.emplace_back(str); },
          [&](int, int) {});
      const char *want = i == 0 ? "Out CAMS" : i == 4 ? "US AQI CAMS 112" : "PM2.5 CAMS 32";
      assert(std::find(ctext.begin(), ctext.end(), want) != ctext.end());
    }
    if (i == 0) {
      // Sparse NO_ROW clock shows Open-Meteo only for MQTT weather, never HA globals.
      for (int mqtt = 0; mqtt < 2; ++mqtt) {
        auto mp = prefs;
        mp.bottom_row = NO_ROW;
        auto mr = r;
        mr.summary_footer = nullptr;
        mr.weather_mqtt = (mqtt == 1);
        std::vector<std::string> mtext;
        draw_clock(mp, mr,
            [&](const std::string &str) { return measure_bitmap_text(body, str); },
            [&](const char *str) { return bitmap_text_ink_x(body, str); },
            [&](const char *str) { return bitmap_text_ink_x(hero, str); },
            hero.ascent - body.ascent,
            [&](int x, int y, bool center, const char *str) {
              mtext.emplace_back(str);
              draw_bitmap_text_gray(body, x, y, center ? 2 : 0, str, [&](int px, int py, uint8_t) {
                assert(px >= 4 && px < OLED_W - 4 && py >= 4 && py < OLED_H - 4 && py < 121);
              }, lum.secondary);
            },
            [&](int x, int y, int scale, const char *str) {
              draw_bitmap_text_gray(hero, x, y, 0, str, [&](int px, int py, uint8_t) {
                assert(px >= 4 && px < OLED_W - 4 && py >= 4 && py < OLED_H - 4);
              }, lum.primary, false, false, scale);
            },
            [&](int x, int y) { assert(x >= 4 && x < OLED_W - 4 && y >= 4 && y < OLED_H - 4); });
        const bool has_credit = std::find(mtext.begin(), mtext.end(), "Open-Meteo") != mtext.end();
        assert(has_credit == (mqtt == 1));
      }
    }
  }
}
''', ROOT)
    return output.splitlines()


def test_full_clock_styles(tmp_path):
    frames = clock_frames(tmp_path)
    assert len(frames) == len(CASES)
    assert all(len(frame) == 160 * 128 for frame in frames)
    if not (directory := os.getenv("CGDN1_PREVIEW_DIR")):
        return

    from PIL import Image, ImageDraw

    path = Path(directory)
    path.mkdir(parents=True, exist_ok=True)
    sheet = Image.new("RGB", (4 * 350, ((len(CASES) + 3) // 4) * 320 + 62), "#242a31")
    labels = ImageDraw.Draw(sheet)
    labels.text((15, 12), "CGDN1 Home/Clock - actual 160 x 128 C++ renderer", fill="white")
    labels.text((15, 32), "Panel B 4-bpp grayscale   |   Modern = Inter   |   High Readability = Atkinson Hyperlegible Next Bold digits   |   2x nearest-neighbor", fill="#d6dbe3")
    for i, (frame, (filename, title, description)) in enumerate(zip(frames, CASES)):
        image = Image.frombytes("L", (160, 128), bytes(int(pixel, 16) * 17 for pixel in frame))
        image.save(path / f"{filename}.png")
        x, y = 15 + (i % 4) * 350, 57 + (i // 4) * 320
        labels.text((x, y), title, fill="white")
        labels.text((x, y + 18), description, fill="#d6dbe3")
        sheet.paste(image.resize((320, 256), Image.Resampling.NEAREST), (x, y + 40))
    sheet.save(path / "clock-final-comparison.png")
