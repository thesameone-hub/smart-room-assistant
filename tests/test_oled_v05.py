"""Host C++ 160x128 OLED visual QA & pixel-shift boundary tests for V0.5 intelligence pages."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import pytest

from test_v030 import ROOT, compile_cpp

DISPLAY = ROOT / "components/cgdn1_display"
ADVISOR = ROOT / "components/cgdn1_advisor"


def test_oled_v05_pages_pixel_shifts_and_previews(tmp_path):
    from PIL import Image, ImageDraw, ImageFont

    fonts = ROOT / "assets/fonts"
    f_info_path = fonts / "RobotoCondensed-700.ttf"
    f_title_path = fonts / "RobotoCondensed-900.ttf"
    if not (f_info_path.exists() and f_title_path.exists()):
        pytest.skip("pinned display fonts unavailable")
    f_info = ImageFont.truetype(str(f_info_path), 14, layout_engine=ImageFont.Layout.BASIC)
    f_title = ImageFont.truetype(str(f_title_path), 18, layout_engine=ImageFont.Layout.BASIC)

    glyphs = [*range(32, 127)]
    w_info = ",".join(str(round(f_info.getlength(chr(c)))) for c in glyphs)
    w_title = ",".join(str(round(f_title.getlength(chr(c)))) for c in glyphs)

    shutil.copytree(DISPLAY, tmp_path / "esphome/components/cgdn1_display")
    shutil.copytree(ADVISOR, tmp_path / "esphome/components/cgdn1_advisor")

    out_txt = compile_cpp(tmp_path, r'''
#include <iostream>
#include <string>
#include <cmath>
#include "esphome/components/cgdn1_display/intelligence_pages.h"
#include "esphome/components/cgdn1_display/assistant_copy.h"
using namespace esphome::cgdn1_display;
using namespace cgdn1_advisor;

static const int W_INFO[95] = {''' + w_info + r'''};
static const int W_TITLE[95] = {''' + w_title + r'''};

static int m_info(const std::string &s) {
  int w = 0;
  for (unsigned char c : s) w += (c >= 32 && c <= 126) ? W_INFO[c - 32] : 7;
  return w;
}
static int m_title(const std::string &s) {
  int w = 0;
  for (unsigned char c : s) w += (c >= 32 && c <= 126) ? W_TITLE[c - 32] : 9;
  return w;
}

static void emit_frame(const std::string &name) { std::cout << "FRAME " << name << "\n"; }
static void emit_end() { std::cout << "END\n"; }

int main() {
  auto printer = [](int x, int y, int align, bool title_font, const char *text) {
    std::cout << "T|" << x << "|" << y << "|" << align << "|" << (title_font ? 1 : 0) << "|" << text << "\n";
  };
  auto plotter = [](int x, int y) {
    std::cout << "P|" << x << "|" << y << "\n";
  };

  auto draw_assistant_case = [&](const char *name, AdviceCode code, OutdoorAir oa, const char *sev, const char *metric) {
    emit_frame(name);
    const auto hdr = layout_two_col("ASSISTANT", sev, 160, 4, 6, m_info);
    printer(hdr.left_x, 16, 0, false, hdr.left.c_str());
    printer(hdr.right_x, 16, 1, false, hdr.right.c_str());
    const auto copy = assistant_copy(code, oa);
    draw_ui_icon(*copy.icon, 4, 37, plotter);
    const int hl_max = 156 - 24;
    const bool big = m_title(copy.headline) <= hl_max;
    const auto hl = fit_text_width(copy.headline, hl_max, big ? m_title : m_info);
    printer(24, 37, 0, big, hl.c_str());
    if (metric[0]) printer(80, 62, 2, false, fit_text_width(metric, 148, m_info).c_str());
    printer(80, 85, 2, false, fit_text_width(copy.detail, 152, m_info).c_str());
    if (std::string_view(sev) != "OK") printer(80, 108, 2, false, "Tap centre: snooze");
    emit_end();
  };

  // 01 & 02: Air Assistant Normal & Advisory
  draw_assistant_case("01_assistant_normal", AdviceCode::ALL_GOOD, OutdoorAir::UNKNOWN, "OK", "CO2 580  PM2.5 11");
  draw_assistant_case("02_assistant_advisory", AdviceCode::CO2_HIGH, OutdoorAir::HIGH_PM, "HIGH", "CO2 1280 ppm");

  // 03: Predictive CO2 warning (Outlook page)
  {
    emit_frame("03_outlook_predictive_co2");
    OutlookView ov;
    ov.enabled = true; ov.ready = true; ov.state = PredictionState::APPROACHING;
    ov.metric = PredMetric::CO2; ov.confidence = TrendConfidence::HIGH;
    ov.dir = TrendDir::RISING; ov.current = 840.0f; ov.target = 1000.0f;
    ov.rate_per_min = 16.5f; ov.eta_low_min = 8; ov.eta_high_min = 12; ov.coverage_pct = 94;
    draw_outlook_page(ov, m_info, m_title, printer, plotter);
    emit_end();
  }

  // 04: Conflicting ventilation conditions
  {
    emit_frame("04_ventilation_conflict");
    VentilationView vv;
    vv.state = VentState::CONFLICT_CO2_OUTDOOR_PM; vv.co2 = 1120.0f; vv.pm25 = 18.0f;
    vv.co2_fresh = vv.pm25_fresh = vv.outdoor_fresh = true;
    vv.outdoor_pm25 = 118.0f; vv.outdoor_aqi = 184; vv.opportunity_in_hours = 3;
    vv.headline = "Tradeoff: CO2 vs out PM";
    vv.guidance = "Short airing or filter; purifier skips CO2";
    draw_ventilation_page(vv, m_info, m_title, printer, plotter);
    emit_end();
  }

  // 05: Favorable ventilation opportunity
  {
    emit_frame("05_ventilation_opportunity");
    VentilationView vv;
    vv.state = VentState::OPPORTUNITY; vv.co2 = 795.0f; vv.pm25 = 9.0f;
    vv.co2_fresh = vv.pm25_fresh = vv.outdoor_fresh = true;
    vv.outdoor_pm25 = 11.0f; vv.outdoor_aqi = 42; vv.temp_delta_c = -3.0f;
    vv.headline = "Ventilation window open";
    vv.guidance = "Outdoor modeled PM lower for refreshing CO2";
    draw_ventilation_page(vv, m_info, m_title, printer, plotter);
    emit_end();
  }

  // 06: Insufficient prediction data
  {
    emit_frame("06_outlook_insufficient");
    OutlookView ov;
    ov.state = PredictionState::INSUFFICIENT_DATA; ov.current = 620.0f; ov.coverage_pct = 25;
    draw_outlook_page(ov, m_info, m_title, printer, plotter);
    emit_end();
  }

  // 07: Active action tracking
  {
    emit_frame("07_action_tracking");
    ActionView av;
    av.active = true; av.type = ActionType::VENTILATION_START;
    av.outcome = ActionOutcome::TRACKING; av.elapsed_s = 420u;
    av.primary_baseline = 1380.0f; av.primary_current = 1140.0f;
    av.primary_rate_per_min = -34.2f; av.pct_change = -17.4f; av.coverage_pct = 100;
    draw_action_page(av, m_info, m_title, printer, plotter);
    emit_end();
  }

  // 08: Target reached action result
  {
    emit_frame("08_action_target_reached");
    ActionView av;
    av.recent_visible = true; av.type = ActionType::VENTILATION_START;
    av.outcome = ActionOutcome::TARGET_REACHED; av.elapsed_s = 900u;
    av.primary_baseline = 1380.0f; av.primary_current = 860.0f;
    av.primary_rate_per_min = -34.6f; av.pct_change = -37.7f; av.coverage_pct = 96;
    draw_action_page(av, m_info, m_title, printer, plotter);
    emit_end();
  }

  // 09: Worsening + simultaneous mixed changes + extreme values
  {
    emit_frame("09_action_worsening_mixed");
    ActionView av;
    av.active = true; av.type = ActionType::VENTILATION_START;
    av.outcome = ActionOutcome::WORSENING; av.elapsed_s = 1200u;
    av.primary_baseline = 9999.0f; av.primary_current = 10500.0f;
    av.pct_change = 5.0f; av.mixed_changes = true; av.coverage_pct = 82;
    draw_action_page(av, m_info, m_title, printer, plotter);
    emit_end();
  }

  // 10: Stale outdoor ventilation context
  {
    emit_frame("10_ventilation_stale");
    VentilationView vv;
    vv.state = VentState::UNAVAILABLE; vv.co2 = 880.0f; vv.pm25 = 16.0f;
    vv.co2_fresh = vv.pm25_fresh = true; vv.outdoor_fresh = false;
    vv.headline = "Outdoor data unavailable";
    vv.guidance = "Outdoor modeled PM2.5 stale or offline";
    draw_ventilation_page(vv, m_info, m_title, printer, plotter);
    emit_end();
  }

  // 11: Large PM2.5 prediction values
  {
    emit_frame("11_outlook_large_pm");
    OutlookView ov;
    ov.state = PredictionState::APPROACHING; ov.metric = PredMetric::PM25;
    ov.confidence = TrendConfidence::MEDIUM; ov.dir = TrendDir::RISING;
    ov.current = 999.0f; ov.target = 1000.0f; ov.rate_per_min = 45.0f;
    ov.eta_low_min = 1; ov.eta_high_min = 4; ov.coverage_pct = 100;
    draw_outlook_page(ov, m_info, m_title, printer, plotter);
    emit_end();
  }
  return 0;
}
''', tmp_path)

    preview_dir = Path(os.getenv(
        "CGDN1_V05_OLED_DIR",
        str(tmp_path / "oled_v05"),
    ))
    preview_dir.mkdir(parents=True, exist_ok=True)

    blocks = [b.strip() for b in out_txt.split("END") if b.strip()]
    assert len(blocks) == 11

    anchors = {0: "lt", 1: "rt", 2: "mt"}
    for block in blocks:
        lines = block.splitlines()
        assert lines[0].startswith("FRAME ")
        name = lines[0].removeprefix("FRAME ").strip()
        for sx in range(-2, 3):
            for sy in range(-2, 3):
                img = Image.new("1", (160, 128))
                draw = ImageDraw.Draw(img)
                for item in lines[1:]:
                    parts = item.split("|")
                    if parts[0] == "P":
                        px, py = int(parts[1]) + sx, int(parts[2]) + sy
                        assert 2 <= px < 158 and 2 <= py < 126, f"{name} pixel OOB ({px},{py}) shift ({sx},{sy})"
                        img.putpixel((px, py), 1)
                    elif parts[0] == "T":
                        tx, ty = int(parts[1]) + sx, int(parts[2]) + sy
                        anchor = anchors[int(parts[3])]
                        font = f_title if int(parts[4]) else f_info
                        txt = parts[5]
                        box = draw.textbbox((tx, ty), txt, font=font, anchor=anchor)
                        assert 2 <= box[0] and box[2] <= 158 and 2 <= box[1] and box[3] <= 126, (
                            f"{name} text OOB {box} '{txt}' shift ({sx},{sy})"
                        )
                        draw.text((tx, ty), txt, font=font, anchor=anchor, fill=1)
                if sx == 0 and sy == 0:
                    img.save(preview_dir / f"{name}.png")
