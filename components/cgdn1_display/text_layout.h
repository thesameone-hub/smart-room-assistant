// text_layout.h - Pure C++ measured-width text layout helpers for CGDN1 OLED pages.
//
// Zero ESPHome dependencies so host tests (tests/test_display_layout.py) compile it
// directly with g++. Guarantees two-column rows (left + right aligned) can never
// horizontally overlap regardless of dynamic value length.
#pragma once

#include <cmath>
#include <cstdio>
#include <cstdint>
#include <string>

namespace esphome::cgdn1_display {

struct TextInkX {
  int left{0};
  int right{0};  // Exclusive
  int width() const { return right - left; }
};

struct TwoColLayout {
  std::string left;
  std::string right;
  int left_x{0};
  int right_x{0};
  int left_w{0};
  int right_w{0};
  bool truncated{false};
};

constexpr int SYSTEM_INFO_TITLE_Y = 16;
constexpr int system_info_row_y(int row) { return 34 + 15 * row; }

/// Truncate `s` with ".." until `measure(out) <= max_px`.
/// If `max_px <= 0`, returns an empty string.
template<typename Measure>
inline std::string fit_text_width(const std::string &s, int max_px, Measure &&measure, bool *truncated = nullptr) {
  if (truncated)
    *truncated = false;
  if (max_px <= 0 || s.empty())
    return {};
  if (measure(s) <= max_px)
    return s;

  if (truncated)
    *truncated = true;
  const std::string ell = "..";
  if (measure(ell) > max_px) {
    // Extremely tight budget: fit as many raw prefix chars as possible without ellipsis.
    for (size_t n = s.size(); n > 0; --n) {
      std::string cand = s.substr(0, n);
      if (measure(cand) <= max_px)
        return cand;
    }
    return {};
  }

  for (size_t n = s.size(); n > 0; --n) {
    // Avoid splitting inside a multi-byte UTF-8 continuation sequence.
    if (n < s.size() && (static_cast<unsigned char>(s[n]) & 0xC0u) == 0x80u)
      continue;
    std::string cand = s.substr(0, n) + ell;
    if (measure(cand) <= max_px)
      return cand;
  }
  return ell;
}

/// Lay out a left-aligned and optional right-aligned field within `[margin_px, canvas_w - margin_px]`.
/// Enforces at least `min_gap_px` pixels between `left` and `right` whenever both are non-empty.
/// Right-aligned value (typically concise numeric telemetry like RSSI, uptime, USB/BAT) gets
/// priority up to `usable_w`, and `left` is trimmed with ".." to fit the remaining width.
template<typename Measure>
inline TwoColLayout layout_two_col(const std::string &left, const std::string &right, int canvas_w, int margin_px,
                                   int min_gap_px, Measure &&measure) {
  TwoColLayout out{};
  out.left_x = margin_px;
  out.right_x = canvas_w - margin_px;

  const int usable_w = canvas_w - 2 * margin_px;
  if (usable_w <= 0)
    return out;

  bool r_trunc = false;
  if (!right.empty()) {
    out.right = fit_text_width(right, usable_w, measure, &r_trunc);
    out.right_w = out.right.empty() ? 0 : measure(out.right);
  }

  const int avail_left = out.right.empty() ? usable_w : (usable_w - out.right_w - min_gap_px);
  bool l_trunc = false;
  if (!left.empty() && avail_left > 0) {
    out.left = fit_text_width(left, avail_left, measure, &l_trunc);
    out.left_w = out.left.empty() ? 0 : measure(out.left);
  } else if (!left.empty()) {
    l_trunc = true;
  }

  out.truncated = r_trunc || l_trunc;
  return out;
}

/// Format uptime minutes into a bounded compact string (<= 10 chars even at 999d 23h).
inline void format_uptime_compact(uint32_t uptime_min, char *buf, size_t len) {
  if (uptime_min >= 24u * 60u) {
    std::snprintf(buf, len, "%ud %02uh", static_cast<unsigned>(uptime_min / 1440u),
                  static_cast<unsigned>((uptime_min / 60u) % 24u));
  } else if (uptime_min >= 60u) {
    std::snprintf(buf, len, "%uh %02um", static_cast<unsigned>(uptime_min / 60u),
                  static_cast<unsigned>(uptime_min % 60u));
  } else {
    std::snprintf(buf, len, "%um", static_cast<unsigned>(uptime_min));
  }
}

/// Format battery voltage & percent safely without ever printing "nan".
inline void format_battery_compact(float volts, float pct, char *buf, size_t len) {
  if (std::isnan(volts)) {
    std::snprintf(buf, len, "Bat --");
  } else if (std::isnan(pct)) {
    std::snprintf(buf, len, "Bat %.2fV", volts);
  } else {
    std::snprintf(buf, len, "Bat %.2fV %.0f%%", volts, pct);
  }
}

}  // namespace esphome::cgdn1_display
