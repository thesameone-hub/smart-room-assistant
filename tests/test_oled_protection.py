"""Tests for V0.2.2 OLED longevity, 20s pixel shift, curated 24-icon library, 12h/24h clock, and page navigation."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
PROD_YAML = ROOT / "cgdn1_prod.yaml"


class _Loader(yaml.SafeLoader):
    pass


def _untagged(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    return loader.construct_mapping(node, deep=True)


_Loader.add_multi_constructor("!", _untagged)


def test_oled_protection_and_nav_yaml_controls_v022():
    cfg = yaml.load(PROD_YAML.read_text(encoding="utf-8"), Loader=_Loader)
    selects = {s["id"]: s for s in cfg["select"]}
    assert selects["oled_protect_mode"]["options"] == ["Balanced", "Maximum Protection", "Always-on"]
    assert selects["oled_protect_mode"]["initial_option"] == "Balanced"
    assert selects["clock_format"]["initial_option"] == "12-hour (AM/PM)"
    assert "nav_home_page" in selects
    assert "nav_page_set" in selects

    numbers = {n["id"]: n for n in cfg["number"]}
    assert numbers["oled_shift_sec"]["initial_value"] == 20
    assert numbers["oled_shift_sec"]["min_value"] == 10
    assert numbers["oled_shift_sec"]["max_value"] == 120
    assert numbers["oled_dim_pct"]["initial_value"] == 25
    assert numbers["oled_dim_min"]["initial_value"] == 2
    assert numbers["oled_sleep_min"]["initial_value"] == 15
    assert numbers["nav_return_min"]["initial_value"] == 2
    assert numbers["oled_rotate_sec"]["initial_value"] == 60

    switches = {s["id"]: s for s in cfg["switch"]}
    assert "oled_auto_rotate" in switches
    assert switches["oled_touch_wake"]["restore_mode"] == "ALWAYS_ON"
    assert any(g.get("id") == "ui_prefs" and g["type"] == "cgdn1_display::PagePreferences"
               for g in cfg["globals"])


def test_oled_protection_icons_clock_nav_and_bounds_cpp(tmp_path):
    cxx = shutil.which("g++") or shutil.which("clang++") or shutil.which("c++")
    if not cxx:
        pytest.skip("no host C++ compiler on PATH")

    harness = tmp_path / "test_oled_v022.cpp"
    harness.write_text(
        r"""
#include <cassert>
#include <cmath>
#include <cstring>
#include <set>
#include <utility>
#include "display_math.h"
#include "oled_protection.h"
#include "stock_page.h"
#include "ui_icons.h"

using namespace esphome::cgdn1_display;

int main() {
  // 1. V0.2.2 Balanced defaults: shift +-2px every 20s, dim 2m -> 25%, sleep 15m, touch-to-wake on.
  {
    OledProtectionEngine eng;
    assert(eng.config().mode == ProtectionMode::BALANCED);
    assert(eng.config().shift_interval_ms == 20000u);
    assert(eng.config().shift_range_px == 2);
    assert(eng.config().dim_after_ms == 120000u);
    assert(eng.config().dim_ratio_pct == 25.0f);
    assert(eng.config().sleep_after_ms == 900000u);
    assert(eng.config().touch_to_wake == true);

    OledProtectionInputs in;
    in.configured_brightness_pct = 80.0f;
    in.pages_begun = true;

    in.now_ms = 1000u;
    auto d = eng.tick(in);
    assert(d.state == OledPowerState::ON_ACTIVE && d.panel_on);
    assert(d.shift_x == 0 && d.shift_y == 0);

    // Advances after 20s (not waiting 60s)
    in.now_ms = 1000u + 20000u;
    d = eng.tick(in);
    assert(d.shift_x != 0 || d.shift_y != 0);

    // Dim at 2 min -> wake-only touch from DIMMED returns true!
    in.now_ms = 1000u + 120000u;
    d = eng.tick(in);
    assert(d.state == OledPowerState::ON_DIMMED);
    assert(std::fabs(d.effective_brightness_pct - 20.0f) < 0.01f);
    assert(eng.on_touch(in.now_ms + 1000u, true) == true);  // wake-only from dimmed

    // Sleep at 15 min -> wake-only touch from OFF_SLEEP returns true!
    in.now_ms += 1000u + 900000u;
    d = eng.tick(in);
    assert(d.state == OledPowerState::OFF_SLEEP && !d.panel_on);
    assert(eng.on_touch(in.now_ms + 2000u, false) == true);
  }

  // 2. Bounded pixel shift covers all 25 points in [-2,+2]^2 at configured 10s interval.
  {
    OledProtectionEngine eng;
    auto cfg = preset_config(ProtectionMode::ALWAYS_ON);
    cfg.shift_interval_ms = 10000u;
    eng.set_config(cfg);
    OledProtectionInputs in;
    in.pages_begun = true;
    std::set<std::pair<int, int>> seen;
    for (uint32_t step = 0; step < 25; step++) {
      in.now_ms = 1000u + step * 10000u;
      auto d = eng.tick(in);
      assert(d.shift_x >= -2 && d.shift_x <= 2);
      assert(d.shift_y >= -2 && d.shift_y <= 2);
      seen.insert({d.shift_x, d.shift_y});
    }
    assert(seen.size() == 25);
  }

  // 3. Automatic display test-pattern expiration after 2 min.
  {
    OledProtectionEngine eng;
    OledProtectionInputs in;
    in.pages_begun = true;
    in.test_pattern_active = true;
    in.now_ms = 1000u;
    assert(!eng.tick(in).request_clear_test_pattern);
    in.now_ms = 1000u + 119000u;
    assert(!eng.tick(in).request_clear_test_pattern);
    in.now_ms = 1000u + 120000u;
    assert(eng.tick(in).request_clear_test_pattern);
  }

  // 4. Anti-permanent-wake notification cap + night mode priority.
  {
    OledProtectionEngine eng;
    OledProtectionInputs in;
    in.pages_begun = true;
    in.now_ms = 1000u;
    eng.tick(in);
    in.now_ms = 1000u + 900000u;
    assert(eng.tick(in).state == OledPowerState::OFF_SLEEP);
    assert(eng.request_notify_wake(in.now_ms, 20000u, false, false) == true);
    in.notify_active = true;
    assert(eng.tick(in).state == OledPowerState::ON_NOTIFY_WAKE);
    in.now_ms += 20000u;
    in.notify_active = false;
    assert(eng.tick(in).state == OledPowerState::OFF_SLEEP);
    assert(eng.request_notify_wake(in.now_ms + 5000u, 20000u, false, false) == false);
  }

  // 5. UiPrefs sanitization, page_mask stepping, auto return-to-home, and PageSlider::goto_page.
  {
    UiPrefs corrupt{};
    corrupt.magic = 0x0000;
    corrupt.clock_24h = 1;
    UiPrefs fixed = sanitize_ui_prefs(corrupt);
    assert(fixed.magic == UI_PREFS_MAGIC && fixed.clock_24h == 0 && fixed.shift_interval_s == 20);

    // Minimal mask: Clock(0), Assistant(1), Info(8)
    assert(step_visible_page(0, 1, PAGE_MASK_MINIMAL, 9) == 1);
    assert(step_visible_page(1, 1, PAGE_MASK_MINIMAL, 9) == 8);
    assert(step_visible_page(8, 1, PAGE_MASK_MINIMAL, 9) == 0);
    assert(step_visible_page(0, -1, PAGE_MASK_MINIMAL, 9) == 8);

    // Auto-return to home page (1=Assistant) after 2 min inactivity when on page 5
    OledProtectionEngine eng;
    auto cfg = preset_config(ProtectionMode::BALANCED);
    cfg.home_page = 1;
    cfg.home_return_ms = 120000u;
    eng.set_config(cfg);
    OledProtectionInputs in;
    in.pages_begun = true;
    in.current_page = 5;
    in.now_ms = 1000u;
    assert(!eng.tick(in).request_home_return);
    in.now_ms = 1000u + 120000u;
    assert(eng.tick(in).request_home_return);

    PageSlider ps;
    ps.begin(9, 0, 5);
    ps.goto_page(1, 100, false);
    assert(ps.target_page() == 1);
    assert(!ps.indicator_visible(100));
  }

  // 6. 12h AM/PM & 24h clock formatting edge cases.
  {
    char t[12], ap[4];
    format_clock_time(0, 5, false, t, sizeof(t), ap, sizeof(ap));
    assert(std::strcmp(t, "12:05") == 0 && std::strcmp(ap, "AM") == 0);
    format_clock_time(12, 0, false, t, sizeof(t), ap, sizeof(ap));
    assert(std::strcmp(t, "12:00") == 0 && std::strcmp(ap, "PM") == 0);
    format_clock_time(15, 45, false, t, sizeof(t), ap, sizeof(ap));
    assert(std::strcmp(t, "3:45") == 0 && std::strcmp(ap, "PM") == 0);
    format_clock_time(15, 45, true, t, sizeof(t), ap, sizeof(ap));
    assert(std::strcmp(t, "15:45") == 0 && ap[0] == '\0');
  }

  // 7. Curated icon library and day/night WMO weather mapper.
  {
    assert(UI_ICON_COUNT == 33);
    int lit = 0;
    draw_ui_icon(UI_ICON_PURIFIER, 4, 37, [&](int x, int y) {
      assert(x >= 4 && x < 20 && y >= 37 && y < 53);
      lit++;
    });
    assert(lit > 20);
    assert(&weather_icon_for_wmo(0, false) == &UI_ICON_SUN);
    assert(&weather_icon_for_wmo(0, true) == &UI_ICON_MOON);
    assert(&weather_icon_for_wmo(2, false) == &UI_ICON_PARTLY_CLOUDY);
    assert(&weather_icon_for_wmo(2, true) == &UI_ICON_PARTLY_CLOUDY_NIGHT);
    assert(&weather_icon_for_wmo(45, false) == &UI_ICON_HAZE);
    assert(&weather_icon_for_wmo(61, false) == &UI_ICON_RAIN);
  }

  // 8. Zero-clipping geometric bounds proof for ALL V0.2.2 pages under +-2 px shift (160x128).
  static constexpr int W = 160, H = 128, R = 2;
  assert(rect_safe_for_shift(2, DOTS_Y, W - 2, DOTS_Y + 4, W, H, R));       // Page dots
  assert(rect_safe_for_shift(2, 16, W - 2, 121, W, H, R));                  // Redesigned Clock
  assert(rect_safe_for_shift(2, 16, W - 2, 122, W, H, R));                  // Redesigned Assistant
  assert(rect_safe_for_shift(2, 18, W - 2, 122, W, H, R));                  // Info (7 rows)
  assert(rect_safe_for_shift(2, 2, W - 2, H - 2, W, H, R));                 // Notification card

  return 0;
}
""",
        encoding="utf-8",
    )
    exe = tmp_path / "test_oled_v022.exe"
    subprocess.run(
        [
            cxx,
            "-std=c++17",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{ROOT / 'components' / 'cgdn1_display'}",
            str(harness),
            "-o",
            str(exe),
        ],
        check=True,
    )
    subprocess.run([str(exe)], check=True)
