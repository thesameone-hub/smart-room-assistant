# OLED pixel movement: adaptive range (A3)

Pixel movement spreads where the same pixels are lit. It is a mitigation, not a cure: it does not
prevent or reverse permanent burn-in, and no physical wear measurement exists for this unit. Dimming,
sleep and the other protection priorities are unchanged. No undocumented controller commands are used.

## What changed

| Item | Before | Now |
| --- | --- | --- |
| Range on every page | ±2 px | ±2 px (unchanged, the conservative fallback) |
| Centred **Minimal clock** with bitmap fonts | ±2 px | up to **±6 px** (169 positions) |
| Order of positions | one pixel per step, row by row | ±2 unchanged; ±6 uses interleaved lattices (pitch 3) |
| Preference "Pixel shift distance" | 1 px / 2 px | unchanged values; 2 px enables the adaptive ceiling, 1 px and Off never do |

Only `OledProtectionEngine` (`oled_protection.h`), `shift_slack.h` and the render lambda changed. The SPI
driver is untouched. The `ui_prefs` blob is unchanged, so no NVS format or key-budget change.

## How the range is decided

1. `page_shift_slack()` returns 6 only for the Clock page in Minimal style with bitmap fonts (Inter,
   Atkinson, Plex Mono). Legacy TTF fonts and every other page return 2.
2. The engine uses `min(adaptive ceiling, slack)` unless the page is sliding, then 2.
3. The renderer applies the wide shift only when `clock_minimal_centered()` is true for that frame (no
   date, weather, indoor T/RH, visible battery or bottom row). Otherwise, and for every other drawing
   (page dots, notifications, banners), `baseline_shift()` scales it proportionally into ±2.

## Evidence (host renderer, `tests/test_oled_adaptive.py`, `tools/oled_exposure.py`)

Ink bounds come from the firmware drawing code with the real bitmap fonts.

* Minimal clock slack beyond the 2 px safe margin: at least 6 px across 3 font families × 3 text sizes ×
  3 weights × 12/24 h × synced/unsynced × 8 hours × 5 minutes (4,320 renders).
* Other Home styles: slack 2–3 px in the nine style samples, so wider movement was **not** adopted for
  them. They contain date, weather, indoor T/RH and battery, and only nine samples were rendered.
* The wide range is rejected for all seven non-minimal samples and accepted for both minimal ones.

Peak per-pixel mean luminance over a full cycle (15 is a pixel lit at full level all the time):

| Layout | Static | ±2 (25) | ±6 (169) | ±6, first 30 steps | ±6 row by row, first 30 |
| --- | --- | --- | --- | --- | --- |
| Minimal 12 h, Modern | 15.0 | 15.0 | **11.3** | 11.2 | 15.0 |
| Minimal 24 h, High Readability | 15.0 | 15.0 | **13.6** | 14.2 | 15.0 |

Lit pixels touched: 2,496 → 4,665 and 3,165 → 5,538. Heavy digit strokes are wider than ±2 px, so ±2
cannot lower the peak at all, while ±6 does. The interleaved order matters for short stays: row by row,
the first 30 steps (10 minutes) leave the peak at 15.0.

Position changes every 20 s (default) stay 3 px inside a lattice. The nine lattice changes per 56-minute
cycle hop up to 11 px.

## Evaluated and not adopted

* ±3 / ±4 for the other Home styles: samples show 3 px slack, but the worst-case sweep (long date,
  extreme weather, battery) was not rendered. Revisit with a sweep like the Minimal one.
* Layout-specific movement for sensor, infrastructure and diagnostic pages: ink fills the safe area.
* Static luminance reduction: needs a per-element change on most pages and no evidence supports it yet.

## Long-running static content escalation (Activity, Persistent Notifications & Pinned Pages)

> **Exposure-reduction scope only:** Progressive escalation reduces cumulative pixel exposure and
> differential luminance load over long panel-on stays; it makes **no claim of burn-in prevention or
> reversal**. Escalation thresholds (`> 5 / > 15 / > 30 min`) are conservative defaults, not panel
> safety guarantees, and do not replace dimming, sleep, or physical observation.

For eligible long-running views — active/held/attention Activity pages (Timer, Stopwatch, Focus),
notifications (including persistent notifications), and pinned pages — `OledProtectionEngine` tracks
panel-on dwell in RAM (zero new NVS keys, zero wire/MQTT schema changes) using a digit-agnostic
structural key (`static_content_hash`) so ticking digits or numeric progress updates keep the same key:

| Tier (Panel-on dwell) | Shift Interval | Adaptive Shift (bitmap fonts, `shift_dist >= 2`) | Panel B 4-bpp Luminance | Hardware Contrast Cap (`0x81`, Panel A & B) | Layout |
| --- | --- | --- | --- | --- | --- |
| **0: `NONE`** (`0–5 min` or 15 s glance) | Configured (`20 s`) | Baseline (`±2 px`; Minimal Clock `±6 px`) | `resolve_luminance()` | None | Full |
| **1: `ENHANCED`** (`>= 5 min`) | `min(cfg, 15 s)` | Normal Activity: `±4 px`; Normal Notification: `±2 px` | Subdued heading/labels/dividers | `min(eff, max(5%, cfg × 0.85))` | Full |
| **2: `REDUCED`** (`>= 15 min`) | `min(cfg, 12 s)` | Normal Activity: `±4 px`; Normal Notification: `±2 px` | Further reduced; suppresses dimmed luminance boost | `min(eff, max(5%, cfg × 0.60))` | Full |
| **3: `SIMPLIFIED`** (`>= 30 min`) | `min(cfg, 12 s)` | Simplified Activity & Notification: `±6 px` phased | Low-density (`divider = 0`); Dismiss/Snooze & urgent markings kept readable | `min(eff, max(5%, cfg × 0.45))` | Simplified low-density |

Key invariants:

* **Brief-interruption resume (2 min):** If a brief interruption (urgent alert, notification overlay,
  or swiping away and back) returns to the same structural key within `2 min`, the engine resumes the
  accumulated dwell rather than restarting at `0`.
* **15 s touch glance & 5 min panel-off reset:** Touch or explicit user activity grants a `15 s`
  full-clarity glance (`NONE`) without resetting accumulated dwell. Panel-off pauses accumulation;
  continuous panel-off `>= 5 min` resets dwell.
* **Non-bypass & monotonic brightness:** Static tiers evaluate *after* the existing
  `OFF_POWERING_DOWN > ON_OTA > OFF_MANUAL > OFF_NIGHT > ON_NOTIFY_WAKE > OFF_SLEEP > ON_DIMMED > ON_ACTIVE`
  priority ladder and never delay dimming/sleep or extend temporary wakes (`notify_wake`,
  `request_user_action_wake`). Hardware contrast caps use `min(effective, cap)` and never brighten an
  already dimmed or low-brightness panel.
* **Readable simplified cards without invented hints:** Tier 3 simplified notifications drop dividers
  and the countdown bar, keep any existing Dismiss / Snooze / action hints and urgent markings
  readable, and add no new permanent hint text. Legacy TTF fonts stay at `±2 px`.

## Native 12-hour clock typography & browser preview note

The firmware includes 6 firmware-only 4-bpp bitmap font sets (`ROLE_CLOCK_12H` via
`select_clock_font()`) calibrated so 12-hour `AM`/`PM` clocks render at native `100%` horizontal
scale across Inter, Atkinson Hyperlegible Next, and IBM Plex Mono without integer column-merge
distortion, plus integer area-averaging when fallback horizontal scaling (`width_percent < 100`) is
needed (such as `>= 1 h` `HH:MM:SS` timers).

To stay within the OpenWrt dashboard served-asset budget (`tests/test_dashboard_assets.py`), those 6
firmware-only `*_clock12_*` font sets are **not** included in `integrations/dashboard/oled-fonts.js`
and `oled-preview.js` is unchanged. Consequently, **the browser OLED preview does not show the
firmware's 12-hour clock glyphs exactly** (it continues to render scaled 24-hour hero glyphs on
HTML5 canvas, whereas physical CGDN1 hardware renders the native `ROLE_CLOCK_12H` bitmaps at `100%`
width).

## Resource effect

See `releases/` candidate notes for the measured image, IRAM and DRAM comparison against V0.9.0.
