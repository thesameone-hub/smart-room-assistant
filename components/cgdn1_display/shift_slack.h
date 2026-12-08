// shift_slack.h - How far the pixel-shift engine may move the page being shown.
//
// Every page is designed for the baseline +-2 px shift inside the 2 px safe margin. A page may
// claim more only where its drawn ink was measured (tests/test_oled_adaptive.py) to leave that
// room for every supported font, size and weight. Everything else stays at the baseline.
#pragma once

#include <algorithm>
#include <cstdint>

#include "appearance.h"
#include "page_manager.h"

namespace esphome::cgdn1_display {

/// Measured: the centred Minimal clock leaves >= 6 px beyond the safe margin on every side.
constexpr int MINIMAL_CLOCK_SHIFT_SLACK_PX = 6;
/// Measured: normal Activity (Timer/Stopwatch/Focus) leaves >= 5 px -> safe up to +-4 px.
constexpr int PRODUCTIVITY_NORMAL_SHIFT_SLACK_PX = 4;
/// Measured: simplified Activity (>30 min) leaves >= 9 px -> safe up to +-6 px.
constexpr int PRODUCTIVITY_SIMPLIFIED_SHIFT_SLACK_PX = 6;
/// Measured: simplified Notification (>30 min) leaves >= 9 px -> safe up to +-6 px.
/// Normal Notification cards remain strictly at baseline +-2 px.
constexpr int NOTIFY_SIMPLIFIED_SHIFT_SLACK_PX = 6;
constexpr int BASELINE_SHIFT_SLACK_PX = 2;

/// Slack for the page about to be shown. `bitmap_fonts` must be true only when both the clock and
/// body fonts are firmware bitmap fonts (the measurement cannot cover the legacy TTF fonts).
/// The renderer still applies the wide shift only when the measured layout holds this frame.
inline int page_shift_slack(int page, uint8_t clock_style, bool bitmap_fonts,
                            bool notify_active = false, bool simplified = false,
                            bool enhanced = false) {
  if (!bitmap_fonts)
    return BASELINE_SHIFT_SLACK_PX;
  if (notify_active)
    return simplified ? NOTIFY_SIMPLIFIED_SHIFT_SLACK_PX : BASELINE_SHIFT_SLACK_PX;
  if (page == CLOCK_PAGE && clock_style == MINIMAL_CLOCK)
    return MINIMAL_CLOCK_SHIFT_SLACK_PX;
  if (page == PRODUCTIVITY_PAGE) {
    if (simplified)
      return PRODUCTIVITY_SIMPLIFIED_SHIFT_SLACK_PX;
    if (enhanced)
      return PRODUCTIVITY_NORMAL_SHIFT_SLACK_PX;
  }
  return BASELINE_SHIFT_SLACK_PX;
}

/// Bring a wide shift component back to the baseline range for every drawing that was not
/// measured: proportional, so the baseline still spreads over its whole +-limit span.
inline int baseline_shift(int value, int range, int limit = BASELINE_SHIFT_SLACK_PX) {
  if (range <= limit) return value;
  const int scaled = (value * limit * 2 + (value < 0 ? -range : range)) / (2 * range);
  return std::max(-limit, std::min(limit, scaled));
}

}  // namespace esphome::cgdn1_display
