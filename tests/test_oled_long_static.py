"""Host tests for three-tier long-running OLED static protection, interruption resume, layouts, and exposure."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tools import oled_exposure as ox


def _compile_and_run(tmp_path: Path, name: str, source: str) -> str:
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
            "-Wall",
            "-Wextra",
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
    run = subprocess.run([str(exe)], capture_output=True, text=True)
    assert run.returncode == 0, f"run failed:\n{run.stderr}\n{run.stdout}"
    return run.stdout


ENGINE_HARNESS = r'''
#include <cassert>
#include <cmath>
#include <cstdint>
#include <iostream>
#include <string>
#include <vector>

#include "components/cgdn1_display/notify_layout.h"
#include "components/cgdn1_display/oled_protection.h"
#include "components/cgdn1_display/productivity.h"
#include "components/cgdn1_display/shift_slack.h"
#include "components/cgdn1_display/ui_fonts.h"
#include "components/cgdn1_display/ui_layout.h"

using namespace esphome::cgdn1_display;

int main() {
  // 1. Digit-agnostic structural hash: changing numeric digits keeps key identical; new title/id differs.
  {
    const uint32_t k1 = static_content_hash(1u, 1u, "laundry\x1fLaundry\x1fDryer 42% done");
    const uint32_t k2 = static_content_hash(1u, 1u, "laundry\x1fLaundry\x1fDryer 43% done");
    const uint32_t k3 = static_content_hash(1u, 1u, "other\x1fLaundry\x1fDryer 43% done");
    const uint32_t k4 = static_content_hash(2u, 0x0300u, "Deep Work");
    assert(k1 != 0u && k1 == k2 && k1 != k3 && k1 != k4);
  }

  // 2. Three-tier escalation timeline (>5m / >15m / >30m), cadence, adaptive slack, and monotonic caps.
  {
    OledProtectionEngine eng;
    auto cfg = preset_config(ProtectionMode::ALWAYS_ON);
    cfg.dim_after_ms = 0u;  // isolate hardware tier caps on active panel first
    cfg.shift_adaptive_max_px = MAX_ADAPTIVE_SHIFT_PX;
    eng.set_config(cfg);

    const uint32_t focus_key = static_content_hash(2u, 0x0300u, "Focus");
    OledProtectionInputs in{};
    in.configured_brightness_pct = 100.0f;
    in.pages_begun = true;
    in.shift_slack_px = 2;
    in.enhanced_shift_slack_px = PRODUCTIVITY_NORMAL_SHIFT_SLACK_PX;
    in.simplified_shift_slack_px = PRODUCTIVITY_SIMPLIFIED_SHIFT_SLACK_PX;
    in.static_content_key = focus_key;
    in.long_static_eligible = true;

    in.now_ms = 1000u;
    auto d = eng.tick(in);
    assert(d.static_tier == StaticProtectionTier::NONE && !d.simplified_layout);
    assert(d.shift_range == 2 && std::fabs(d.effective_brightness_pct - 100.0f) < 0.01f);

    // 4m59s: still NONE
    in.now_ms = 1000u + 299000u;
    d = eng.tick(in);
    assert(d.static_tier == StaticProtectionTier::NONE && d.shift_range == 2);

    // 5m00s: ENHANCED (cap 85%, shift range 4, cadence <= 15s)
    in.now_ms = 1000u + 300000u;
    d = eng.tick(in);
    assert(d.static_tier == StaticProtectionTier::ENHANCED && !d.simplified_layout);
    assert(d.shift_range == 4);
    assert(std::fabs(d.effective_brightness_pct - 85.0f) < 0.01f);
    const int sx0 = d.shift_x, sy0 = d.shift_y;
    in.now_ms += 15000u;
    d = eng.tick(in);
    assert(d.shift_x != sx0 || d.shift_y != sy0);  // 15 s cadence (faster than 20 s default)

    // 15m00s: REDUCED (cap 60%, shift range 4, cadence <= 12s)
    in.now_ms = 1000u + 900000u;
    d = eng.tick(in);
    assert(d.static_tier == StaticProtectionTier::REDUCED && !d.simplified_layout);
    assert(d.shift_range == 4);
    assert(std::fabs(d.effective_brightness_pct - 60.0f) < 0.01f);
    const int sx1 = d.shift_x, sy1 = d.shift_y;
    in.now_ms += 12000u;
    d = eng.tick(in);
    assert(d.shift_x != sx1 || d.shift_y != sy1);  // 12 s cadence

    // 30m00s: SIMPLIFIED (cap 45%, shift range 6, simplified_layout = true)
    in.now_ms = 1000u + 1800000u;
    d = eng.tick(in);
    assert(d.static_tier == StaticProtectionTier::SIMPLIFIED && d.simplified_layout);
    assert(d.shift_range == 6);
    assert(std::fabs(d.effective_brightness_pct - 45.0f) < 0.01f);

    // Touch glance relief: 15 s of NONE clarity WITHOUT resetting static_on_ms_.
    const uint32_t dwell_before_touch = eng.static_on_ms();
    assert(dwell_before_touch >= 1800000u);
    assert(eng.on_touch(in.now_ms, true) == false);  // not dimmed -> normal touch
    d = eng.tick(in);
    assert(d.static_tier == StaticProtectionTier::NONE && !d.simplified_layout);
    assert(d.shift_range == 2);  // immediately drops back to baseline range on the same tick
    assert(std::fabs(d.effective_brightness_pct - 100.0f) < 0.01f);
    assert(eng.static_on_ms() >= dwell_before_touch);

    in.now_ms += 14000u;
    d = eng.tick(in);
    assert(d.static_tier == StaticProtectionTier::NONE);

    in.now_ms += 1000u;  // 15 s elapsed -> back to SIMPLIFIED immediately
    d = eng.tick(in);
    assert(d.static_tier == StaticProtectionTier::SIMPLIFIED && d.simplified_layout);
    assert(d.shift_range == 6);
  }

  // 3. Required Change #1: Brief interruption (swipe away, urgent alert, back-to-back alerts)
  //    resumes accumulated dwell if same structural key returns within 2 minutes; >2 min resets.
  {
    OledProtectionEngine eng;
    auto cfg = preset_config(ProtectionMode::ALWAYS_ON);
    cfg.dim_after_ms = 0u;
    eng.set_config(cfg);

    const uint32_t k_focus = static_content_hash(2u, 0x0300u, "Study");
    const uint32_t k_urgent = static_content_hash(1u, 2u, "alert1\x1fCO2 High\x1fOpen window");
    const uint32_t k_alert2 = static_content_hash(1u, 0u, "alert2\x1fInfo\x1fBackup done");

    OledProtectionInputs in{};
    in.pages_begun = true;
    in.long_static_eligible = true;
    in.static_content_key = k_focus;
    in.now_ms = 1000u;
    eng.tick(in);

    // Dwell 20 min on Focus -> REDUCED
    in.now_ms += 1200000u;
    auto d = eng.tick(in);
    assert(d.static_tier == StaticProtectionTier::REDUCED);
    assert(eng.static_on_ms() == 1200000u);

    // 3a. Swipe away to non-eligible Clock for 90 s (<= 2 min), then swipe back
    in.long_static_eligible = false;
    in.static_content_key = 0u;
    in.now_ms += 1000u;
    d = eng.tick(in);
    assert(d.static_tier == StaticProtectionTier::NONE);

    in.now_ms += 90000u;  // 90 s on Clock
    eng.tick(in);
    in.long_static_eligible = true;
    in.static_content_key = k_focus;
    d = eng.tick(in);
    assert(d.static_tier == StaticProtectionTier::REDUCED);  // resumed!
    assert(eng.static_on_ms() == 1200000u);

    // 3b. Urgent alert overlay for 30 s, then back-to-back second alert for 20 s, then Focus returns (50 s <= 2 min)
    in.static_content_key = k_urgent;
    in.notify_active = true;
    in.now_ms += 1000u;
    d = eng.tick(in);
    assert(d.static_tier == StaticProtectionTier::NONE);  // fresh alert starts at NONE
    in.now_ms += 30000u;
    eng.tick(in);

    in.static_content_key = k_alert2;
    in.now_ms += 20000u;
    eng.tick(in);

    // Focus returns after 50 s total interruption -> resumes 20 min + 1 s dwell!
    in.notify_active = false;
    in.static_content_key = k_focus;
    d = eng.tick(in);
    assert(d.static_tier == StaticProtectionTier::REDUCED);
    assert(eng.static_on_ms() >= 1200000u);

    // 3c. Swipe away for 125 s (> 2 min grace) -> dwell resets to 0
    in.long_static_eligible = false;
    in.static_content_key = 0u;
    in.now_ms += 1000u;
    eng.tick(in);
    in.now_ms += 125000u;
    eng.tick(in);
    in.long_static_eligible = true;
    in.static_content_key = k_focus;
    d = eng.tick(in);
    assert(d.static_tier == StaticProtectionTier::NONE && eng.static_on_ms() == 0u);
  }

  // 4. Panel-off pauses accumulation; <5m resumes; >=5m continuous panel-off resets dwell.
  {
    OledProtectionEngine eng;
    auto cfg = preset_config(ProtectionMode::BALANCED);
    cfg.dim_after_ms = 0u;
    cfg.sleep_after_ms = 0u;
    eng.set_config(cfg);

    const uint32_t k_persist = static_content_hash(1u, 5u, "p1\x1fDoor\x1fGarage open");
    OledProtectionInputs in{};
    in.pages_begun = true;
    in.notify_active = true;
    in.long_static_eligible = true;
    in.static_content_key = k_persist;
    in.now_ms = 1000u;
    eng.tick(in);

    in.now_ms += 1000000u;  // 16m40s -> REDUCED
    assert(eng.tick(in).static_tier == StaticProtectionTier::REDUCED);

    // Night-off for 2 min (< 5 min): paused, not reset, off-time NOT counted
    in.night_dark = true;
    in.now_ms += 1000u;
    assert(!eng.tick(in).panel_on);
    in.now_ms += 120000u;
    in.night_dark = false;
    auto d = eng.tick(in);
    assert(d.panel_on && d.static_tier == StaticProtectionTier::REDUCED);
    assert(eng.static_on_ms() == 1000000u);

    // Night-off for 5 min (>= 5 min): resets dwell even with a single jump tick!
    in.night_dark = true;
    in.now_ms += 1000u;
    assert(!eng.tick(in).panel_on);
    in.now_ms += 300000u;
    in.night_dark = false;
    d = eng.tick(in);
    assert(d.panel_on && d.static_tier == StaticProtectionTier::NONE && eng.static_on_ms() == 0u);
  }

  // 5. Power-management non-bypass + Persistent notification Queue + Focus hold + request_user_action_wake unchanged.
  {
    cgdn1_notify::Queue nq;
    cgdn1_notify::Message pm;
    pm.id = "persist-1";
    pm.title = "Reminder";
    pm.text = "Take medicine";
    pm.persistent = true;
    assert(nq.push(pm));
    assert(nq.active() && nq.current().persistent && nq.current().question());
    assert(nq.current().labels[cgdn1_notify::TAP_LEFT] == "Dismiss");
    assert(nq.current().labels[cgdn1_notify::TAP_RIGHT] == "Snooze 5m");

    esphome::cgdn1_productivity::Engine prod;
    assert(prod.start_timer(0, 1000u, 3600000u, "Laundry"));
    assert(prod.holding());

    OledProtectionEngine eng;  // Balanced: dim 2m (25%), sleep 15m
    OledProtectionInputs in{};
    in.configured_brightness_pct = 80.0f;
    in.pages_begun = true;
    in.notify_active = nq.active();
    in.long_static_eligible = true;
    in.static_content_key = static_content_hash(1u, 5u, "persist-1\x1fReminder\x1fTake medicine");
    in.now_ms = 1000u;
    assert(eng.tick(in).state == OledPowerState::ON_ACTIVE);

    // At 2 min -> ON_DIMMED (20%)
    in.now_ms = 1000u + 120000u;
    auto d = eng.tick(in);
    assert(d.state == OledPowerState::ON_DIMMED);
    assert(std::fabs(d.effective_brightness_pct - 20.0f) < 0.01f);

    // At 6 min -> still ON_DIMMED, static_tier == ENHANCED, brightness NEVER brightens above 20%!
    in.now_ms = 1000u + 360000u;
    d = eng.tick(in);
    assert(d.state == OledPowerState::ON_DIMMED);
    assert(d.static_tier == StaticProtectionTier::ENHANCED);
    assert(d.effective_brightness_pct <= 20.01f);

    // At 15 min -> OFF_SLEEP even with persistent notification & held timer active!
    in.now_ms = 1000u + 900000u;
    d = eng.tick(in);
    assert(d.state == OledPowerState::OFF_SLEEP && !d.panel_on);

    // Timer still advances accurately while panel is asleep.
    prod.tick(in.now_ms, 0, [](auto, auto, auto, auto, auto) {});
    assert(prod.timers[0].elapsed == 900000u);

    // request_user_action_wake still works and stays capped at 15 s without resetting inactivity sleep clock.
    assert(eng.request_user_action_wake(in.now_ms, 60000u, false) == true);
    in.notify_active = false;
    assert(eng.tick(in).state == OledPowerState::ON_NOTIFY_WAKE);
    in.now_ms += 15000u;
    assert(eng.tick(in).state == OledPowerState::OFF_SLEEP);

    // Hardware cap monotonicity at high dim_ratio (60%) and ultra-low configured brightness (3%):
    OledProtectionEngine eng2;
    auto cfg2 = preset_config(ProtectionMode::ALWAYS_ON);
    cfg2.dim_after_ms = 60000u;
    cfg2.dim_ratio_pct = 60.0f;
    eng2.set_config(cfg2);
    OledProtectionInputs in2{};
    in2.configured_brightness_pct = 100.0f;
    in2.pages_begun = true;
    in2.long_static_eligible = true;
    in2.static_content_key = 42u;
    in2.now_ms = 1000u;
    eng2.tick(in2);
    in2.now_ms += 1800000u;
    auto d2 = eng2.tick(in2);
    assert(d2.state == OledPowerState::ON_DIMMED && d2.static_tier == StaticProtectionTier::SIMPLIFIED);
    assert(std::fabs(d2.effective_brightness_pct - 45.0f) < 0.01f);  // capped down from 60% to 45%

    in2.configured_brightness_pct = 3.0f;
    in2.now_ms += 1000u;
    d2 = eng2.tick(in2);
    assert(d2.effective_brightness_pct <= 3.01f);  // never brightens above configured 3%!
  }

  // 6. Luminance hierarchy: dimmed boost suppressed at REDUCED/SIMPLIFIED; Panel A/Binary stays 15.
  {
    const auto l_dim_none = resolve_static_luminance(PROFILE_MODERN, false, true, StaticProtectionTier::NONE, false);
    const auto l_dim_red = resolve_static_luminance(PROFILE_MODERN, false, true, StaticProtectionTier::REDUCED, false);
    const auto l_act_red = resolve_static_luminance(PROFILE_MODERN, false, false, StaticProtectionTier::REDUCED, false);
    assert(l_dim_none.secondary == 14u);
    assert(l_dim_red.primary == l_act_red.primary && l_dim_red.secondary == l_act_red.secondary);
    assert(l_dim_red.secondary < l_dim_none.secondary);

    const auto l_bin = resolve_static_luminance(PROFILE_MODERN, true, false, StaticProtectionTier::SIMPLIFIED, true);
    assert(l_bin.primary == 15u && l_bin.label == 15u);

    const auto l_nsimp = resolve_static_luminance(PROFILE_MODERN, false, false, StaticProtectionTier::SIMPLIFIED, true);
    assert(l_nsimp.primary == 9u && l_nsimp.label == 7u && l_nsimp.divider == 0u);
  }

  // 7. Required Change #2: Simplified notification preserves Dismiss/Snooze & urgent marking, adds no new hints.
  {
    const auto *bm_t = select_bitmap_font(FONT_INTER, ROLE_HEADING, TEXT_NORMAL);
    const auto *bm_b = select_bitmap_font(FONT_INTER, ROLE_BODY, TEXT_NORMAL);
    const auto *bm_s = select_bitmap_font(FONT_INTER, ROLE_BODY, TEXT_COMPACT);
    auto m_t = [&](const std::string &s) { return measure_bitmap_text(*bm_t, s); };
    auto m_b = [&](const std::string &s) { return measure_bitmap_text(*bm_b, s); };
    auto m_s = [&](const std::string &s) { return measure_bitmap_text(*bm_s, s); };
    NotifyFontMetrics fm{bm_t->line_height, bm_t->line_height + 2, bm_b->line_height + 2,
                         bm_s->line_height, bm_s->line_height + 1};
    const auto lum = resolve_static_luminance(PROFILE_MODERN, false, false, StaticProtectionTier::SIMPLIFIED, true);

    // 7a. Persistent urgent notice: keeps Dismiss, Snooze 5m, and "! Title", drops dividers/bar.
    cgdn1_notify::Queue nq;
    cgdn1_notify::Message m;
    m.id = "leak";
    m.title = "Water Sensor";
    m.text = "Check sink valve immediately";
    m.persistent = true;
    m.urgent = true;
    assert(nq.push(m));
    std::vector<std::pair<std::string, uint8_t>> drawn;
    int hlines = 0, rects = 0;
    draw_notification_card(
        nq.current(), 0.0f, lum, true, fm, m_t, m_b, m_s,
        [&](int, int, int, int, const char *txt, uint8_t fg) { drawn.emplace_back(txt, fg); },
        [&](int, int, int, uint8_t) { ++hlines; },
        [&](int, int, int, int, uint8_t) { ++rects; });
    assert(hlines == 0 && rects == 0);
    bool saw_urgent = false, saw_dismiss = false, saw_snooze = false;
    for (const auto &[txt, fg] : drawn) {
      if (txt == "! Water Sensor") { saw_urgent = true; assert(fg >= 8u); }
      if (txt == "Dismiss") { saw_dismiss = true; assert(fg >= 7u); }
      if (txt == "Snooze 5m") { saw_snooze = true; assert(fg >= 7u); }
    }
    assert(saw_urgent && saw_dismiss && saw_snooze);

    // 7b. Plain non-question, non-persistent notice: adds ZERO hint text.
    cgdn1_notify::Message plain;
    plain.title = "Status";
    plain.text = "Backup running";
    drawn.clear();
    draw_notification_card(
        plain, 0.5f, lum, true, fm, m_t, m_b, m_s,
        [&](int, int, int, int, const char *txt, uint8_t fg) { drawn.emplace_back(txt, fg); },
        [&](int, int, int, uint8_t) { ++hlines; },
        [&](int, int, int, int, uint8_t) { ++rects; });
    assert(hlines == 0 && rects == 0);
    assert(drawn.size() == 2u && drawn[0].first == "Status" && drawn[1].first == "Backup running");
  }

  // 8. Shift slack policy checks (Legacy stays 2, normal notify stays 2, simplified allows 6).
  {
    assert(page_shift_slack(PRODUCTIVITY_PAGE, WEATHER_CLOCK, true, false, false, false) == 2);
    assert(page_shift_slack(PRODUCTIVITY_PAGE, WEATHER_CLOCK, true, false, false, true) == 4);
    assert(page_shift_slack(PRODUCTIVITY_PAGE, WEATHER_CLOCK, true, false, true, false) == 6);
    assert(page_shift_slack(PRODUCTIVITY_PAGE, WEATHER_CLOCK, false, false, true, true) == 2);
    assert(page_shift_slack(CLOCK_PAGE, MINIMAL_CLOCK, true, true, false, true) == 2);
    assert(page_shift_slack(CLOCK_PAGE, MINIMAL_CLOCK, true, true, true, false) == 6);
    assert(page_shift_slack(CLOCK_PAGE, MINIMAL_CLOCK, false, true, true, false) == 2);
  }

  std::cout << "ENGINE_LONG_STATIC_OK\n";
  return 0;
}
'''


SLACK_AND_EXPOSURE_HARNESS = r'''
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <iostream>
#include <string>

#include "components/cgdn1_display/notify_layout.h"
#include "components/cgdn1_display/oled_protection.h"
#include "components/cgdn1_display/productivity_page.h"
#include "components/cgdn1_display/shift_slack.h"
#include "components/cgdn1_display/ui_fonts.h"
#include "components/cgdn1_display/ui_layout.h"

using namespace esphome::cgdn1_display;

static int frame_slack(const std::array<uint8_t, OLED_W * OLED_H> &fb) {
  int x0 = OLED_W, y0 = OLED_H, x1 = -1, y1 = -1;
  for (int y = 0; y < OLED_H; ++y) {
    for (int x = 0; x < OLED_W; ++x) {
      if (!fb[y * OLED_W + x]) continue;
      x0 = std::min(x0, x);
      y0 = std::min(y0, y);
      x1 = std::max(x1, x + 1);
      y1 = std::max(y1, y + 1);
    }
  }
  if (x1 < 0) return 6;
  return std::min({x0 - 2, y0 - 2, (OLED_W - 2) - x1, (OLED_H - 2) - y1});
}

static std::array<uint8_t, OLED_W * OLED_H> render_activity(
    uint8_t fam, uint8_t weight, uint8_t size, bool binary_fb, StaticProtectionTier tier, bool long_hours) {
  std::array<uint8_t, OLED_W * OLED_H> fb{};
  auto plot_gray = [&](int x, int y, uint8_t lvl) {
    if (x >= 0 && x < OLED_W && y >= 0 && y < OLED_H)
      fb[y * OLED_W + x] = std::max(fb[y * OLED_W + x], lvl);
  };
  const auto *body = select_bitmap_font(fam, ROLE_BODY, std::min<uint8_t>(size, TEXT_NORMAL));
  const auto *hero = select_bitmap_font(fam, ROLE_HERO, size, weight);
  assert(body && hero);
  const auto lum = resolve_static_luminance(PROFILE_MODERN, binary_fb, false, tier, false);
  const bool simplified = (tier == StaticProtectionTier::SIMPLIFIED);

  esphome::cgdn1_productivity::Engine prod;
  esphome::cgdn1_productivity::FocusSettings fs{};
  fs.work = long_hours ? 7200000u : 1500000u;
  fs.cycles = 12;
  esphome::cgdn1_productivity::copy_text(fs.label, "Deep Focus Project gyjpq");
  assert(prod.start_focus(1000u, fs));
  prod.focus.elapsed = long_hours ? 3661000u : 600000u;

  draw_productivity(
      prod, 1750000000u, "Open window soon gyjpq",
      [&](const std::string &s) { return measure_bitmap_text(*body, s); },
      [&](int x, int y, bool center, const char *txt) {
        draw_bitmap_text_gray(*body, x, y, center ? 2 : 0, txt, plot_gray, lum.secondary, false, binary_fb);
      },
      [&](int x, int y, const char *txt, const char *maximum) {
        const int scale = std::min(100, 14400 / std::max(1, bitmap_text_right_extent(*hero, maximum)));
        draw_bitmap_text_gray(*hero, x, y, 2, txt, plot_gray, lum.primary, false, binary_fb, scale);
      },
      [&](int x, int y, int w) {
        for (int i = 0; i < w; ++i) plot_gray(x + i, y, lum.secondary);
      },
      [](uint32_t, char *out, size_t sz) { std::snprintf(out, sz, "12:00"); },
      simplified);
  return fb;
}

static std::array<uint8_t, OLED_W * OLED_H> render_notify(
    uint8_t fam, uint8_t size, bool binary_fb, StaticProtectionTier tier, bool persistent, bool urgent) {
  std::array<uint8_t, OLED_W * OLED_H> fb{};
  auto plot_gray = [&](int x, int y, uint8_t lvl) {
    if (x >= 0 && x < OLED_W && y >= 0 && y < OLED_H)
      fb[y * OLED_W + x] = std::max(fb[y * OLED_W + x], lvl);
  };
  const auto *bm_t = select_bitmap_font(fam, ROLE_HEADING, size);
  const auto *bm_b = select_bitmap_font(fam, ROLE_BODY, size);
  const auto *bm_s = select_bitmap_font(fam, ROLE_BODY, TEXT_COMPACT);
  assert(bm_t && bm_b && bm_s);
  const auto lum = resolve_static_luminance(PROFILE_MODERN, binary_fb, false, tier, true);
  const bool simplified = (tier == StaticProtectionTier::SIMPLIFIED);

  cgdn1_notify::Queue nq;
  cgdn1_notify::Message m;
  m.id = "persist-test";
  m.title = "Air Quality Alert gyjpq";
  m.text = "CO2 above 1400 ppm in study room. Open window or start ventilation gyjpq.";
  m.persistent = persistent;
  m.urgent = urgent;
  if (!persistent) {
    m.labels[cgdn1_notify::TAP_LEFT] = "Dismiss";
    m.labels[cgdn1_notify::TAP_CENTRE] = "Hold";
    m.labels[cgdn1_notify::TAP_RIGHT] = "Snooze 5m";
  }
  assert(nq.push(m));
  NotifyFontMetrics fm{bm_t->line_height, bm_t->line_height + 2, bm_b->line_height + 2,
                       bm_s->line_height, bm_s->line_height + 1};
  draw_notification_card(
      nq.current(), 0.75f, lum, simplified, fm,
      [&](const std::string &s) { return measure_bitmap_text(*bm_t, s); },
      [&](const std::string &s) { return measure_bitmap_text(*bm_b, s); },
      [&](const std::string &s) { return measure_bitmap_text(*bm_s, s); },
      [&](int x, int y, int align, int slot, const char *txt, uint8_t fg) {
        const auto *bm = slot == 0 ? bm_t : (slot == 1 ? bm_b : bm_s);
        draw_bitmap_text_gray(*bm, x, y, align, txt, plot_gray, fg, false, binary_fb);
      },
      [&](int x, int y, int w, uint8_t fg) {
        for (int i = 0; i < w; ++i) plot_gray(x + i, y, fg);
      },
      [&](int x, int y, int w, int h, uint8_t fg) {
        for (int r = 0; r < h; ++r)
          for (int c = 0; c < w; ++c) plot_gray(x + c, y + r, fg);
      });
  return fb;
}

static void print_frame(const char *tag, const std::array<uint8_t, OLED_W * OLED_H> &fb) {
  std::cout << tag << ' ';
  for (uint8_t px : fb) std::cout << "0123456789abcdef"[px & 0x0Fu];
  std::cout << '\n';
}

int main() {
  // 1. Exhaustive worst-case slack sweep across all 3 bitmap families x 2 weights x 3 text sizes.
  int min_act_norm = 99, min_act_simp = 99, min_notif_simp = 99;
  for (uint8_t fam : {FONT_INTER, FONT_ATKINSON, FONT_PLEX_MONO}) {
    for (uint8_t w : {NUM_MEDIUM, NUM_BOLD}) {
      for (uint8_t sz : {TEXT_COMPACT, TEXT_NORMAL, TEXT_LARGE}) {
        for (bool hrs : {false, true}) {
          min_act_norm = std::min(min_act_norm, frame_slack(render_activity(fam, w, sz, false, StaticProtectionTier::ENHANCED, hrs)));
          min_act_simp = std::min(min_act_simp, frame_slack(render_activity(fam, w, sz, false, StaticProtectionTier::SIMPLIFIED, hrs)));
        }
      }
    }
    for (uint8_t sz : {TEXT_COMPACT, TEXT_NORMAL, TEXT_LARGE}) {
      for (bool pers : {false, true}) {
        for (bool urg : {false, true}) {
          min_notif_simp = std::min(min_notif_simp, frame_slack(render_notify(fam, sz, false, StaticProtectionTier::SIMPLIFIED, pers, urg)));
        }
      }
    }
  }
  std::cout << "SLACK " << min_act_norm << ' ' << min_act_simp << ' ' << min_notif_simp << '\n';
  assert(min_act_norm >= PRODUCTIVITY_NORMAL_SHIFT_SLACK_PX);
  assert(min_act_simp >= PRODUCTIVITY_SIMPLIFIED_SHIFT_SLACK_PX);
  assert(min_notif_simp >= NOTIFY_SIMPLIFIED_SHIFT_SLACK_PX);

  // 2. Emit frames for Panel B (4-bpp) and Panel A (binary) exposure comparison in Python (oled_exposure.py).
  print_frame("ACT_B_T0", render_activity(FONT_INTER, NUM_MEDIUM, TEXT_NORMAL, false, StaticProtectionTier::NONE, false));
  print_frame("ACT_B_T1", render_activity(FONT_INTER, NUM_MEDIUM, TEXT_NORMAL, false, StaticProtectionTier::ENHANCED, false));
  print_frame("ACT_B_T2", render_activity(FONT_INTER, NUM_MEDIUM, TEXT_NORMAL, false, StaticProtectionTier::REDUCED, false));
  print_frame("ACT_B_T3", render_activity(FONT_INTER, NUM_MEDIUM, TEXT_NORMAL, false, StaticProtectionTier::SIMPLIFIED, false));
  print_frame("ACT_A_T0", render_activity(FONT_INTER, NUM_MEDIUM, TEXT_NORMAL, true, StaticProtectionTier::NONE, false));
  print_frame("ACT_A_T3", render_activity(FONT_INTER, NUM_MEDIUM, TEXT_NORMAL, true, StaticProtectionTier::SIMPLIFIED, false));

  print_frame("NOTIF_B_T0", render_notify(FONT_INTER, TEXT_NORMAL, false, StaticProtectionTier::NONE, true, false));
  print_frame("NOTIF_B_T1", render_notify(FONT_INTER, TEXT_NORMAL, false, StaticProtectionTier::ENHANCED, true, false));
  print_frame("NOTIF_B_T2", render_notify(FONT_INTER, TEXT_NORMAL, false, StaticProtectionTier::REDUCED, true, false));
  print_frame("NOTIF_B_T3", render_notify(FONT_INTER, TEXT_NORMAL, false, StaticProtectionTier::SIMPLIFIED, true, false));
  print_frame("NOTIF_A_T0", render_notify(FONT_INTER, TEXT_NORMAL, true, StaticProtectionTier::NONE, true, false));
  print_frame("NOTIF_A_T3", render_notify(FONT_INTER, TEXT_NORMAL, true, StaticProtectionTier::SIMPLIFIED, true, false));

  // Emit exact shift cycles for ranges 2, 4, 6 from OledProtectionEngine.
  for (int r : {2, 4, 6}) {
    std::cout << "SHIFT_" << r;
    const int n = (2 * r + 1) * (2 * r + 1);
    for (int i = 0; i < n; ++i) {
      int dx = 0, dy = 0;
      if (r <= 2) {
        // Serpentine +-2 cycle
        const int side = 2 * r + 1;
        const int pos = (i + r * side + r) % n;
        const int row = pos / side;
        int col = pos % side;
        if (row & 1) col = side - 1 - col;
        dx = col - r;
        dy = row - r;
      } else {
        OledProtectionEngine::decode_phased_(static_cast<uint32_t>(i), r, dx, dy);
      }
      std::cout << ' ' << dx << ',' << dy;
    }
    std::cout << '\n';
  }
  return 0;
}
'''


def test_long_static_engine_interruption_resume_and_power_invariants(tmp_path: Path):
    out = _compile_and_run(tmp_path, "oled_long_static_engine", ENGINE_HARNESS)
    assert "ENGINE_LONG_STATIC_OK" in out


def test_long_static_slack_sweep_and_host_exposure(tmp_path: Path):
    out = _compile_and_run(tmp_path, "oled_long_static_exposure", SLACK_AND_EXPOSURE_HARNESS)
    frames: dict[str, list[int]] = {}
    shifts: dict[int, list[tuple[int, int]]] = {}
    slack_vals = None
    for line in out.splitlines():
        parts = line.split()
        if parts[0] == "SLACK":
            slack_vals = tuple(int(v) for v in parts[1:])
        elif parts[0].startswith("SHIFT_"):
            r = int(parts[0].split("_")[1])
            shifts[r] = [tuple(map(int, p.split(","))) for p in parts[1:]]
        else:
            frames[parts[0]] = ox.parse_frame(parts[1])

    assert slack_vals is not None
    min_act_norm, min_act_simp, min_notif_simp = slack_vals
    assert min_act_norm >= 4, f"normal activity slack {min_act_norm} < 4"
    assert min_act_simp >= 6, f"simplified activity slack {min_act_simp} < 6"
    assert min_notif_simp >= 6, f"simplified notify slack {min_notif_simp} < 6"

    # Every frame must fit its assigned shift range within the 2 px safe margin.
    assert ox.fits(frames["ACT_B_T0"], shifts[2])
    assert ox.fits(frames["ACT_B_T1"], shifts[4])
    assert ox.fits(frames["ACT_B_T2"], shifts[4])
    assert ox.fits(frames["ACT_B_T3"], shifts[6])
    assert ox.fits(frames["ACT_A_T0"], shifts[2])
    assert ox.fits(frames["ACT_A_T3"], shifts[6])

    assert ox.fits(frames["NOTIF_B_T0"], shifts[2])
    assert ox.fits(frames["NOTIF_B_T1"], shifts[2])
    assert ox.fits(frames["NOTIF_B_T2"], shifts[2])
    assert ox.fits(frames["NOTIF_B_T3"], shifts[6])
    assert ox.fits(frames["NOTIF_A_T0"], shifts[2])
    assert ox.fits(frames["NOTIF_A_T3"], shifts[6])

    # Exposure comparison: strict reduction across tiers on Panel B and strong reduction on Panel A/Binary.
    act_p0 = ox.summary(frames["ACT_B_T0"], shifts[2])["peak"]
    act_p1 = ox.summary(frames["ACT_B_T1"], shifts[4])["peak"]
    act_p2 = ox.summary(frames["ACT_B_T2"], shifts[4])["peak"]
    act_p3 = ox.summary(frames["ACT_B_T3"], shifts[6])["peak"]
    assert act_p3 < act_p2 < act_p1 <= act_p0, (act_p0, act_p1, act_p2, act_p3)
    assert act_p3 < 0.70 * act_p0, (act_p0, act_p3)

    act_a0 = ox.summary(frames["ACT_A_T0"], shifts[2])["peak"]
    act_a3 = ox.summary(frames["ACT_A_T3"], shifts[6])["peak"]
    assert act_a3 < 0.75 * act_a0, (act_a0, act_a3)

    not_p0 = ox.summary(frames["NOTIF_B_T0"], shifts[2])["peak"]
    not_p1 = ox.summary(frames["NOTIF_B_T1"], shifts[2])["peak"]
    not_p2 = ox.summary(frames["NOTIF_B_T2"], shifts[2])["peak"]
    not_p3 = ox.summary(frames["NOTIF_B_T3"], shifts[6])["peak"]
    assert not_p3 < not_p2 < not_p1 < not_p0, (not_p0, not_p1, not_p2, not_p3)
    assert not_p3 < 0.40 * not_p0, (not_p0, not_p3)

    not_a0 = ox.summary(frames["NOTIF_A_T0"], shifts[2])["peak"]
    not_a3 = ox.summary(frames["NOTIF_A_T3"], shifts[6])["peak"]
    assert not_a3 < 0.65 * not_a0, (not_a0, not_a3)
