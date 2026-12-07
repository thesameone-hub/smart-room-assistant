"""Regression tests for 12-hour clock native typography, area-averaged fallback, and oled-fonts.js budget."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
DASH = ROOT / "integrations" / "dashboard"


def _compile_and_run(tmp_path: Path, name: str, source: str) -> subprocess.CompletedProcess[str]:
    cxx = shutil.which("g++") or shutil.which("clang++")
    assert cxx, "host C++ compiler required"
    cpp = tmp_path / f"{name}.cpp"
    exe = tmp_path / f"{name}.exe"
    cpp.write_text(source, encoding="utf-8")
    build = subprocess.run(
        [
            cxx,
            "-std=c++20",
            "-O2",
            f"-I{ROOT}",
            f"-I{ROOT / 'components' / 'cgdn1_display'}",
            str(cpp),
            "-o",
            str(exe),
        ],
        capture_output=True,
        text=True,
    )
    assert build.returncode == 0, f"compile failed:\n{build.stderr}"
    return subprocess.run([str(exe)], capture_output=True, text=True)


CLOCK_12H_HARNESS = r'''
#include <algorithm>
#include <array>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <iostream>
#include <string>
#include <vector>

#include "components/cgdn1_display/appearance.h"
#include "components/cgdn1_display/oled_protection.h"
#include "components/cgdn1_display/ui_fonts.h"
#include "components/cgdn1_display/ui_layout.h"
#include "components/cgdn1_display/weather_clock.h"

using namespace esphome::cgdn1_display;

const UiBitmapFont *pick_clock_font(uint8_t family, bool clock_24h, uint8_t size, uint8_t weight) {
#ifdef CGDN1_HAS_CLOCK_12H_FONTS
  return select_clock_font(family, clock_24h, size, weight);
#else
  (void)clock_24h;
  return select_bitmap_font(family, ROLE_HERO, size, weight);
#endif
}

static const char *family_name(uint8_t f) {
  switch (f) {
    case FONT_INTER: return "Inter";
    case FONT_ATKINSON: return "Atkinson";
    case FONT_PLEX_MONO: return "PlexMono";
    default: return "Other";
  }
}

int main() {
  int scale_failures = 0;
  int fidelity_failures = 0;
  int bounds_failures = 0;
  int overlap_failures = 0;
  std::string first_scale_err;
  std::string first_fidelity_err;
  std::string first_bounds_err;

  // 1. Exhaustive sweep: all 1,440 minutes x 3 families x 2 weights x 2 body sizes x 4 styles x 12h/24h x filled/outlined.
  const uint8_t families[] = {FONT_INTER, FONT_ATKINSON, FONT_PLEX_MONO};
  const uint8_t weights[] = {NUM_MEDIUM, NUM_BOLD};
  const uint8_t body_sizes[] = {TEXT_COMPACT, TEXT_NORMAL};
  const uint8_t styles[] = {WEATHER_CLOCK, CLASSIC_CLOCK, MINIMAL_CLOCK, AIR_CLOCK};

  // Pre-render isolated 100% reference bitmaps for each (family, clock_24h, weight, outlined, glyph char).
  // Compare every rendered glyph in the clock time string pixel-for-pixel against its unscaled reference.
  for (uint8_t family : families) {
    for (uint8_t weight : weights) {
      for (uint8_t size : body_sizes) {
        const auto *body_p = select_bitmap_font(family, ROLE_BODY, size);
        assert(body_p != nullptr);
        const auto &body = *body_p;
        const auto measure = [&](const std::string &s) { return measure_bitmap_text(body, s); };
        const auto period_ink = [&](const char *s) { return bitmap_text_ink_x(body, s); };

        for (bool clock_24h : {false, true}) {
          const auto *hero_p = pick_clock_font(family, clock_24h, size, weight);
          assert(hero_p != nullptr && hero_p->bpp == 4u);
          const auto &hero = *hero_p;
          const auto hero_ink = [&](const char *s) { return bitmap_text_ink_x(hero, s); };

          // Reference pixel map for every time character at native 100% scale (filled and outlined).
          for (bool outlined : {false, true}) {
            std::array<std::array<uint8_t, 64 * 64>, 128> ref_glyph{};
            for (char ch : std::string("0123456789:")) {
              std::string s(1, ch);
              auto &buf = ref_glyph[static_cast<unsigned char>(ch)];
              buf.fill(0);
              draw_bitmap_text_gray(hero, 8, 8, 0, s, [&](int px, int py, uint8_t lvl) {
                if (px >= 0 && px < 64 && py >= 0 && py < 64)
                  buf[py * 64 + px] = std::max(buf[py * 64 + px], lvl);
              }, 15u, outlined, false, 100);
            }

            for (uint8_t style : styles) {
              PageSettings prefs;
              set_style_defaults(prefs, style);
              prefs.clock_24h = clock_24h ? 1 : 0;

              // Full 1,440-minute sweep for Weather/Minimal, representative sweep for Classic/Air (same time_block).
              const bool full_day = (style == WEATHER_CLOCK || style == MINIMAL_CLOCK);
              for (int hour = 0; hour < 24; ++hour) {
                for (int minute = 0; minute < 60; ++minute) {
                  if (!full_day && (minute != 0 && minute != 17 && minute != 59)) continue;

                  ClockReadings r;
                  r.date = {"Wed, 30 Nov", "30 Nov", "30/11"};
                  r.synced = true;
                  r.hour = hour;
                  r.minute = minute;
                  r.usb = true;
                  r.battery = 100;
                  r.outdoor = 22.0f;
                  r.wmo = 1;
                  r.temperature = 24.5f;
                  r.humidity = 48.0f;
                  r.indoor_pm = 12.0f;
                  r.co2 = 650.0f;
                  r.aqi = 35;

                  std::array<uint8_t, OLED_W * OLED_H> hero_fb{};
                  std::array<uint8_t, OLED_W * OLED_H> period_fb{};
                  int hero_scale = 0;
                  int hero_x = 0, hero_y = 0;
                  std::string hero_text;
                  int hero_left = OLED_W, hero_right = -1, hero_top = OLED_H, hero_bot = -1;
                  int per_left = OLED_W, per_right = -1, per_top = OLED_H, per_bot = -1;

                  draw_clock(
                      prefs, r, measure, period_ink, hero_ink, hero.ascent - body.ascent,
                      [&](int x, int y, bool center, const char *txt) {
                        const bool is_period = (std::string_view(txt) == "AM" || std::string_view(txt) == "PM");
                        draw_bitmap_text_gray(body, x, y, center ? 2 : 0, txt, [&](int px, int py, uint8_t lvl) {
                          if (!lvl) return;
                          if (px < 2 || px >= OLED_W - 2 || py < 2 || py >= OLED_H - 2) {
                            ++bounds_failures;
                            if (first_bounds_err.empty()) {
                              char b[160];
                              std::snprintf(b, sizeof(b), "body OOB (%d,%d) %s %02d:%02d", px, py, family_name(family), hour, minute);
                              first_bounds_err = b;
                            }
                            return;
                          }
                          if (is_period) {
                            period_fb[py * OLED_W + px] = std::max(period_fb[py * OLED_W + px], lvl);
                            per_left = std::min(per_left, px);
                            per_right = std::max(per_right, px);
                            per_top = std::min(per_top, py);
                            per_bot = std::max(per_bot, py);
                          }
                        }, 12u, false, false, 100);
                      },
                      [&](int x, int y, int scale, const char *txt) {
                        hero_scale = scale;
                        hero_x = x;
                        hero_y = y;
                        hero_text = txt;
                        draw_bitmap_text_gray(hero, x, y, 0, txt, [&](int px, int py, uint8_t lvl) {
                          if (!lvl) return;
                          if (px < 2 || px >= OLED_W - 2 || py < 2 || py >= OLED_H - 2) {
                            ++bounds_failures;
                            return;
                          }
                          hero_fb[py * OLED_W + px] = std::max(hero_fb[py * OLED_W + px], lvl);
                          hero_left = std::min(hero_left, px);
                          hero_right = std::max(hero_right, px);
                          hero_top = std::min(hero_top, py);
                          hero_bot = std::max(hero_bot, py);
                        }, 15u, outlined, false, scale);
                      },
                      [&](int, int) {});

                  if (hero_scale != 100) {
                    ++scale_failures;
                    if (first_scale_err.empty()) {
                      char b[200];
                      std::snprintf(b, sizeof(b), "%s w=%u sz=%u %s time=%s scale=%d%% (expected 100%%)",
                                    family_name(family), unsigned(weight), unsigned(size),
                                    clock_24h ? "24h" : "12h", hero_text.c_str(), hero_scale);
                      first_scale_err = b;
                    }
                  }

                  // Check shift-safe bounds: +-2 px everywhere, +-6 px on Minimal clock.
                  const int margin = (style == MINIMAL_CLOCK) ? 8 : 4;
                  if (hero_left < margin || hero_right >= OLED_W - margin ||
                      hero_top < margin || hero_bot >= OLED_H - margin) {
                    ++bounds_failures;
                    if (first_bounds_err.empty()) {
                      char b[200];
                      std::snprintf(b, sizeof(b), "hero bounds [%d..%d]x[%d..%d] violates margin %d (%s %s %s)",
                                    hero_left, hero_right, hero_top, hero_bot, margin,
                                    family_name(family), clock_24h ? "24h" : "12h", hero_text.c_str());
                      first_bounds_err = b;
                    }
                  }
                  if (!clock_24h) {
                    if (per_left < margin || per_right >= OLED_W - margin ||
                        per_top < margin || per_bot >= OLED_H - margin) {
                      ++bounds_failures;
                      if (first_bounds_err.empty()) {
                        char b[200];
                        std::snprintf(b, sizeof(b), "period bounds [%d..%d]x[%d..%d] violates margin %d (%s %s)",
                                      per_left, per_right, per_top, per_bot, margin,
                                      family_name(family), hero_text.c_str());
                        first_bounds_err = b;
                      }
                    }
                    // Gap between hero right ink and AM/PM left ink must be >= 5 blank pixels (per_left - hero_right >= 6).
                    if (per_left - hero_right < 6) {
                      ++overlap_failures;
                    }
                    for (size_t idx = 0; idx < hero_fb.size(); ++idx) {
                      if (hero_fb[idx] && period_fb[idx]) {
                        ++overlap_failures;
                        break;
                      }
                    }
                  }

                  // Bit-exact glyph fidelity: compare entire hero_fb against unscaled 100% glyph-by-glyph render.
                  if (style == WEATHER_CLOCK) {
                    std::array<uint8_t, OLED_W * OLED_H> expected_fb{};
                    int cursor = 0;
                    for (char ch : hero_text) {
                      const UiGlyph *g = find_glyph(hero, static_cast<uint32_t>(static_cast<unsigned char>(ch)));
                      assert(g != nullptr);
                      const auto &ref = ref_glyph[static_cast<unsigned char>(ch)];
                      for (int ry = 0; ry < 64; ++ry) {
                        for (int rx = 0; rx < 64; ++rx) {
                          const uint8_t v = ref[ry * 64 + rx];
                          if (!v) continue;
                          const int dx = hero_x + cursor + (rx - 8);
                          const int dy = hero_y + (ry - 8);
                          if (dx >= 0 && dx < OLED_W && dy >= 0 && dy < OLED_H)
                            expected_fb[dy * OLED_W + dx] = std::max(expected_fb[dy * OLED_W + dx], v);
                        }
                      }
                      cursor += g->x_adv;
                    }
                    int diff_px = 0;
                    int clobbered_aa = 0;
                    for (size_t idx = 0; idx < hero_fb.size(); ++idx) {
                      if (hero_fb[idx] != expected_fb[idx]) {
                        ++diff_px;
                        if (expected_fb[idx] > 0 && expected_fb[idx] < 15 && hero_fb[idx] == 15)
                          ++clobbered_aa;
                      }
                    }
                    if (diff_px > 0) {
                      ++fidelity_failures;
                      if (first_fidelity_err.empty()) {
                        char b[240];
                        std::snprintf(b, sizeof(b),
                                      "%s w=%u sz=%u %s %s time=%s scale=%d%% diff_px=%d clobbered_aa=%d",
                                      family_name(family), unsigned(weight), unsigned(size),
                                      clock_24h ? "24h" : "12h", outlined ? "outlined" : "filled",
                                      hero_text.c_str(), hero_scale, diff_px, clobbered_aa);
                        first_fidelity_err = b;
                      }
                    }
                  }
                }
              }
            }
          }
        }
      }
    }
  }

  // Specific spot diagnostic on reported device config (Inter Med, Normal, 12h, filled, "12:17" and "9:17").
  if (scale_failures || fidelity_failures || bounds_failures || overlap_failures) {
    std::cerr << "CLOCK_12H_REGRESSION_FAILED"
              << " scale_failures=" << scale_failures
              << " fidelity_failures=" << fidelity_failures
              << " bounds_failures=" << bounds_failures
              << " overlap_failures=" << overlap_failures << "\n";
    if (!first_scale_err.empty()) std::cerr << "  first_scale_err: " << first_scale_err << "\n";
    if (!first_fidelity_err.empty()) std::cerr << "  first_fidelity_err: " << first_fidelity_err << "\n";
    if (!first_bounds_err.empty()) std::cerr << "  first_bounds_err: " << first_bounds_err << "\n";
    return 1;
  }

  std::cout << "CLOCK_12H_OK\n";
  return 0;
}
'''

FALLBACK_SCALE_HARNESS = r'''
#include <array>
#include <cassert>
#include <cstdint>
#include <iostream>
#include "components/cgdn1_display/ui_fonts.h"

using namespace esphome::cgdn1_display;

int main() {
  // Synthetic 4-bpp glyph with an anti-aliased 2-column edge (alpha 4 followed by alpha 12)
  // that collides into the same destination column when scaled to 50%.
  // Peak-max produces 12; integer area-averaging produces (4 + 12 + 1) / 2 = 8.
  static const uint8_t bmp[2] = {0x4Cu, 0x2Eu};  // row 0: [4, 12]; row 1: [2, 14]
  static const UiGlyph glyphs[1] = {{'A', 2u, 2u, 0, 0, 2u, 0u, 0u}};
  static const UiBitmapFont synth{"synth", 2u, 2u, 2u, 4u, 1u, glyphs, bmp};

  std::array<uint8_t, 4> out{};
  draw_bitmap_text_gray(synth, 0, 0, 0, "A", [&](int px, int py, uint8_t lvl) {
    if (px >= 0 && px < 2 && py >= 0 && py < 2) out[py * 2 + px] = lvl;
  }, 15u, false, false, 50);

  if (out[0] != 8u || out[2] != 8u) {
    std::cerr << "FALLBACK_AVG_FAILED row0=" << int(out[0]) << " row1=" << int(out[2])
              << " (expected 8, 8; max-merge gives 12, 14)\n";
    return 1;
  }

  // Also test real Inter Hero scaled to 64% (used by >=1h Productivity HH:MM:SS):
  // verify it preserves intermediate AA levels and does not inflate bright solid count above box average.
  const auto *hero = select_bitmap_font(FONT_INTER, ROLE_HERO, TEXT_NORMAL, NUM_MEDIUM);
  assert(hero != nullptr);
  int mid_levels = 0, total_lit = 0;
  draw_bitmap_text_gray(*hero, 80, 36, 2, "01:23:47", [&](int, int, uint8_t lvl) {
    if (lvl > 0) {
      ++total_lit;
      if (lvl < 15) ++mid_levels;
    }
  }, 15u, false, false, 64);
  if (total_lit == 0 || mid_levels * 100 / total_lit < 25) {
    std::cerr << "FALLBACK_REAL_AA_TOO_LOW total=" << total_lit << " mid=" << mid_levels << "\n";
    return 1;
  }

  std::cout << "FALLBACK_OK mid_pct=" << (mid_levels * 100 / total_lit) << "\n";
  return 0;
}
'''


def test_clock_12h_native_scale_and_glyph_fidelity(tmp_path: Path):
    res = _compile_and_run(tmp_path, "clock_12h_regression", CLOCK_12H_HARNESS)
    assert res.returncode == 0, f"12h clock regression failed:\n{res.stderr}\n{res.stdout}"
    assert "CLOCK_12H_OK" in res.stdout


def test_bitmap_fallback_scale_area_averages_aa(tmp_path: Path):
    res = _compile_and_run(tmp_path, "fallback_scale_avg", FALLBACK_SCALE_HARNESS)
    assert res.returncode == 0, f"fallback area-average failed:\n{res.stderr}\n{res.stdout}"
    assert "FALLBACK_OK" in res.stdout


def test_prod_yaml_uses_select_clock_font():
    prod = (ROOT / "cgdn1_prod.yaml").read_text(encoding="utf-8")
    assert "select_clock_font(" in prod, "cgdn1_prod.yaml must select native 12h clock fonts via select_clock_font()"


def test_font_generator_keeps_oled_fonts_js_unchanged(tmp_path: Path):
    """Dashboard served-asset budget has ~4 KB free: clock12 fonts must stay firmware-only."""
    js_path = DASH / "oled-fonts.js"
    js_text = js_path.read_text(encoding="utf-8")
    m = re.search(r"window\.CGDN1_OLED_FONTS\s*=\s*(\{.*\});", js_text, re.DOTALL)
    assert m, "oled-fonts.js must assign window.CGDN1_OLED_FONTS"
    pack = json.loads(m.group(1))
    assert not any("clock12" in k for k in pack), "oled-fonts.js must not include clock12 fonts"
    assert len(pack) == 27, f"expected 27 font sets in oled-fonts.js, found {len(pack)}"

    # Verify cgdn1_font_gen.py marks all clock12 specs as firmware_only and excludes them from JS output.
    gen_src = (TOOLS / "cgdn1_font_gen.py").read_text(encoding="utf-8")
    assert "CLOCK12_CHARS" in gen_src
    assert "firmware_only" in gen_src

    sys.path.insert(0, str(TOOLS))
    try:
        import cgdn1_font_gen as gen  # type: ignore
    except ModuleNotFoundError:
        # Pillow not installed in bare host Python; verify static spec list via AST instead.
        import ast

        tree = ast.parse(gen_src)
        specs_node = None
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id == "BUILTIN_SPECS":
                        specs_node = node.value
        assert specs_node is not None
        ids = []
        fw_only = []
        for elt in specs_node.elts:
            d = {}
            for k, v in zip(elt.keys, elt.values):
                if isinstance(k, ast.Constant) and isinstance(v, ast.Constant):
                    d[k.value] = v.value
            ids.append(d["id"])
            if d.get("firmware_only"):
                fw_only.append(d["id"])
        assert len(fw_only) == 6 and all("clock12" in i for i in fw_only)
        non_fw = [i for i in ids if i not in fw_only]
        assert set(non_fw) == {k for k in pack if not k.startswith("legacy_")}
        return

    js_specs = gen.js_pack_specs()
    assert not any("clock12" in s["id"] for s in js_specs)
    assert {s["id"] for s in js_specs} == {k for k in pack if not k.startswith("legacy_")}
    cpp_out = tmp_path / "ui_font_data.h"
    js_out = tmp_path / "oled-fonts.js"
    assert gen.build_builtin("4", cpp_out=cpp_out, js_out=js_out) == 0
    assert js_out.read_text(encoding="utf-8") == js_text, "font generator must keep oled-fonts.js byte-for-byte unchanged"
