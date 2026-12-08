// ui_layout.h - Shared OLED layout primitives & standardized pagination indicator.
//
// Pure C++ (zero ESPHome dependencies) so host tests, 160x128 preview generators, and
// production firmware share exact coordinates, safe margins, and indicator modes.
#pragma once

#include <algorithm>
#include <cstdio>
#include <string>
#include <string_view>

#include "appearance.h"
#include "oled_protection.h"
#include "text_layout.h"
#include "ui_icons.h"

namespace esphome::cgdn1_display {

constexpr int OLED_W = 160;
constexpr int OLED_H = 128;
constexpr int OLED_SAFE_MARGIN = 2;
constexpr int OLED_CONTENT_INSET = 4;  // SAFE_MARGIN (2) + 2 px visual breathing room
constexpr int OLED_CONTENT_W = OLED_W - 2 * OLED_CONTENT_INSET;  // 152 px

/// 4-bpp luminance hierarchy (0..15) for Panel B grayscale OLED.
/// Automatically collapses to full-white binary (15) on Panel A, Binary render mode, or Original profile.
/// Supporting text stays 12-13/15 in active mode and boosts to 13-14/15 in dimmed mode without
/// overriding global OLED contrast; decorative dividers and inactive dots stay subdued (5-6/15).
struct UiLuminance {
  uint8_t primary{15};    // Hero numerals, primary action, active pagination dot
  uint8_t heading{14};    // Page titles, strong status
  uint8_t secondary{13};  // Secondary readings, units, comparisons, supporting copy
  uint8_t label{12};      // Date, AM/PM, field labels, diagnostic labels
  uint8_t divider{5};     // Subtle separators, progress frames, inactive dots
};

inline UiLuminance resolve_luminance(uint8_t profile, bool binary_fallback = false, bool dimmed = false) {
  if (binary_fallback || profile == PROFILE_ORIGINAL) {
    return {15u, 15u, 15u, 15u, 15u};
  }
  if (profile == PROFILE_HIGH_READABILITY) {
    return dimmed ? UiLuminance{15u, 15u, 15u, 14u, 6u}
                  : UiLuminance{15u, 15u, 14u, 13u, 6u};
  }
  // Modern, Technical, Custom: 15 primary, 12-13 supporting (13-14 when dimmed), 5 dividers
  return dimmed ? UiLuminance{15u, 15u, 14u, 13u, 5u}
                : UiLuminance{15u, 14u, 13u, 12u, 5u};
}

/// Resolve 4-bpp luminance for long-running static content across progressive exposure tiers.
/// On Panel A / Binary / Original profile returns full binary (hardware contrast stepping still applies).
/// At REDUCED and SIMPLIFIED tiers, deliberately suppresses the dimmed-mode luminance boost.
inline UiLuminance resolve_static_luminance(uint8_t profile, bool binary_fallback, bool dimmed,
                                            StaticProtectionTier tier, bool notification = false) {
  if (binary_fallback || profile == PROFILE_ORIGINAL) {
    return {15u, 15u, 15u, 15u, 15u};
  }
  switch (tier) {
    case StaticProtectionTier::ENHANCED:
      return {static_cast<uint8_t>(notification ? 14u : 15u), 10u, 10u, 9u, 4u};
    case StaticProtectionTier::REDUCED:
      return {static_cast<uint8_t>(notification ? 11u : 12u), 7u, 6u, 6u, 3u};
    case StaticProtectionTier::SIMPLIFIED:
      // Low-density tier: dividers omitted (0); notification Dismiss/Snooze hints kept readable (7/15).
      return {static_cast<uint8_t>(notification ? 9u : 11u), 6u, 5u,
              static_cast<uint8_t>(notification ? 7u : 5u), 0u};
    case StaticProtectionTier::NONE:
    default:
      return resolve_luminance(profile, binary_fallback, dimmed);
  }
}

/// Standardized diagnostic/info header: title left, concise status right, subtle spacing below.
template <typename Measure, typename Print>
inline void draw_std_header(const char *title, const char *status, Measure &&m_body, Print &&print,
                            int y = 14) {
  const auto hdr = layout_two_col(title ? title : "", status ? status : "", OLED_W,
                                  OLED_CONTENT_INSET, 6, m_body);
  if (!hdr.left.empty())
    print(hdr.left_x, y, 0, false, hdr.left.c_str());
  if (!hdr.right.empty())
    print(hdr.right_x, y, 1, false, hdr.right.c_str());
}

/// Standardized two-column metric row (label left, value right) with guaranteed zero overlap.
template <typename Measure, typename Print>
inline void draw_metric_row(int y, const char *label, const char *value, Measure &&m_body,
                            Print &&print) {
  const auto lay = layout_two_col(label ? label : "", value ? value : "", OLED_W,
                                  OLED_CONTENT_INSET, 6, m_body);
  if (!lay.left.empty())
    print(lay.left_x, y, 0, false, lay.left.c_str());
  if (!lay.right.empty())
    print(lay.right_x, y, 1, false, lay.right.c_str());
}

/// Draw icon with optional Bold/High-Contrast mode (adds subtle 1px horizontal thickening
/// on sparse 1-px strokes while keeping icon strictly inside its w x h bounding box).
template <typename Plot>
inline void draw_styled_icon(const UiIcon &icon, int x0, int y0, uint8_t icon_style, Plot &&plot) {
  for (int r = 0; r < icon.h; ++r) {
    const uint16_t bits = icon.rows[r];
    for (int c = 0; c < icon.w; ++c) {
      if (bits & (0x8000u >> c)) {
        plot(x0 + c, y0 + r);
        if (icon_style == ICON_BOLD && c + 1 < icon.w && !(bits & (0x8000u >> (c + 1)))) {
          // Only thicken isolated vertical 1px strokes to improve dimmed readability
          if (c == 0 || !(bits & (0x8000u >> (c - 1))))
            plot(x0 + c + 1, y0 + r);
        }
      }
    }
  }
}

/// Standardized pagination indicator across all eligible OLED pages.
/// Reflects the actual effective navigable page count (`total`), never hard-coded 17.
/// Safe inside [2, 158) x [2, 126) so +-2 px pixel shift never clips.
template <typename PrintSmall, typename Plot>
inline void draw_page_indicator(int active_idx, int total, uint8_t mode, bool recently_navigated,
                                bool suppress, PrintSmall &&print_small, Plot &&plot) {
  if (suppress || total <= 1 || mode == IND_OFF)
    return;
  if ((mode == IND_ON_NAV || mode == IND_AUTO) && !recently_navigated)
    return;

  uint8_t effective = mode;
  if (mode == IND_ON_NAV) {
    effective = total <= 12 ? IND_DOTS : IND_COMPACT_DOTS;
  } else if (mode == IND_AUTO) {
    effective = total <= 8 ? IND_DOTS : (total <= 12 ? IND_COMPACT_DOTS : IND_NUMERIC);
  }

  const int clamped_idx = std::max(0, std::min(total - 1, active_idx));

  if (effective == IND_NUMERIC) {
    char buf[12];
    std::snprintf(buf, sizeof(buf), "%d/%d", clamped_idx + 1, total);
    print_small(OLED_W - OLED_CONTENT_INSET, OLED_H - 14, 1, buf);
    return;
  }

  const bool compact = (effective == IND_COMPACT_DOTS) || (total > 13);
  const int step = compact ? 5 : 7;
  const int span = (total - 1) * step;
  const int start_x = std::max(OLED_CONTENT_INSET + 2, (OLED_W - span) / 2);
  const int cy = 122;  // y in [121..123] -> +2 shift max 125 < 126

  for (int i = 0; i < total; ++i) {
    const int cx = start_x + i * step;
    if (cx < OLED_CONTENT_INSET || cx > OLED_W - OLED_CONTENT_INSET - 2)
      continue;
    if (i == clamped_idx) {
      // Active dot: solid 3x3
      for (int dy = -1; dy <= 1; ++dy)
        for (int dx = -1; dx <= 1; ++dx)
          plot(cx + dx, cy + dy);
    } else if (compact) {
      // Inactive compact dot: 1px crisp center
      plot(cx, cy);
    } else {
      // Inactive standard dot: 2x2 hollow/light dot (2 pixels)
      plot(cx, cy);
      plot(cx + 1, cy);
    }
  }
}

}  // namespace esphome::cgdn1_display
