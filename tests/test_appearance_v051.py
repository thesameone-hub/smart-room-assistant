"""V0.5.1 Appearance, Typography, IUx06 Migration, MQTT Contract, and 160x128 OLED Renderer Tests."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

REPO = Path(__file__).resolve().parents[1]
COMPONENTS = REPO / "components"
TOOLS = REPO / "tools"
sys.path.insert(0, str(TOOLS))

import cgdn1_display_settings as dset  # noqa: E402


def _find_gpp() -> str:
    for cand in ("g++", r"C:\msys64\ucrt64\bin\g++.exe", r"C:\msys64\mingw64\bin\g++.exe"):
        try:
            r = subprocess.run([cand, "--version"], capture_output=True, text=True)
            if r.returncode == 0:
                return cand
        except OSError:
            continue
    pytest.skip("g++ not available")


CPP_HARNESS = r"""
#include <cassert>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <string>
#include <vector>

#include "cgdn1_display/appearance.h"
#include "cgdn1_display/ui_fonts.h"
#include "cgdn1_display/ui_layout.h"
#include "cgdn1_display/ui_icons.h"
#include "cgdn1_display/smart_pages.h"
#include "cgdn1_display/weather_clock.h"
#include "cgdn1_display/sensor_layout.h"
#include "cgdn1_display/forecast_layout.h"
#include "cgdn1_display/infra_pages.h"
#include "cgdn1_display/intelligence_pages.h"
#include "cgdn1_display/detail_view.h"
#include "cgdn1_display/widget_pages.h"
#include "cgdn1_display/notify_layout.h"
#include "cgdn1_display/provider_tag.h"

using namespace esphome::cgdn1_display;

struct Canvas {
  uint8_t px[128][160]{};
  int sx{0}, sy{0};
  int oob{0};
  std::vector<std::string> texts;

  void clear() {
    std::memset(px, 0, sizeof(px));
    oob = 0;
    texts.clear();
  }
  void plot(int x, int y) {
    const int rx = x + sx;
    const int ry = y + sy;
    if (rx < 0 || rx >= 160 || ry < 0 || ry >= 128) {
      ++oob;
      return;
    }
    px[ry][rx] = 1;
  }
  void save_pbm(const std::string &path) const {
    std::ofstream f(path, std::ios::binary);
    f << "P5\n160 128\n255\n";
    for (int y = 0; y < 128; ++y)
      for (int x = 0; x < 160; ++x)
        f.put(px[y][x] ? char(255) : char(0));
  }
};

static bool find_tag(const Canvas &cv, const char *text) {
  const int w = provider_tag_width(text);
  bool want[9][96]{};
  draw_provider_tag(1, 1, text, [&](int x, int y) { want[y][x] = true; });
  for (int oy = 0; oy + 9 <= 128; ++oy)
    for (int ox = 0; ox + w + 2 <= 160; ++ox) {
      bool same = true;
      for (int y = 0; y < 9 && same; ++y)
        for (int x = 0; x < w + 2 && same; ++x) same = (cv.px[oy + y][ox + x] != 0) == want[y][x];
      if (same) return true;
    }
  return false;
}

static void test_schema_and_migration() {
  // 1. Default appearance stays IUx05 (70 B) when V5 features active
  SmartSettings s{};
  s.follow_co2 = true;
  auto enc5 = smart_wire::encode(s);
  assert(enc5.size == smart_wire::V5_RECORD_SIZE);
  assert(enc5.bytes[0] == 'I' && enc5.bytes[1] == 'U' && enc5.bytes[2] == 5);

  // 2. Decoding IUx05 migrates cleanly with Original appearance default
  SmartSettings dec5{};
  assert(smart_wire::decode(enc5.bytes.data(), enc5.size, dec5));
  assert(dec5.appearance.profile == PROFILE_ORIGINAL);
  assert(dec5.appearance.indicator_mode == IND_ON_NAV);
  assert(dec5.follow_co2 == true);

  // 3. Customized appearance encodes IUx06 (80 B) and round-trips losslessly
  SmartSettings s6 = s;
  apply_profile_preset(s6.appearance, PROFILE_HIGH_READABILITY);
  s6.appearance.text_size = TEXT_LARGE;
  s6.appearance.num_style = NUM_OUTLINED;
  s6.appearance.indicator_mode = IND_NUMERIC;
  s6.appearance.page_overrides[NETWORK_PAGE] = OVERRIDE_TECHNICAL;
  s6.appearance.page_overrides[CLOCK_PAGE] = OVERRIDE_MODERN;
  auto enc6 = smart_wire::encode(s6);
  assert(enc6.size == smart_wire::V6_RECORD_SIZE);
  assert(enc6.bytes[2] == 6);

  SmartSettings dec6{};
  assert(smart_wire::decode(enc6.bytes.data(), enc6.size, dec6));
  assert(dec6.appearance == s6.appearance);
  assert(dec6.follow_co2 == true);

  // Print hex for Python rollback projection test
  auto hex6 = smart_wire::to_hex(enc6.bytes, enc6.size);
  std::printf("V6_HEX=%s\n", hex6.data());

  // 4. Corrupt CRC rejected
  enc6.bytes[79] ^= 0xFF;
  SmartSettings bad{};
  assert(!smart_wire::decode(enc6.bytes.data(), enc6.size, bad));

  // 5. Per-page resolution inherits global or applies override
  const auto eff_net = resolve_page_appearance(dec6.appearance, NETWORK_PAGE);
  assert(eff_net.diag_font == FONT_PLEX_MONO);
  const auto eff_clk = resolve_page_appearance(dec6.appearance, CLOCK_PAGE);
  assert(eff_clk.clock_font == FONT_INTER);
  const auto eff_co2 = resolve_page_appearance(dec6.appearance, CO2_PAGE);
  assert(eff_co2.sensor_font == FONT_ATKINSON);
}

static void render_scene(Canvas &cv, const std::string &scene, uint8_t family, uint8_t text_size,
                         uint8_t num_weight, uint8_t num_style, uint8_t ind_mode, bool fmt24) {
  cv.clear();
  // Use Inter as host-test proxy when family==FONT_LEGACY (ESPHome Roboto Condensed not linked on host)
  const uint8_t rfam = family == FONT_LEGACY ? FONT_INTER : family;
  const UiBitmapFont *bm_hero = select_bitmap_font(rfam, ROLE_HERO, text_size, num_weight);
  const UiBitmapFont *bm_head = select_bitmap_font(rfam, ROLE_HEADING, text_size);
  const UiBitmapFont *bm_body = select_bitmap_font(rfam, ROLE_BODY, text_size);
  const UiBitmapFont *bm_ind = select_bitmap_font(rfam, ROLE_BODY, TEXT_COMPACT);
  assert(bm_hero && bm_head && bm_body && bm_ind);

  auto make_measure = [](const UiBitmapFont *bm) {
    return [bm](const std::string &s) { return measure_bitmap_text(*bm, s); };
  };
  auto m_body = make_measure(bm_body);
  auto m_head = make_measure(bm_head);
  auto m_hero = make_measure(bm_hero);
  auto plot = [&](int x, int y) { cv.plot(x, y); };
  const bool outline = (num_style == NUM_OUTLINED);

  auto print_align = [&](int x, int y, int align, bool title_font, const char *txt) {
    cv.texts.emplace_back(txt ? txt : "");
    draw_bitmap_text(*(title_font ? bm_head : bm_body), x, y, align, txt ? txt : "", plot, false);
  };

  SmartSettings p{};
  p.clock_24h = fmt24 ? 1 : 0;

  if (scene == "clock_weather" || scene == "clock_classic" || scene == "clock_minimal" || scene == "clock_air" || scene == "clock_norow_mqtt" ||
      scene == "clock_default_mqtt" || scene == "clock_air_only_mqtt" || scene == "clock_default_ha") {
    if (scene == "clock_weather" || scene == "clock_norow_mqtt" || scene.rfind("clock_default", 0) == 0 ||
        scene == "clock_air_only_mqtt") set_style_defaults(p, WEATHER_CLOCK);
    else if (scene == "clock_classic") set_style_defaults(p, CLASSIC_CLOCK);
    else if (scene == "clock_minimal") set_style_defaults(p, MINIMAL_CLOCK);
    else set_style_defaults(p, AIR_CLOCK);
    if (scene == "clock_norow_mqtt") p.bottom_row = NO_ROW;
    ClockReadings r{};
    r.date = {"Wed, 02 Dec", "02 Dec", "02/12"};
    r.synced = true;
    r.weather_mqtt = scene == "clock_norow_mqtt" || scene == "clock_default_mqtt";
    r.air_mqtt = scene == "clock_default_mqtt" || scene == "clock_air_only_mqtt";
    if (scene == "clock_default_mqtt" || scene == "clock_air_only_mqtt") r.ambient_severity = 4;
    r.usb = false;
    r.hour = 23;
    r.minute = 41;
    r.wmo = 2;
    r.aqi = 112;
    r.outdoor = 28.0f;
    r.temperature = 25.8f;
    r.humidity = 54.0f;
    r.battery = 82.0f;
    r.co2 = 1488.0f;
    r.indoor_pm = 34.0f;
    r.outdoor_pm = 68.0f;
    draw_clock(p, r, m_body, [&](const char *period) {
                 return bitmap_text_ink_x(*bm_body, period);
               },
               [&](const char *text) { return bitmap_text_ink_x(*bm_hero, text); },
               bm_hero->ascent - bm_body->ascent,
               [&](int x, int y, bool center, const char *txt) {
                 cv.texts.emplace_back(txt ? txt : "");
                 draw_bitmap_text(*bm_body, x, y, center ? 2 : 0, txt, plot);
               },
               [&](int x, int y, int scale, const char *txt) {
                 cv.texts.emplace_back(txt);
                 draw_bitmap_text_gray(*bm_hero, x, y, 0, txt,
                                       [&](int px, int py, uint8_t) { plot(px, py); },
                                       15, outline, true, scale);
               },
               plot);
  } else if (scene == "co2_1488" || scene == "temp_258" || scene == "pm25_modern") {
    const int pg = scene == "co2_1488" ? CO2_PAGE : (scene == "temp_258" ? TEMP_PAGE : PM25_PAGE);
    const float val = scene == "co2_1488" ? 1488.0f : (scene == "temp_258" ? 25.8f : 46.0f);
    p.layouts[pg - PM1_PAGE] = scene == "pm25_modern" ? SENSOR_DETAILED : SENSOR_MODERN;
    p.targets[pg - PM1_PAGE] = {0, 35, 5};
    draw_sensor_layout(pg, p, val, true,
                       [&](bool large, const std::string &s) { return large ? m_hero(s) : m_body(s); },
                       [&](int y, bool large, const char *txt) {
                         cv.texts.emplace_back(txt ? txt : "");
                         draw_bitmap_text(*(large ? bm_hero : bm_body), 80, y, 2, txt ? txt : "",
                                          plot, large && outline);
                       },
                       "Rising");
  } else if (scene == "forecast") {
    std::array<ForecastRow, 4> rows{{
        {"14:00", 29, 1, false, 10},
        {"17:00", 27, 2, false, 20},
        {"20:00", 24, 0, true, 0},
        {"23:00", 22, 3, true, 40},
    }};
    draw_forecast(rows, 28.0f, 1, false, true, 31, 21, m_body,
                  [&](int x, int y, bool center, const char *txt) {
                    cv.texts.emplace_back(txt ? txt : "");
                    draw_bitmap_text(*bm_body, x, y, center ? 2 : 0, txt ? txt : "", plot, false);
                  },
                  plot);
  } else if (scene == "forecast_detail" || scene == "advice_detail_mqtt" || scene == "temp_detail_mqtt") {
    const UiBitmapFont *bm_info = select_bitmap_font(rfam, ROLE_BODY, std::min<uint8_t>(text_size, TEXT_NORMAL));
    assert(bm_info);
    auto m_info = make_measure(bm_info);
    auto print_info = [&](int x, int y, int align, int role, const char *txt) {
      cv.texts.emplace_back(txt ? txt : "");
      (void) role;  // the firmware prints every detail-card role in the font it measures with
      draw_bitmap_text(*bm_info, x, y, align, txt ? txt : "", plot, false);
    };
    auto hline = [&](int x, int y, int w) { for (int i = 0; i < w; ++i) plot(x + i, y); };
    auto rect = [&](int x, int y, int w, int h) {
      for (int j = 0; j < h; ++j) for (int i = 0; i < w; ++i) plot(x + i, y + j);
    };
    if (scene == "forecast_detail") {
      std::array<ForecastRow, 4> rows{{
          {"02:00", 21, 3, true, 40}, {"05:00", 20, 2, true, 10},
          {"08:00", 23, 1, false, 0}, {"11:00", 27, 0, false, 0},
      }};
      draw_forecast(rows, NAN, -1, false, false, 0, 0, m_info,
                    [&](int x, int y, bool center, const char *txt) {
                      cv.texts.emplace_back(txt ? txt : "");
                      draw_bitmap_text(*bm_info, x, y, center ? 2 : 0, txt ? txt : "", plot, false);
                    },
                    plot, "NEXT +5-8H", "Open-Meteo");
      rect(4, 118, 120, 2);
    } else if (scene == "advice_detail_mqtt") {
      DetailRow rows[4]{{"Limits", "CO2 1000 / PM 25"}, {"Outdoor", "PM 42 / 28C"}, {"Open window", ""}, {"briefly.", ""}};
      draw_detail_card("ADVICE DETAIL", "HIGH", rows, 4, 0.75f, m_info, print_info, hline, rect, "CAMS/Open-Meteo");
    } else {
      SensorDetailData td{};
      td.page = TEMP_PAGE; td.trend = "Stable"; td.d15 = 0.2f; td.d30 = 0.4f;
      td.low = 17; td.high = 29; td.hyst = 1; td.raw_val = 26.1f; td.comp_or_off = -2.6f;
      td.outdoor_val = 28.0f; td.outdoor_mqtt = true;
      draw_sensor_detail(td, 0.75f, m_info, print_info, hline, rect, plot);
    }
  } else if (scene == "widget_mqtt") {
    const UiBitmapFont *bm_w = select_bitmap_font(rfam, ROLE_BODY, TEXT_COMPACT);
    assert(bm_w);
    WidgetPage wp;
    assert(widget_page("Outdoor", 4, "pqab", 8, true, true, false, wp));
    draw_widgets(wp, make_measure(bm_w),
                 [&](int x, int y, const char *txt, bool) {
                   cv.texts.emplace_back(txt ? txt : "");
                   draw_bitmap_text(*bm_w, x, y, 2, txt ? txt : "", plot, false);
                 },
                 [](char c) {
                   if (c == 'p') return std::make_pair("Outdoor temp", "28.0 C");
                   if (c == 'q') return std::make_pair("Outdoor AQI", "112");
                   return std::make_pair("Time", "23:41");
                 },
                 [](char, WidgetCell) {}, plot, true);
  } else if (scene == "widget3_mqtt") {
    const UiBitmapFont *bm_w = select_bitmap_font(rfam, ROLE_BODY, TEXT_COMPACT);
    WidgetPage wp;
    assert(widget_page("Outdoor", 3, "pqa", 8, true, true, false, wp));
    draw_widgets(wp, make_measure(bm_w),
                 [&](int x, int y, const char *txt, bool) { draw_bitmap_text(*bm_w, x, y, 2, txt, plot, false); },
                 [](char c) {
                   if (c == 'p') return std::make_pair("Outdoor temp", "28.0 C");
                   if (c == 'q') return std::make_pair("Outdoor AQI", "112");
                   return std::make_pair("Time", "23:41");
                 },
                 [](char, WidgetCell) {}, plot, true);
  } else if (scene == "pm25_detail_mqtt" || scene == "pm25_detail_ha") {
    const UiBitmapFont *bm_info = select_bitmap_font(rfam, ROLE_BODY, std::min<uint8_t>(text_size, TEXT_NORMAL));
    std::array<uint16_t, HistorySpark::SLOTS> spark;
    for (size_t i = 0; i < spark.size(); ++i) spark[i] = static_cast<uint16_t>(10 + (i % 7) * 6);
    SensorDetailData sd{};
    sd.page = PM25_PAGE; sd.trend = "Rising"; sd.d15 = 4; sd.outdoor_val = 68; sd.low = 0; sd.high = 35; sd.hyst = 5;
    sd.outdoor_mqtt = scene == "pm25_detail_mqtt";
    sd.spark = &spark; sd.spark_sum = {10, 22, 46};
    draw_sensor_detail(sd, 0.75f, make_measure(bm_info),
                       [&](int x, int y, int align, int, const char *txt) {
                         cv.texts.emplace_back(txt);
                         draw_bitmap_text(*bm_info, x, y, align, txt, plot, false);
                       },
                       [&](int x, int y, int w) { for (int i = 0; i < w; ++i) plot(x + i, y); },
                       [&](int x, int y, int w, int h) {
                         for (int j = 0; j < h; ++j) for (int i = 0; i < w; ++i) plot(x + i, y + j);
                       },
                       plot);
  } else if (scene == "assistant_snooze_mqtt") {
    // Mirrors the coordinates of the Assistant page in cgdn1_prod.yaml.
    const UiBitmapFont *bm_info = select_bitmap_font(rfam, ROLE_BODY, std::min<uint8_t>(text_size, TEXT_NORMAL));
    const auto line = [&](int x, int y, int align, const char *txt) {
      draw_bitmap_text(*bm_info, x, y, align, txt, plot, false);
    };
    line(4, 9, 0, "ASSISTANT");
    line(156, 9, 1, "HIGH");
    for (int x = 4; x < 156; ++x) plot(x, 24);
    draw_ui_icon(UI_ICON_WIND, 2, 35, plot);
    line(22, 35, 0, "CO2 vs outdoor PM");
    line(80, 62, 2, "CO2 1240  Out PM 68");
    line(80, 84, 2, "Brief air or filter");
    line(80, 104, 2, "Tap centre: snooze");
    draw_provider_tag(156 - provider_tag_width(TAG_CAMS_OPEN_METEO), 27, TAG_CAMS_OPEN_METEO, plot);
  } else if (scene == "notice_mqtt" || scene == "notice_simplified_mqtt" || scene == "notice_user") {
    const UiBitmapFont *bm_info = select_bitmap_font(rfam, ROLE_BODY, std::min<uint8_t>(text_size, TEXT_NORMAL));
    cgdn1_notify::Message m;
    m.title = "Outdoor PM is lower";
    m.text = "Outdoor modeled PM2.5 is lower than indoors; check thermal comfort";
    m.labels[cgdn1_notify::TAP_LEFT] = "Dismiss";
    m.labels[cgdn1_notify::TAP_RIGHT] = "Snooze 30m";
    if (scene != "notice_user") m.source = TAG_CAMS_OPEN_METEO;
    const cgdn1_notify::Measure measure = make_measure(bm_info);
    NotifyFontMetrics fm{};
    fm.title_lh = fm.small_lh = bm_info->line_height;
    fm.title_pitch = fm.body_pitch = fm.small_pitch = bm_info->line_height + 2;
    const UiLuminance lum{};
    draw_notification_card(m, 0.75f, lum, scene == "notice_simplified_mqtt", fm, measure, measure, measure,
                           [&](int x, int y, int align, int, const char *txt, uint8_t) {
                             draw_bitmap_text(*bm_info, x, y, align, txt, plot, false);
                           },
                           [&](int x, int y, int w, uint8_t) { for (int i = 0; i < w; ++i) plot(x + i, y); },
                           [&](int x, int y, int w, int h, uint8_t) {
                             for (int j = 0; j < h; ++j) for (int i = 0; i < w; ++i) plot(x + i, y + j);
                           });
  } else if (scene == "assistant_vent_mqtt") {
    draw_std_header("ASSISTANT", "OK", m_body, print_align);
    draw_ui_icon(UI_ICON_CHECK_CIRCLE, 4, 36, plot);
    print_align(24, 36, 0, true, fit_text_width("Ventilation window open", 130, m_head).c_str());
    print_align(80, 62, 2, false, "CO2 920 ppm");
    print_align(80, 85, 2, false, "Outdoor PM2.5 low");
    print_align(80, 104, 2, false, "CAMS/Open-Meteo");
  } else if (scene == "assistant") {
    draw_std_header("ASSISTANT", "HIGH", m_body, print_align);
    draw_ui_icon(UI_ICON_PURIFIER, 4, 36, plot);
    print_align(24, 36, 0, true, "PM2.5 high");
    print_align(80, 62, 2, false, "46 µg/m³");
    print_align(80, 85, 2, false, "Run purifier");
    print_align(80, 106, 2, false, "Tap centre: snooze");
  } else if (scene == "outlook") {
    OutlookView ov{};
    ov.enabled = true;
    ov.ready = true;
    ov.state = cgdn1_advisor::PredictionState::APPROACHING;
    ov.metric = cgdn1_advisor::PredMetric::CO2;
    ov.confidence = cgdn1_advisor::TrendConfidence::HIGH;
    ov.dir = cgdn1_advisor::TrendDir::RISING;
    ov.current = 1040.0f;
    ov.target = 1200.0f;
    ov.rate_per_min = 12.5f;
    ov.eta_low_min = 11;
    ov.eta_high_min = 15;
    ov.horizon_min = 15;
    ov.coverage_pct = 92;
    draw_outlook_page(ov, m_body, m_head, print_align, plot);
  } else if (scene == "ventilation" || scene == "ventilation_mqtt") {
    VentilationView vv{};
    vv.guidance_enabled = true;
    vv.state = cgdn1_advisor::VentState::CONFLICT_CO2_OUTDOOR_PM;
    vv.co2 = 1240.0f;
    vv.pm25 = 18.0f;
    vv.co2_fresh = true;
    vv.pm25_fresh = true;
    vv.outdoor_pm25 = 78.0f;
    vv.temp_delta_c = 4.0f;
    vv.outdoor_fresh = true;
    vv.outdoor_mqtt = scene == "ventilation_mqtt";
    draw_ventilation_page(vv, m_body, m_head, print_align, plot);
  } else if (scene == "action_idle") {
    ActionView av{};
    draw_action_page(av, m_body, m_head, print_align, plot);
  } else if (scene == "downloads_idle") {
    DownloadsView dv{};
    dv.mqtt_online = true;
    dv.fresh = true;
    dv.avail = true;
    draw_downloads_page(dv, m_body, m_head, print_align, plot);
  } else if (scene == "nas_standby") {
    NasView nv{};
    nv.mqtt_online = true;
    nv.fresh = true;
    nv.mounted = true;
    nv.disk_ok = true;
    nv.power = 2;
    nv.smart = 1;
    nv.used_pct = 14;
    nv.avail_gb = 1502;
    nv.has_smart_age = true;
    nv.smart_age_s = 7200;
    draw_nas_page(nv, m_body, m_head, print_align, plot);
  } else if (scene == "backup_wait") {
    BackupView bv{};
    bv.mqtt_online = true;
    bv.fresh = true;
    bv.state = 0;
    bv.has_next_in = true;
    bv.next_in_s = 3600 * 48;
    draw_backup_page(bv, m_body, m_head, print_align, plot);
  } else if (scene == "network") {
    NetworkView nw{};
    nw.mqtt_online = true;
    nw.fresh = true;
    nw.gw = 1;
    nw.inet = 1;
    nw.dns = 1;
    nw.ts_state = 1;
    nw.ts_online = true;
    nw.router_mqtt_ok = true;
    nw.routers_online = 4;
    nw.routers_total = 4;
    nw.r_state = {1, 1, 1, 1};
    nw.load = 0.07f;
    nw.ram_pct = 51;
    nw.temp_c = 60;
    nw.rx_kbs = 20.0f;
    nw.tx_kbs = 4.0f;
    draw_network_page(nw, m_body, m_head, print_align, plot);
  } else if (scene == "notification") {
    draw_bitmap_text(*bm_head, 80, 6, 2, "Air Quality Alert", plot, false);
    for (int x = 4; x < 156; ++x) plot(x, 24);
    draw_bitmap_text(*bm_body, 80, 44, 2, "CO2 reached 1488 ppm.", plot, false);
    draw_bitmap_text(*bm_body, 80, 62, 2, "Open window briefly.", plot, false);
    for (int x = 4; x < 156; ++x) plot(x, 102);
    draw_bitmap_text(*bm_ind, 6, 105, 0, "L: Snooze 30m", plot, false);
    draw_bitmap_text(*bm_ind, 154, 105, 1, "R: Dismiss", plot, false);
  } else if (scene == "sysinfo") {
    draw_std_header("SYSTEM INFO", "MQTT", m_body, print_align);
    draw_metric_row(34, "Firmware", "v0.5.1", m_body, print_align);
    draw_metric_row(49, "192.0.2.42", "-54 dBm", m_body, print_align);
    draw_metric_row(64, "Bat 4.18V 96%", "USB", m_body, print_align);
    draw_metric_row(79, "Storage", "104 free", m_body, print_align);
    draw_metric_row(94, "Uptime", "3d 14h", m_body, print_align);
  }

  // Test pagination indicator (suppressed on notification)
  const bool suppress = (scene == "notification");
  draw_page_indicator(2, 6, ind_mode, true, suppress,
                      [&](int x, int y, int align, const char *txt) {
                        draw_bitmap_text(*bm_ind, x, y, align, txt, plot, false);
                      },
                      plot);
}

int main(int argc, char **argv) {
  test_schema_and_migration();

  const std::string out_dir = argc > 1 ? argv[1] : "";
  const std::vector<std::string> scenes = {
      "clock_weather", "clock_classic", "clock_minimal", "clock_air",
      "co2_1488", "temp_258", "pm25_modern", "forecast", "assistant",
      "outlook", "ventilation", "action_idle", "downloads_idle",
      "nas_standby", "backup_wait", "network", "notification", "sysinfo"
  };

  Canvas cv;
  // 1. Shift-safety across ALL 25 pixel-shift positions [-2, +2]^2 for representative families
  for (uint8_t fam : {uint8_t(FONT_INTER), uint8_t(FONT_ATKINSON), uint8_t(FONT_PLEX_MONO)}) {
    for (const auto &sc : scenes) {
      for (int sy = -2; sy <= 2; ++sy) {
        for (int sx = -2; sx <= 2; ++sx) {
          cv.sx = sx;
          cv.sy = sy;
          render_scene(cv, sc, fam, TEXT_NORMAL, NUM_MEDIUM, NUM_FILLED, IND_AUTO, true);
          if (cv.oob != 0) {
            std::fprintf(stderr, "OOB pixel (%d) in scene=%s fam=%u shift=(%d,%d)\n",
                         cv.oob, sc.c_str(), unsigned(fam), sx, sy);
            return 2;
          }
        }
      }
    }
  }

  // Credited OLED surfaces: shift-safe [-2,+2]^2 and above indicator row y=121 at sy=+2
  // across Inter, Atkinson, and IBM Plex Mono (plus all 3 text sizes where body text scales).
  const std::vector<std::string> credit_scenes = {
      "clock_norow_mqtt", "forecast_detail", "advice_detail_mqtt",
      "temp_detail_mqtt", "assistant_vent_mqtt", "widget_mqtt",
      "clock_default_mqtt", "clock_air_only_mqtt", "widget3_mqtt", "pm25_detail_mqtt",
      "assistant_snooze_mqtt", "notice_mqtt", "ventilation_mqtt",
  };
  for (uint8_t fam : {uint8_t(FONT_INTER), uint8_t(FONT_ATKINSON), uint8_t(FONT_PLEX_MONO)}) {
    for (const auto &sc : credit_scenes) {
      for (int sy = -2; sy <= 2; ++sy) {
        for (int sx = -2; sx <= 2; ++sx) {
          cv.sx = sx;
          cv.sy = sy;
          render_scene(cv, sc, fam, TEXT_NORMAL, NUM_MEDIUM, NUM_FILLED, IND_AUTO, true);
          assert(cv.oob == 0);
        }
      }
      // The Clock's two-line particle row has always reached the dot row, with or without a credit.
      // Notification cards draw no page dots; their countdown bar sits at the bottom.
      if (sc == "clock_default_mqtt" || sc == "clock_air_only_mqtt" || sc == "notice_mqtt") continue;
      for (int size = 0; size < 3; ++size) {
        cv.sx = 0;
        cv.sy = 2;
        const bool is_detail = (sc == "forecast_detail" || sc == "advice_detail_mqtt" || sc == "temp_detail_mqtt" ||
                                sc == "pm25_detail_mqtt");  // all have a bottom bar
        render_scene(cv, sc, fam, static_cast<decltype(TEXT_NORMAL)>(size), NUM_MEDIUM, NUM_FILLED, IND_OFF, true);
        // Detail cards have an existing 2 px progress bar at y 118, which reaches y 121 when shifted.
        for (int y = is_detail ? 122 : 121; y < 128; ++y)
          for (int x = 0; x < 160; ++x)
            if (cv.px[y][x]) {
              std::fprintf(stderr, "credited scene reaches indicator row: sc=%s fam=%u size=%d y=%d\n",
                           sc.c_str(), unsigned(fam), size, y);
              return 4;
            }
      }
    }
  }

  // Forecast rows and provider credit stay above the page-indicator dots (y 121-123),
  // for every family and text size at the largest downward shift.
  for (uint8_t fam : {uint8_t(FONT_INTER), uint8_t(FONT_ATKINSON), uint8_t(FONT_PLEX_MONO)}) {
    for (int size = 0; size < 3; ++size) {
      cv.sx = 0;
      cv.sy = 2;
      render_scene(cv, "forecast", fam, static_cast<decltype(TEXT_NORMAL)>(size), NUM_MEDIUM, NUM_FILLED, IND_OFF, true);
      for (int y = 121; y < 128; ++y)
        for (int x = 0; x < 160; ++x)
          if (cv.px[y][x]) {
            std::fprintf(stderr, "forecast reaches indicator row: fam=%u size=%d y=%d\n", unsigned(fam), size, y);
            return 3;
          }
    }
  }

  // Small provider tags: present and untouched for publisher data, absent otherwise.
  for (uint8_t fam : {uint8_t(FONT_INTER), uint8_t(FONT_ATKINSON), uint8_t(FONT_PLEX_MONO)}) {
    for (int size = 0; size < 3; ++size) {
      const auto tagged = [&](const char *sc, const char *tag) {
        cv.sx = cv.sy = 0;
        render_scene(cv, sc, fam, static_cast<decltype(TEXT_NORMAL)>(size), NUM_MEDIUM, NUM_FILLED, IND_OFF, true);
        const bool found = find_tag(cv, tag);
        if (!found) std::fprintf(stderr, "tag missing or touched: sc=%s fam=%u size=%d\n", sc, unsigned(fam), size);
        return found;
      };
      assert(tagged("clock_default_mqtt", TAG_OPEN_METEO));
      assert(tagged("clock_air_only_mqtt", TAG_CAMS_OPEN_METEO));
      assert(tagged("widget3_mqtt", TAG_CAMS_OPEN_METEO));
      assert(tagged("assistant_snooze_mqtt", TAG_CAMS_OPEN_METEO));
      assert(tagged("ventilation_mqtt", TAG_OPEN_METEO));
      assert(tagged("notice_mqtt", TAG_CAMS_OPEN_METEO));
      cv.sx = cv.sy = 6;  // simplified cards move up to 6 px
      render_scene(cv, "notice_simplified_mqtt", fam, TEXT_NORMAL, NUM_MEDIUM, NUM_FILLED, IND_OFF, true);
      assert(cv.oob == 0 && find_tag(cv, TAG_CAMS_OPEN_METEO));
    }
    // The dot-row pixels of the Clock's particle row are identical with and without credits.
    cv.sx = 0;
    cv.sy = 2;
    for (int size = 0; size < 3; ++size) {
      const auto tier = static_cast<decltype(TEXT_NORMAL)>(size);
      render_scene(cv, "clock_default_ha", fam, tier, NUM_MEDIUM, NUM_FILLED, IND_OFF, true);
      uint8_t low[7][160];
      std::memcpy(low, cv.px[121], sizeof(low));
      render_scene(cv, "clock_default_mqtt", fam, tier, NUM_MEDIUM, NUM_FILLED, IND_OFF, true);
      assert(std::memcmp(low, cv.px[121], sizeof(low)) == 0);
    }
    cv.sx = cv.sy = 0;
    for (const char *sc : {"clock_default_ha", "clock_weather", "ventilation", "notice_user"}) {
      render_scene(cv, sc, fam, TEXT_NORMAL, NUM_MEDIUM, NUM_FILLED, IND_OFF, true);
      assert(!find_tag(cv, TAG_OPEN_METEO) && !find_tag(cv, TAG_CAMS_OPEN_METEO));
    }
    const auto credited = [&](const char *sc) {
      render_scene(cv, sc, fam, TEXT_NORMAL, NUM_MEDIUM, NUM_FILLED, IND_OFF, true);
      for (const auto &text : cv.texts)
        if (text == "CAMS/Open-Meteo") return true;
      return false;
    };
    assert(credited("pm25_detail_mqtt") && !credited("pm25_detail_ha"));
  }

  // 2. Micro-copy regression assertions
  cv.sx = 0; cv.sy = 0;
  auto has_substr = [&](const std::string &needle) {
    for (const auto &t : cv.texts)
      if (t.find(needle) != std::string::npos) return true;
    return false;
  };
  render_scene(cv, "downloads_idle", FONT_INTER, TEXT_NORMAL, NUM_MEDIUM, NUM_FILLED, IND_OFF, true);
  assert(!has_substr("Idle (0 active)"));
  assert(has_substr("No downloads"));

  render_scene(cv, "network", FONT_PLEX_MONO, TEXT_NORMAL, NUM_MEDIUM, NUM_FILLED, IND_OFF, true);
  assert(!has_substr("GW:OK"));
  assert(!has_substr("L0.07"));
  assert(has_substr("Load 0.07"));
  assert(has_substr("LAN traffic"));

  render_scene(cv, "ventilation", FONT_ATKINSON, TEXT_NORMAL, NUM_MEDIUM, NUM_FILLED, IND_OFF, true);
  assert(!has_substr("Out mod PM"));
  assert(has_substr("Outdoor PM2.5"));
  assert(has_substr("Model estimate"));
  render_scene(cv, "ventilation_mqtt", FONT_ATKINSON, TEXT_NORMAL, NUM_MEDIUM, NUM_FILLED, IND_OFF, true);
  assert(has_substr("CAMS model"));

  render_scene(cv, "action_idle", FONT_INTER, TEXT_NORMAL, NUM_MEDIUM, NUM_FILLED, IND_OFF, true);
  assert(has_substr("No active tracking"));
  assert(has_substr("Start from dashboard."));

  // 3. Export native 160x128 PBM frames for comparison sheet generation
  if (!out_dir.empty()) {
    for (const auto &sc : credit_scenes) {
      cv.sx = cv.sy = 0;
      render_scene(cv, sc, FONT_INTER, TEXT_NORMAL, NUM_MEDIUM, NUM_FILLED, IND_AUTO, true);
      cv.save_pbm(out_dir + "/credit_" + sc + ".pgm");
    }
    cv.sx = 0; cv.sy = 0;
    const uint8_t fams[] = {FONT_LEGACY, FONT_INTER, FONT_ATKINSON, FONT_PLEX_MONO};
    const char *fnames[] = {"original", "inter", "atkinson", "plex"};
    for (size_t fi = 0; fi < 4; ++fi) {
      for (const auto &sc : scenes) {
        render_scene(cv, sc, fams[fi], TEXT_NORMAL, fi == 2 ? NUM_BOLD : NUM_MEDIUM, NUM_FILLED, IND_AUTO, false);
        cv.save_pbm(out_dir + "/" + sc + "_" + fnames[fi] + "_normal.pgm");
      }
      // Large text preset comparison on CO2 & Network
      render_scene(cv, "co2_1488", fams[fi], TEXT_LARGE, NUM_BOLD, NUM_FILLED, IND_NUMERIC, false);
      cv.save_pbm(out_dir + "/co2_1488_" + fnames[fi] + "_large.pgm");
      render_scene(cv, "clock_weather", fams[fi], TEXT_NORMAL, NUM_MEDIUM, NUM_FILLED, IND_OFF, true);
      cv.save_pbm(out_dir + "/clock_weather_" + fnames[fi] + "_24h.pgm");
    }
  }
  std::printf("ALL_CPP_CHECKS_PASSED\n");
  return 0;
}
"""


def _build_comparison_sheets(pgm_dir: Path, out_dir: Path) -> None:
    """Assemble native 160x128 and 2x nearest-neighbor comparison sheets (Normal + Dimmed)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    families = [("original", "Original/Proxy"), ("inter", "Inter (Modern)"),
                ("atkinson", "Atkinson (High Read.)"), ("plex", "IBM Plex Mono (Tech)")]
    groups = {
        "sheet_clocks_and_sensors": [
            "clock_weather", "clock_classic", "clock_minimal", "clock_air",
            "co2_1488", "temp_258", "pm25_modern",
        ],
        "sheet_intel_and_infra": [
            "forecast", "assistant", "outlook", "ventilation", "action_idle",
            "downloads_idle", "nas_standby", "backup_wait", "network", "notification", "sysinfo",
        ],
    }

    fg_normal = (237, 246, 240)
    fg_dim = (88, 102, 95)
    bg = (10, 15, 13)
    pad = 8
    header_h = 20

    def colorize(pgm_path: Path, fg: tuple[int, int, int]) -> Image.Image:
        src = Image.open(pgm_path).convert("L")
        rgb = Image.new("RGB", src.size, bg)
        sp = src.load()
        rp = rgb.load()
        for y in range(src.height):
            for x in range(src.width):
                if sp[x, y] > 127:
                    rp[x, y] = fg
        return rgb

    for sheet_name, scene_list in groups.items():
        cols = len(families)
        rows = len(scene_list)
        w = pad + cols * (160 + pad)
        h = header_h + pad + rows * (128 + pad)
        sheet = Image.new("RGB", (w, h), (22, 26, 24))
        draw = ImageDraw.Draw(sheet)
        for ci, (_, label) in enumerate(families):
            draw.text((pad + ci * (160 + pad) + 4, 4), label, fill=(220, 230, 224))
        for ri, sc in enumerate(scene_list):
            for ci, (fkey, _) in enumerate(families):
                pgm = pgm_dir / f"{sc}_{fkey}_normal.pgm"
                if pgm.is_file():
                    tile = colorize(pgm, fg_normal)
                    sheet.paste(tile, (pad + ci * (160 + pad), header_h + pad + ri * (128 + pad)))
        sheet.save(out_dir / f"{sheet_name}_1x.png")
        sheet.resize((w * 2, h * 2), Image.Resampling.NEAREST).save(out_dir / f"{sheet_name}_2x.png")

    # Dimmed & Large & 24h comparison strip
    strip_rows = [
        ("co2_1488", "normal", fg_dim, "CO2 1488 (Dimmed 25%)"),
        ("co2_1488", "large", fg_normal, "CO2 1488 (Large Bold)"),
        ("clock_weather", "24h", fg_normal, "Weather Clock 24h"),
    ]
    w = pad + len(families) * (160 + pad)
    h = header_h + pad + len(strip_rows) * (128 + pad)
    strip = Image.new("RGB", (w, h), (22, 26, 24))
    draw = ImageDraw.Draw(strip)
    for ci, (_, label) in enumerate(families):
        draw.text((pad + ci * (160 + pad) + 4, 4), label, fill=(220, 230, 224))
    for ri, (sc, variant, fg, _) in enumerate(strip_rows):
        for ci, (fkey, _) in enumerate(families):
            pgm = pgm_dir / f"{sc}_{fkey}_{variant}.pgm"
            if pgm.is_file():
                strip.paste(colorize(pgm, fg), (pad + ci * (160 + pad), header_h + pad + ri * (128 + pad)))
    strip.save(out_dir / "sheet_dimmed_large_24h_1x.png")
    strip.resize((w * 2, h * 2), Image.Resampling.NEAREST).save(out_dir / "sheet_dimmed_large_24h_2x.png")


def test_cpp_appearance_schema_and_oled_bounds(tmp_path: Path):
    gpp = _find_gpp()
    src = tmp_path / "harness.cpp"
    exe = tmp_path / ("harness.exe" if os.name == "nt" else "harness")
    pgm_dir = tmp_path / "pgms"
    pgm_dir.mkdir()
    # Provide lightweight esphome/components/... forwarding headers for host g++
    inc_root = tmp_path / "inc"
    for comp_name in ("cgdn1_display", "cgdn1_advisor"):
        dst = inc_root / "esphome" / "components" / comp_name
        dst.mkdir(parents=True, exist_ok=True)
        for hdr in (COMPONENTS / comp_name).glob("*.h"):
            (dst / hdr.name).write_text(f'#include "{hdr.as_posix()}"\n', encoding="utf-8")

    src.write_text(CPP_HARNESS, encoding="utf-8")

    comp = subprocess.run(
        [gpp, "-std=c++17", "-O2", f"-I{inc_root}", f"-I{COMPONENTS}", f"-I{REPO}", str(src), "-o", str(exe)],
        capture_output=True,
        text=True,
    )
    assert comp.returncode == 0, f"Compile failed:\n{comp.stderr}"

    run = subprocess.run([str(exe), str(pgm_dir)], capture_output=True, text=True)
    assert run.returncode == 0, f"Harness failed:\n{run.stderr}\n{run.stdout}"
    assert "ALL_CPP_CHECKS_PASSED" in run.stdout

    # Verify Python rollback projection of IUx06 -> IUx05 -> IUx04
    v6_hex = next(line.split("=", 1)[1].strip() for line in run.stdout.splitlines() if line.startswith("V6_HEX="))
    assert len(v6_hex) == 160
    assert dset.validate_blob(v6_hex) == v6_hex
    v5_hex = dset.rollback_projection(v6_hex, dset.V5_VERSION)
    assert len(v5_hex) == 140
    assert bytes.fromhex(v5_hex)[:3] == b"IU\x05"
    v4_hex = dset.rollback_projection(v6_hex, dset.V4_VERSION)
    assert len(v4_hex) == 124
    assert bytes.fromhex(v4_hex)[:3] == b"IU\x04"

    # Optionally emit persistent comparison sheets if CGDN1_V051_COMPARE_DIR is set
    out_env = os.environ.get("CGDN1_V051_COMPARE_DIR")
    if out_env:
        _build_comparison_sheets(pgm_dir, Path(out_env))


def test_mqtt_appearance_payload_budget():
    """Verify worst-case serialized UTF-8 MQTT appearance receipts stay well below 512 B."""
    for op in ("read_appearance", "appearance"):
        for status in ("applied", "blocked", "replayed_or_busy"):
            receipt = {
                "v": 1,
                "ts": 1999999999,
                "id": "f" * 32,
                "op": op,
                "status": status,
                "storage": "pending",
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
            }
            raw = json.dumps(receipt, separators=(",", ":")).encode("utf-8")
            assert len(raw) <= 512, f"{op}/{status} receipt too large: {len(raw)} B"
            assert len(raw) <= 340, f"Expected generous headroom, got {len(raw)} B"

    # Also verify command payload size
    cmd = {
        "v": 1,
        "id": "a" * 32,
        "ts": 1999999999,
        "ttl": 20,
        "op": "appearance",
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
    }
    raw_cmd = json.dumps(cmd, separators=(",", ":")).encode("utf-8")
    assert len(raw_cmd) <= 320


def test_custom_font_generator_cli(tmp_path: Path):
    """Verify custom build-time font package generation & invalid-input rejection."""
    out_dir = tmp_path / "pkg"
    ttf = REPO / "assets/fonts/ibm_plex_mono/IBMPlexMono-Medium.ttf"
    res = subprocess.run(
        [
            sys.executable,
            str(TOOLS / "cgdn1_font_gen.py"),
            "custom",
            "--ttf",
            str(ttf),
            "--name",
            "Test Custom Mono",
            "--role",
            "body_normal",
            "--size",
            "12",
            "--subset",
            "text",
            "--license",
            "OFL-1.1",
            "--out",
            str(out_dir),
        ],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stderr
    manifest = json.loads((out_dir / "test_custom_mono_manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == "cgdn1-custom-font-v1"
    assert manifest["glyph_count"] == 101
    assert manifest["missing_chars"] == []
    assert manifest["flash_bytes"] > 1000
    assert (out_dir / "test_custom_mono.h").is_file()
    assert (out_dir / "test_custom_mono_preview_160x128.png").is_file()

    # Reject invalid file extension / magic bytes
    bad = tmp_path / "fake.txt"
    bad.write_text("not a font", encoding="utf-8")
    res_bad = subprocess.run(
        [
            sys.executable,
            str(TOOLS / "cgdn1_font_gen.py"),
            "custom",
            "--ttf",
            str(bad),
            "--name",
            "Bad",
            "--out",
            str(tmp_path / "bad_out"),
        ],
        capture_output=True,
        text=True,
    )
    assert res_bad.returncode != 0
