// notify_layout.h - Pure C++ 160x128 OLED notification card layout (normal & low-density Tier 3).
//
// Zero ESPHome dependencies so firmware and host tests execute identical coordinate math,
// wrapping, hint placement, urgent marking, and shift-safe margins.
// Note: Low-density simplified mode reduces cumulative exposure only; it does not claim
// burn-in prevention.
#pragma once

#include <algorithm>
#include <cstdint>
#include <string>
#include <vector>

// cgdn1_display.h includes this header in every profile, but the upstream profiles do not load
// cgdn1_notify: without it this header must be empty.
#if __has_include("esphome/components/cgdn1_notify/notify.h")
#include "esphome/components/cgdn1_notify/notify.h"
#define CGDN1_HAS_NOTIFY_CARD
#elif __has_include("components/cgdn1_notify/notify.h")
#include "components/cgdn1_notify/notify.h"
#define CGDN1_HAS_NOTIFY_CARD
#elif __has_include("../cgdn1_notify/notify.h")
#include "../cgdn1_notify/notify.h"
#define CGDN1_HAS_NOTIFY_CARD
#elif __has_include("cgdn1_notify/notify.h")
#include "cgdn1_notify/notify.h"
#define CGDN1_HAS_NOTIFY_CARD
#endif

#ifdef CGDN1_HAS_NOTIFY_CARD

#include "ui_layout.h"
#include "provider_tag.h"

namespace esphome::cgdn1_display {

struct NotifyFontMetrics {
  int title_lh{18};
  int title_pitch{21};
  int body_pitch{15};
  int small_lh{12};
  int small_pitch{14};
};

/// Render a notification or persistent notice card inside 160x128 OLED bounds.
/// - `simplified == false` (Tiers 0..2): standard card inside inset 4 px (strictly +-2 px shift).
/// - `simplified == true` (Tier 3, >= 30 min): drops divider lines and countdown bar, widens inset
///   to 12 px (safe for +-6 px phased shift), compacts title/body to small font, preserves any
///   Dismiss/Snooze/action hints and urgent marking cleanly, and adds no new permanent hint text.
///
/// Callback contracts:
/// - `m_title`, `m_body`, `m_small`: `int(const std::string &)` pixel width measurers
/// - `draw_text(int x, int y, int align, int slot, const char *text, uint8_t fg)`:
///     align: 0=TOP_LEFT, 1=TOP_RIGHT, 2=TOP_CENTER; slot: 0=title, 1=body, 2=small
/// - `hline(int x, int y, int w, uint8_t fg)`
/// - `fill_rect(int x, int y, int w, int h, uint8_t fg)`
template <typename DrawText, typename HLine, typename FillRect>
inline void draw_notification_card(const cgdn1_notify::Message &m, float remaining,
                                   const UiLuminance &lum, bool simplified,
                                   const NotifyFontMetrics &fm,
                                   const cgdn1_notify::Measure &m_title,
                                   const cgdn1_notify::Measure &m_body,
                                   const cgdn1_notify::Measure &m_small,
                                   DrawText &&draw_text, HLine &&hline, FillRect &&fill_rect) {
  using namespace cgdn1_notify;
  auto fit = [](const std::string &s, int w, const Measure &mw) {
    return mw(s) <= w ? s : ellipsize(s, w, mw);
  };
  const Hints hn = hints(m);
  // Keeps a line for the provider tag at the foot of the body area.
  const auto source_tag = [&](int &bottom) {
    if (!m.source) return;
    bottom -= PROVIDER_TAG_HEIGHT;
    draw_provider_tag(OLED_W / 2 - provider_tag_width(m.source) / 2, bottom, m.source,
                      [&](int x, int y) { fill_rect(x, y, 1, 1, lum.label); });
    bottom -= 1;
  };

  if (simplified) {
    constexpr int inset = 12;  // [12, 148) -> 10 px slack beyond 2 px safe margin (fits +-6 px shift)
    constexpr int inner_w = OLED_W - 2 * inset;  // 136 px
    int top = 14;
    int bottom = 114;  // [14, 114] -> 12 px vertical slack beyond [2, 126)

    // Keep any urgent marking readable without adding permanent hints to non-urgent notices.
    std::string heading = m.title;
    if (m.urgent) {
      if (heading.empty()) {
        heading = "URGENT";
      } else if (heading[0] != '!' && heading.rfind("URGENT", 0) != 0 && heading.rfind("Urgent", 0) != 0) {
        heading = "! " + heading;
      }
    }
    if (!heading.empty()) {
      const uint8_t hdr_fg = m.urgent ? std::max<uint8_t>(lum.heading, 8u) : lum.heading;
      draw_text(OLED_W / 2, top, 2, 2, fit(heading, inner_w - 4, m_small).c_str(), hdr_fg);
      top += fm.small_lh + 4;
    }

    // Preserve Dismiss / Snooze / question action hints at readable luminance; never invent hints.
    if (!hn.empty()) {
      const int hint_y = bottom - fm.small_lh;
      const int slot = hn.centre.empty() ? inner_w / 2 - 4 : inner_w / 3 - 4;
      const uint8_t hint_fg = std::max<uint8_t>(lum.label, 7u);
      if (!hn.left.empty())
        draw_text(inset, hint_y, 0, 2, fit(hn.left, slot, m_small).c_str(), hint_fg);
      if (!hn.centre.empty())
        draw_text(OLED_W / 2, hint_y, 2, 2, fit(hn.centre, slot, m_small).c_str(), hint_fg);
      if (!hn.right.empty())
        draw_text(OLED_W - inset, hint_y, 1, 2, fit(hn.right, slot, m_small).c_str(), hint_fg);
      bottom = hint_y - 4;
    }
    source_tag(bottom);

    const int max_lines = std::min(3, std::max(1, (bottom - top) / std::max(1, fm.small_pitch)));
    const std::vector<std::string> lines = wrap(m.text, inner_w - 4, max_lines, m_small, nullptr);
    const uint8_t body_fg = m.urgent ? std::max<uint8_t>(lum.primary, 10u) : lum.primary;
    int y = top + std::max(0, (bottom - top) - static_cast<int>(lines.size()) * fm.small_pitch) / 2;
    for (const auto &l : lines) {
      draw_text(OLED_W / 2, y, 2, 2, l.c_str(), body_fg);
      y += fm.small_pitch;
    }
    return;
  }

  constexpr int inset = OLED_SAFE_MARGIN + 2;  // 4 px
  constexpr int inner_w = OLED_W - 2 * inset;  // 152 px
  int top = inset + 1;
  int bottom = OLED_H - inset - 4;
  if (!m.title.empty()) {
    draw_text(OLED_W / 2, top, 2, 0, fit(m.title, inner_w - 4, m_title).c_str(), lum.heading);
    if (lum.divider > 0u)
      hline(inset, top + fm.title_lh + 2, inner_w, lum.divider);
    top += fm.title_lh + 5;
  }
  if (!hn.empty()) {
    bottom = OLED_H - inset - 20;
    if (lum.divider > 0u)
      hline(inset, bottom, inner_w, lum.divider);
    const int slot = hn.centre.empty() ? inner_w / 2 - 4 : inner_w / 3 - 4;
    const int y = bottom + 2;
    if (!hn.left.empty())
      draw_text(inset + 2, y, 0, 2, fit(hn.left, slot, m_small).c_str(), lum.label);
    if (!hn.centre.empty())
      draw_text(OLED_W / 2, y, 2, 2, fit(hn.centre, slot, m_small).c_str(), lum.label);
    if (!hn.right.empty())
      draw_text(OLED_W - inset - 2, y, 1, 2, fit(hn.right, slot, m_small).c_str(), lum.label);
    bottom -= 2;
  }
  source_tag(bottom);

  struct Tier {
    int slot;
    int pitch;
    const Measure *measure;
  };
  const Tier tiers[3] = {
      {0, fm.title_pitch, &m_title},
      {1, fm.body_pitch, &m_body},
      {2, fm.small_pitch, &m_small},
  };
  std::vector<std::string> lines;
  int body_slot = 2;
  int pitch = fm.small_pitch;
  for (const auto &t : tiers) {
    bool cut = false;
    lines = wrap(m.text, inner_w - 4, std::max(1, (bottom - top) / std::max(1, t.pitch)), *t.measure, &cut);
    body_slot = t.slot;
    pitch = t.pitch;
    if (!cut)
      break;
  }
  int y = top + ((bottom - top) - static_cast<int>(lines.size()) * pitch) / 2;
  for (const auto &l : lines) {
    draw_text(OLED_W / 2, y, 2, body_slot, l.c_str(), lum.primary);
    y += pitch;
  }
  if (!m.persistent) {
    const int bar = static_cast<int>(inner_w * remaining + 0.5f);
    const uint8_t bar_fg = (lum.primary >= 15u) ? 15u : lum.secondary;
    if (bar > 0)
      fill_rect(inset, OLED_H - inset - 2, bar, 2, bar_fg);
  }
}

}  // namespace esphome::cgdn1_display

#endif  // CGDN1_HAS_NOTIFY_CARD
