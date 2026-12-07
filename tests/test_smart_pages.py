import hashlib
import os
from pathlib import Path

import pytest

from test_v030 import ROOT, compile_cpp


DISPLAY = ROOT / "components/cgdn1_display"


def test_smart_navigation_and_wire(tmp_path):
    compile_cpp(tmp_path, r'''
#include <cassert>
#include "smart_pages.h"
using namespace esphome::cgdn1_display;

int main() {
  const page_wire::Bytes v035{0x49, 0x55, 0x02, 0xb7, 0x31, 0xa7, 0x96, 0x02,
                            0x61, 0x27, 0x80, 0x00, 0x3f, 0x06, 0x64, 0xd1};
  SmartSettings p;
  assert(smart_wire::decode(v035.data(), v035.size(), p));
  assert(p.home_page == FORECAST_PAGE && p.order.back() == INFO_PAGE && p.clock_fields == 7);
  assert(p.clock_24h && p.shift_interval_s == 27 && p.dim_ratio_pct == 35);
  assert(!p.conditional && !p.smart_rotation && p.layouts[4] == SENSOR_CLASSIC);
  assert(smart_wire::encode(p).size == sizeof(UiPrefs));
  p.page_mask |= 1 << TEMP_PAGE;
  p.rotation_mask |= 1 << TEMP_PAGE;
  p.home_page = TEMP_PAGE;
  p.conditional = 1 << 4;
  p.targets[4] = {-25, 260, 10};
  p.layouts[4] = SENSOR_DETAILED;
  p.smart_rotation = true;
  const auto wire = smart_wire::encode(p);
  assert(wire.size == 61);
  SmartSettings q;
  assert(smart_wire::decode(wire.bytes.data(), wire.size, q));
  assert(q.targets == p.targets && q.layouts == p.layouts && q.conditional == p.conditional && q.smart_rotation);
  assert(q.clock_fields == p.clock_fields && q.rotation_mask == p.rotation_mask && q.home_page == TEMP_PAGE);
  const auto hex = smart_wire::extension_hex(q);
  assert(smart_wire::parse_extension(hex.data(), q));
  assert(!smart_wire::parse_extension("ab", q));
  for (size_t i = 0; i < wire.size; ++i) {
    auto corrupt = wire.bytes;
    corrupt[i] ^= 1;
    assert(!smart_wire::decode(corrupt.data(), corrupt.size(), q));
  }
  auto invalid = wire.bytes;
  invalid[3 + sizeof(UiPrefs)] = 255;
  smart_wire::put16(invalid.data() + wire.size - 2, smart_wire::crc(invalid.data(), wire.size - 2));
  assert(!smart_wire::decode(invalid.data(), invalid.size(), q));
  assert(!smart_wire::decode(wire.bytes.data(), wire.size - 1, q));
  q.targets[4].low = -401;
  assert(!smart_wire::encode(q).size);
  q.targets[4] = {0, 5, 3};
  assert(!smart_wire::encode(q).size);

  SmartNavigation nav;
  std::array<PageSample, SENSOR_PAGES> samples{};
  const auto bit = 1 << TEMP_PAGE;
  nav.refresh(p, samples, 0);
  assert(nav.effective().home_page == TEMP_PAGE && !nav.attention());
  samples[4] = {10, 1000};
  nav.refresh(p, samples, 1000);
  nav.refresh(p, samples, 65000);  // An unchanged reading cannot carry a dwell through staleness.
  samples[4] = {10, 66000};
  nav.refresh(p, samples, 66000);
  for (uint32_t now = 76000; now <= 126000; now += 10000) {
    samples[4] = {10, now};
    nav.refresh(p, samples, now);
  }
  assert(!(nav.effective().page_mask & bit) && !(nav.effective().rotation_mask & bit));
  assert(nav.effective().home_page == CLOCK_PAGE && p.home_page == TEMP_PAGE);
  assert(nav.show(p, TEMP_PAGE, 126000));
  assert(!nav.show(p, RH_PAGE, 126000));  // Explicitly hidden in the old configuration.
  nav.refresh(p, samples, 126001);
  assert(nav.showing_lease() && (nav.effective().page_mask & bit) && !(nav.effective().rotation_mask & bit));
  samples[4] = {10, 145000};
  nav.refresh(p, samples, 145000);
  samples[4] = {10, 155000};
  nav.refresh(p, samples, 156000);
  assert(!nav.showing_lease() && !(nav.effective().page_mask & bit));
  samples[4] = {30, 160000};
  nav.refresh(p, samples, 160000);
  samples[4] = {30, 175000};
  nav.refresh(p, samples, 175000);
  samples[4] = {31, 190000};
  nav.refresh(p, samples, 190000);
  assert(nav.attention() == bit && nav.effective().home_page == TEMP_PAGE);
  const auto pages = visible_pages(nav.effective());
  assert(pages.ids[nav.next_rotation(pages.index_of(CLOCK_PAGE))] == TEMP_PAGE);
  samples[4] = {-8, 191000};
  p.targets[4] = {-100, 120, 5};
  nav.refresh(p, samples, 191000);
  assert(!nav.attention());
  nav.refresh(p, samples, 221000);
  assert(!nav.attention() && (nav.effective().page_mask & bit));  // Unavailable pages remain reachable.

  SmartNavigation visits;
  p.attention_visit = p.assistant_conditional = p.forecast_conditional = true;
  p.targets[4] = {-200, 200, 10};
  p.home_page = FORECAST_PAGE;
  p.page_mask |= 1 << ASSISTANT_PAGE;
  visits.refresh(p, samples, 300000);
  assert(visits.effective().home_page == CLOCK_PAGE);
  assert(!(visits.effective().page_mask & ((1 << ASSISTANT_PAGE) | (1 << FORECAST_PAGE))));
  for (uint32_t now = 301000; now <= 331000; now += 10000) {
    samples[4] = {30, now};
    visits.refresh(p, samples, now, {true, true, false});
  }
  assert(visits.effective().home_page == FORECAST_PAGE);
  assert(visits.attention_page(331000, true) == TEMP_PAGE);
  visits.show_attention(p, TEMP_PAGE, CLOCK_PAGE, 331000);
  assert(visits.take_attention_return() < 0 && visits.attention_page(331001, true) < 0);
  visits.refresh(p, samples, 361000, {true, true, true});
  assert(!visits.attention() && visits.take_attention_return() == CLOCK_PAGE);
  assert(!(visits.effective().page_mask & (1 << ASSISTANT_PAGE)));
  for (uint32_t now = 371000; now <= 401000; now += 10000) {
    samples[4] = {30, now};
    visits.refresh(p, samples, now);
  }
  assert(visits.attention_page(401000, true) < 0);  // A new excursion inside cooldown.
}
''', DISPLAY)


def test_nvs_storage_uses_original_key_and_retries(tmp_path):
    key = 1944399030 ^ int(hashlib.md5(b"ui_prefs").hexdigest()[:8], 16)
    assert str(key) in (DISPLAY / "page_preferences.h").read_text()
    (tmp_path / "nvs.h").write_text(r'''
#pragma once
#include <cstddef>
using esp_err_t = int;
using nvs_handle_t = int;
constexpr int ESP_OK = 0, ESP_ERR_NVS_NOT_FOUND = 1, ESP_ERR_NVS_INVALID_LENGTH = 2;
constexpr int NVS_READONLY = 0, NVS_READWRITE = 1;
int nvs_open(const char *, int, int *);
int nvs_get_blob(int, const char *, void *, size_t *);
int nvs_set_blob(int, const char *, const void *, size_t);
int nvs_commit(int);
void nvs_close(int);
''')
    compile_cpp(tmp_path, r'''
#include <cassert>
#include <vector>
#include "page_preferences.h"
using namespace esphome::cgdn1_display;

std::vector<uint8_t> flash;
int writes = 0;
bool full = false, fail_verify = false;
int nvs_open(const char *name, int mode, int *handle) {
  assert(std::string_view(name) == "esphome");
  *handle = mode;
  return ESP_OK;
}
int nvs_get_blob(int handle, const char *key, void *out, size_t *size) {
  assert(std::string_view(key) == PagePreferences::KEY);
  if (handle == NVS_READWRITE && fail_verify) return 3;
  if (flash.empty()) return ESP_ERR_NVS_NOT_FOUND;
  if (*size < flash.size()) return ESP_ERR_NVS_INVALID_LENGTH;
  *size = flash.size();
  std::memcpy(out, flash.data(), *size);
  return ESP_OK;
}
int nvs_set_blob(int handle, const char *key, const void *in, size_t size) {
  assert(handle == NVS_READWRITE && std::string_view(key) == PagePreferences::KEY);
  ++writes;
  if (full) return 3;
  const auto *data = static_cast<const uint8_t *>(in);
  flash.assign(data, data + size);
  return ESP_OK;
}
int nvs_commit(int) { return ESP_OK; }
void nvs_close(int) {}

int main() {
  UiPrefs legacy;
  legacy.clock_24h = 1;
  const auto *raw = reinterpret_cast<const uint8_t *>(&legacy);
  flash.assign(raw, raw + sizeof(legacy));
  PagePreferences prefs;
  prefs.load();
  assert(prefs.settings().clock_24h && std::string_view(prefs.status()) == "stored");
  prefs.tick(600000);
  auto edit = prefs.settings();
  assert(prefs.update(edit, 10));  // Identical intent does not rewrite a legacy record.
  prefs.flush(10);
  assert(!writes && flash.size() == 16);
  edit.layouts[0] = SENSOR_MODERN;
  assert(prefs.update(edit, 11));
  assert(std::string_view(prefs.status()) == "pending");
  PagePreferences after_cut;
  after_cut.load();
  assert(after_cut.settings().layouts[0] == SENSOR_CLASSIC);
  prefs.tick(300010);
  assert(!writes);
  full = true;
  prefs.tick(300011);
  assert(writes == 1 && flash.size() == 16 && std::string_view(prefs.status()) == "error");
  full = false;
  prefs.tick(600010);
  assert(writes == 1);
  prefs.tick(600011);
  assert(writes == 2 && flash.size() == 61 && std::string_view(prefs.status()) == "stored");
  PagePreferences after_write;
  after_write.load();
  assert(after_write.settings().layouts[0] == SENSOR_MODERN && after_write.settings().clock_24h);
  auto next = edit;
  next.layouts[1] = SENSOR_DETAILED;
  assert(prefs.update(next, 700000));
  fail_verify = true;
  prefs.tick(1000000);
  assert(writes == 3 && std::string_view(prefs.status()) == "error");
  assert(prefs.update(edit, 1000001));
  fail_verify = false;
  prefs.tick(1300000);
  assert(writes == 4);
  PagePreferences repaired;
  repaired.load();
  assert(repaired.settings().layouts == edit.layouts);
  flash[2] ^= 1;
  PagePreferences unknown;
  unknown.load();
  assert(std::string_view(unknown.status()) == "error");
  unknown.tick(1800000);
  assert(writes == 4);

  // Stage both older formats without invoking slot selection or touching device NVS.
  auto before_rollback = edit;
  before_rollback.layouts[1] = SENSOR_MINIMAL;
  for (const bool restore_v2 : {true, false}) {
    assert(repaired.update(before_rollback, 1800000));
    repaired.flush(1800000);
    assert(flash.size() == 61);
    SmartSettings staged;
    staged.clock_24h = 1;
    staged.shift_interval_s = 27;
    staged.dim_ratio_pct = 35;
    staged.infra_modes = {0, 0, 0, 0};
    staged.intel_modes = {0, 0, 0};
    if (restore_v2) {
      staged.order = migrate_legacy_order({0, 1, 3, 2, 4, 5, 6, 7, 9, 8});
      staged.page_mask = 0x305;
      staged.rotation_mask = 0x201;
      staged.home_page = FORECAST_PAGE;
      staged.style = AIR_CLOCK;
      staged.clock_fields = 7;
      staged.bottom_row = AQI_ROW;
      staged.battery_icon = BATTERY_ALWAYS;
    } else {
      staged.page_mask = 0x105;
      staged.rotation_mask = 0x005;
    }
    const auto projection = smart_wire::encode(staged);
    SmartSettings parsed;
    assert(projection.size == 16 && smart_wire::decode(projection.bytes.data(), projection.size, parsed));
    assert(repaired.update(parsed, 1800010));
    repaired.flush(1800010);
    assert(flash.size() == 16 && std::string_view(repaired.status()) == "stored");
    UiPrefs old_reader;
    std::memcpy(static_cast<void *>(&old_reader), flash.data(), flash.size());
    const auto old_prefs = decode_page_settings(old_reader);
    assert(old_prefs.clock_24h && old_prefs.shift_interval_s == 27 && old_prefs.dim_ratio_pct == 35);
    if (restore_v2) {
      assert(old_reader.version == 2 && old_prefs.page_mask == 0x305 && old_prefs.order == staged.order);
      assert(old_prefs.home_page == FORECAST_PAGE && old_prefs.battery_icon == BATTERY_ALWAYS);
    } else {
      const auto legacy = sanitize_ui_prefs(old_reader);
      assert(old_reader.version == 1 && legacy.page_mask == 0x105 && legacy.home_page == CLOCK_PAGE);
    }
  }
}
''', tmp_path, DISPLAY)


def test_sensor_layouts_at_all_pixel_shifts(tmp_path):
    from PIL import Image, ImageDraw, ImageFont

    cache = ROOT / "assets/fonts"
    files = [cache / f"RobotoCondensed-{weight}.ttf" for weight in (700, 900)]
    assert all(file.exists() for file in files), "missing bundled OLED fonts"
    fonts = [ImageFont.truetype(str(file), size, layout_engine=ImageFont.Layout.BASIC) for file, size in zip(files, (14, 46))]
    # These glyph advances are used by the shared renderer for line fitting.
    glyphs = [*range(32, 127), 0xb0, 0xb3, 0xb5]
    widths = [
        ",".join(str(round(font.getlength(chr(code)))) for code in glyphs)
        for font in fonts
    ]
    rendered = compile_cpp(tmp_path, r'''
#include <iostream>
#include "sensor_layout.h"
using namespace esphome::cgdn1_display;
int main() {
  const int widths[2][98] = {{''' + widths[0] + '},{' + widths[1] + r'''}};
  const auto measure = [&](bool large, const std::string &s) {
    int width = 0;
    for (const unsigned char ch : s) {
      if (ch >= 32 && ch <= 126) width += widths[large][ch - 32];
      if (ch == 0xb0 || ch == 0xb3 || ch == 0xb5)
        width += widths[large][ch == 0xb0 ? 95 : ch == 0xb3 ? 96 : 97];
    }
    return width;
  };
  for (int page = PM1_PAGE; page <= RH_PAGE; ++page) {
    SmartSettings p;
    const int index = page - PM1_PAGE;
    p.targets[index] = page == TEMP_PAGE ? FixedTarget{-400, 850, 10} : FixedTarget{0, 1000, 10};
    for (int layout = SENSOR_MODERN; layout <= SENSOR_MINIMAL; ++layout) {
      p.layouts[index] = layout;
      const float reading = page == TEMP_PAGE ? -39.9f : page == RH_PAGE ? 100.0f : 10000.0f;
      for (bool fresh : {true, false}) {
        draw_sensor_layout(page, p, reading, fresh, measure, [](int y, bool large, const char *text) {
          std::cout << y << '|' << large << '|' << text << '\n';
        });
        std::cout << "end\n";
      }
    }
  }
}
''', DISPLAY).strip().split("\nend")
    frames = [frame.strip() for frame in rendered if frame.strip()]
    assert len(frames) == 36
    for index, frame in enumerate(frames):
        for sx in range(-2, 3):
            for sy in range(-2, 3):
                image = Image.new("1", (160, 128))
                draw = ImageDraw.Draw(image)
                bottom = 2
                for line in frame.splitlines():
                    y, large, text = line.split("|")
                    xy = (80 + sx, int(y) + sy)
                    font = fonts[int(large)]
                    box = draw.textbbox(xy, text, font=font, anchor="mt")
                    assert 2 <= box[0] <= box[2] <= 158 and bottom <= box[1] <= box[3] <= 126
                    bottom = box[3]
                    draw.text(xy, text, font=font, anchor="mt", fill=1)
                if sx == sy == 0 and (directory := os.getenv("CGDN1_PREVIEW_DIR")):
                    output = Path(directory)
                    output.mkdir(parents=True, exist_ok=True)
                    image.save(output / f"smart-sensor-{index:02}.png")

def test_per_page_dwell_and_pin(tmp_path):
    compile_cpp(tmp_path, r"""
#include <cassert>
#include "smart_pages.h"
using namespace esphome::cgdn1_display;
int main() {
  SmartNavigation nav;
  assert(nav.dwell_seconds(CLOCK_PAGE, 45) == 45);
  assert(nav.configure_dwell(CLOCK_PAGE, 300, true));
  assert(!nav.configure_dwell(CLOCK_PAGE, 301, false));
  assert(!nav.configure_dwell(-1, 15, true));
  assert(!nav.configure_dwell(PAGE_COUNT + CUSTOM_PAGE_SLOTS, 15, true));
  assert(nav.pinned(CLOCK_PAGE) && !nav.pinned(INFO_PAGE));
  assert(nav.dwell_seconds(CLOCK_PAGE, 45) == 300);
  assert(nav.dwell_seconds(INFO_PAGE, 45) == 45);
  assert(nav.configure_dwell(CLOCK_PAGE, 0, false));
  assert(!nav.pinned(CLOCK_PAGE) && nav.dwell_seconds(CLOCK_PAGE, 45) == 45);
}
""", DISPLAY)
