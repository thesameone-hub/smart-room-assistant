"""A3 adaptive pixel movement: measured slack, engine behaviour and host exposure comparison."""
from __future__ import annotations

import shutil

from test_v030 import ROOT, compile_cpp
from tools import oled_exposure as ox

DISPLAY = ROOT / "components/cgdn1_display"

SWEEP = r'''
#include <algorithm>
#include <array>
#include <cassert>
#include <iostream>
#include <string>
#include <vector>
#include "components/cgdn1_display/ui_fonts.h"
#include "components/cgdn1_display/ui_layout.h"
#include "components/cgdn1_display/weather_clock.h"

using namespace esphome::cgdn1_display;

// Ink bounds of the Minimal clock for every font family, text size, number weight, 12/24 h and a
// spread of worst-case times. Prints "x0 y0 x1 y1" (x1/y1 exclusive) per configuration.
int main() {
  const int hours[] = {0, 8, 10, 11, 12, 18, 20, 23};
  const int minutes[] = {0, 8, 11, 48, 59};
  for (int family = FONT_INTER; family < FONT_FAMILY_COUNT; ++family)  // Legacy TTF fonts are not host-renderable
  for (int size = TEXT_COMPACT; size <= TEXT_LARGE; ++size)
  for (int weight = 0; weight < 3; ++weight)
  for (int h24 = 0; h24 < 2; ++h24)
  for (int synced = 0; synced < 2; ++synced)
  for (int hour : hours)
  for (int minute : minutes) {
    PageSettings prefs;
    set_style_defaults(prefs, MINIMAL_CLOCK);
    prefs.clock_24h = h24 != 0;
    AppearanceSettings appearance;
    apply_profile_preset(appearance, PROFILE_MODERN);
    appearance.render_mode = RENDER_GRAYSCALE;
    appearance.clock_font = appearance.body_font = static_cast<uint8_t>(family);
    appearance.text_size = static_cast<uint8_t>(size);
    appearance.num_weight = static_cast<uint8_t>(weight);
    const auto eff = resolve_page_appearance(appearance, 0);
    const auto *body_p = select_bitmap_font(eff.body_font, ROLE_BODY, std::min<uint8_t>(eff.text_size, TEXT_NORMAL));
    const auto *hero_p = select_clock_font(eff.clock_font, prefs.clock_24h != 0, eff.text_size, eff.num_weight);
    if (!body_p || !hero_p) { std::cerr << "no font " << family << ' ' << size << ' ' << weight << std::endl; return 3; }
    const auto &body = *body_p;
    const auto &hero = *hero_p;
    ClockReadings r;
    r.date = {"Wed, 30 Nov", "30 Nov", "30/11"};
    r.synced = synced != 0;
    r.hour = hour;
    r.minute = minute;
    r.usb = true;
    r.battery = 100;
    int x0 = 999, y0 = 999, x1 = -1, y1 = -1;
    const auto plot = [&](int x, int y, uint8_t level) {
      if (!level) return;
      x0 = std::min(x0, x); y0 = std::min(y0, y); x1 = std::max(x1, x + 1); y1 = std::max(y1, y + 1);
    };
    draw_clock(prefs, r,
        [&](const std::string &s) { return measure_bitmap_text(body, s); },
        [&](const char *s) { return bitmap_text_ink_x(body, s); },
        [&](const char *s) { return bitmap_text_ink_x(hero, s); },
        hero.ascent - body.ascent,
        [&](int x, int y, bool center, const char *s) { draw_bitmap_text_gray(body, x, y, center ? 2 : 0, s, plot, 12); },
        [&](int x, int y, int scale, const char *s) { draw_bitmap_text_gray(hero, x, y, 0, s, plot, 15, false, false, scale); },
        [&](int x, int y) { plot(x, y, 12); });
    std::cout << x0 << ' ' << y0 << ' ' << x1 << ' ' << y1 << '\n';
  }
}
'''


def test_minimal_clock_has_measured_room_for_wider_movement(tmp_path):
    out = compile_cpp(tmp_path, SWEEP, ROOT)
    boxes = [tuple(map(int, line.split())) for line in out.splitlines()]
    assert len(boxes) == 3 * 3 * 3 * 2 * 2 * 8 * 5
    slack = min(min(b[0] - 2, b[1] - 2, 158 - b[2], 126 - b[3]) for b in boxes)
    # The firmware constant (MINIMAL_CLOCK_SHIFT_SLACK_PX) must never exceed what was measured.
    assert slack >= 6, f"Minimal clock slack {slack}px is below the 6 px the firmware assumes"


ENGINE = r'''
#include <cassert>
#include <iostream>
#include <set>
#include <utility>
#include "esphome/components/cgdn1_display/oled_protection.h"
#include "esphome/components/cgdn1_display/shift_slack.h"
using namespace esphome::cgdn1_display;

// Prints "dx dy range" for `steps` consecutive shift steps.
static void run(int adaptive_max, int slack, bool animating, int steps, int base = 2) {
  OledProtectionEngine eng;
  auto cfg = preset_config(ProtectionMode::ALWAYS_ON);
  cfg.shift_range_px = base;
  cfg.shift_adaptive_max_px = adaptive_max;
  eng.set_config(cfg);
  OledProtectionInputs in;
  in.configured_brightness_pct = 80.0f;
  in.pages_begun = true;
  in.shift_slack_px = slack;
  in.page_animating = animating;
  in.now_ms = 1000u;
  eng.tick(in);
  for (int i = 0; i < steps; ++i) {
    in.now_ms += cfg.shift_interval_ms;
    const auto d = eng.tick(in);
    std::cout << d.shift_x << ' ' << d.shift_y << ' ' << d.shift_range << '\n';
  }
  std::cout << "--\n";
}

int main() {
  run(0, 6, false, 25);   // adaptive off: legacy +-2 even with slack offered
  run(6, 2, false, 25);   // adaptive on, page offers only the baseline
  run(6, 6, false, 169);  // adaptive on, measured sparse page
  run(6, 6, true, 25);    // page animating: baseline
  run(6, 4, false, 81);   // intermediate slack
  run(0, 6, false, 25, 1);  // 1 px preference: the firmware passes adaptive 0, so it keeps +-1
  assert(baseline_shift(6, 6) == 2 && baseline_shift(-6, 6) == -2 && baseline_shift(0, 6) == 0);
  assert(baseline_shift(3, 6) == 1 && baseline_shift(-3, 6) == -1 && baseline_shift(2, 2) == 2);
  assert(page_shift_slack(CLOCK_PAGE, MINIMAL_CLOCK, true) == 6);
  assert(page_shift_slack(CLOCK_PAGE, MINIMAL_CLOCK, false) == 2);
  assert(page_shift_slack(CLOCK_PAGE, WEATHER_CLOCK, true) == 2);
  assert(page_shift_slack(ASSISTANT_PAGE, MINIMAL_CLOCK, true) == 2);
  return 0;
}
'''


def engine_runs(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    components = tmp_path / "esphome/components"
    for name in ("cgdn1_advisor", "cgdn1_display"):
        shutil.copytree(ROOT / "components" / name, components / name, ignore=shutil.ignore_patterns("__pycache__"))
    out = compile_cpp(tmp_path, ENGINE, tmp_path)
    runs = [[tuple(map(int, line.split())) for line in block.strip().splitlines()] for block in out.split("--")[:-1]]
    return runs


def test_adaptive_engine_ranges_and_balanced_cycle(tmp_path):
    off, base, wide, animating, mid, one = engine_runs(tmp_path)
    assert all(abs(x) <= 2 and abs(y) <= 2 and r == 2 for x, y, r in off)
    assert all(abs(x) <= 2 and abs(y) <= 2 and r == 2 for x, y, r in base)
    assert {(x, y) for x, y, _ in off} == {(x, y) for x in range(-2, 3) for y in range(-2, 3)}
    assert all(r == 2 for _, _, r in animating)
    assert all(abs(x) <= 1 and abs(y) <= 1 and r == 1 for x, y, r in one)
    assert all(r == 4 and abs(x) <= 4 and abs(y) <= 4 for x, y, r in mid)
    assert len({(x, y) for x, y, _ in mid}) == 81
    # Wide cycle: every one of the 13 x 13 positions exactly once, never beyond +-6.
    assert all(r == 6 for _, _, r in wide)
    positions = [(x, y) for x, y, _ in wide]
    assert len(set(positions)) == 169 == len(positions)
    assert all(abs(x) <= 6 and abs(y) <= 6 for x, y in positions)
    # Coarse-to-fine: the first lattice (25 positions, pitch 3) already spans the full +-6 range.
    first = positions[:25]
    assert min(x for x, _ in first) == -6 and max(x for x, _ in first) == 6
    assert min(y for _, y in first) == -6 and max(y for _, y in first) == 6
    # Inside a lattice every step is one pitch (3 px). Only the nine lattice changes per 169-step
    # cycle (about one per 6 minutes at 20 s) hop further, never beyond 11 px.
    steps = [max(abs(a[0] - b[0]), abs(a[1] - b[1])) for a, b in zip(positions, positions[1:] + positions[:1])]
    assert max(steps) <= 11 and sum(1 for s in steps if s > 3) <= 9, (max(steps), sum(1 for s in steps if s > 3))


def serpentine(r):
    """The previous scheme widened to r: one pixel per step, row by row."""
    pts = []
    for row, y in enumerate(range(-r, r + 1)):
        xs = range(-r, r + 1) if row % 2 == 0 else range(r, -r - 1, -1)
        pts.extend((x, y) for x in xs)
    return pts


def test_exposure_comparison_and_fallback(tmp_path):
    from test_weather_clock import clock_frames, CASES

    (tmp_path / "clock").mkdir()
    frames = {c[0]: ox.parse_frame(f) for f, c in zip(clock_frames(tmp_path / "clock"), CASES)}
    wide = [(x, y) for x, y, _ in engine_runs(tmp_path / "eng")[2]]
    base = [(x, y) for x, y, _ in engine_runs(tmp_path / "eng2")[0]]
    sparse = [frames["modern-minimal-12h"], frames["readability-minimal-24h"]]
    dense = [v for k, v in frames.items() if "minimal" not in k]

    # Fallback is required: no dense clock style fits the wide range, every sparse one does.
    assert all(ox.fits(f, base) for f in sparse + dense)
    assert all(ox.fits(f, wide) for f in sparse)
    assert not any(ox.fits(f, wide) for f in dense)

    for f in sparse:
        peak_base = ox.summary(f, base)["peak"]
        peak_wide = ox.summary(f, wide)["peak"]
        touched_base = ox.summary(f, base)["touched"]
        touched_wide = ox.summary(f, wide)["touched"]
        assert peak_wide < peak_base and touched_wide > 1.5 * touched_base
        # Short stays (10 minutes = 30 steps): coarse-to-fine beats row-by-row at the same range.
        window = 30
        phased = ox.summary(f, wide[:window])["peak"]
        rows = ox.summary(f, serpentine(6)[:window])["peak"]
        assert phased < rows