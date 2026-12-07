// ui_fonts.h - Pure C++ 1-bpp OLED bitmap font engine for Smart Room Assistant (CGDN1).
//
// Zero ESPHome dependencies so host tests, 160x128 comparison tools, and ESP32 firmware
// execute identical UTF-8 decoding, glyph lookup, fallback rendering, width measurement,
// and filled/outlined 1-bpp pixel plotting.
#pragma once

#include <algorithm>
#include <cstdint>
#include <string>
#include <string_view>

#include "appearance.h"
#include "text_layout.h"
#include "ui_font_data.h"

namespace esphome::cgdn1_display {

#define CGDN1_HAS_CLOCK_12H_FONTS 1

enum FontRole : uint8_t {
  ROLE_HERO = 0,       // Clock (24h) & primary sensor numerals (4-digit / HH:MM safe)
  ROLE_HEADING = 1,    // Page headings & Air Assistant headline
  ROLE_BODY = 2,       // Supporting text, labels, units, status
  ROLE_DIAG = 3,       // Diagnostic / infrastructure / system info rows
  ROLE_HERO_XL = 4,    // Format-specific XL numerals for short sensors (PM/RH) under Large preset
  ROLE_CLOCK_12H = 5,  // Native 12-hour clock numerals calibrated to render at 100% width with AM/PM
};

/// Select flash-resident UiBitmapFont for a built-in non-Legacy family & role.
/// Returns nullptr when family == FONT_LEGACY (caller uses ESPHome Roboto Condensed).
inline const UiBitmapFont *select_bitmap_font(uint8_t family, FontRole role,
                                              uint8_t text_size = TEXT_NORMAL,
                                              uint8_t num_weight = NUM_MEDIUM) {
  if (family == FONT_LEGACY || family >= FONT_FAMILY_COUNT)
    return nullptr;

  if (role == ROLE_HERO_XL) {
    switch (family) {
      case FONT_INTER: return &FONT_INTER_HERO_XL;
      case FONT_ATKINSON: return &FONT_ATKINSON_HERO_XL;
      case FONT_PLEX_MONO: return &FONT_PLEX_HERO_XL;
      default: return nullptr;
    }
  }

  if (role == ROLE_CLOCK_12H) {
    const bool bold = (num_weight == NUM_BOLD);
    switch (family) {
      case FONT_INTER: return bold ? &FONT_INTER_CLOCK12_BOLD : &FONT_INTER_CLOCK12_MED;
      case FONT_ATKINSON: return bold ? &FONT_ATKINSON_CLOCK12_BOLD : &FONT_ATKINSON_CLOCK12_MED;
      case FONT_PLEX_MONO: return bold ? &FONT_PLEX_CLOCK12_BOLD : &FONT_PLEX_CLOCK12_MED;
      default: return nullptr;
    }
  }

  if (role == ROLE_HERO) {
    const bool bold = (num_weight == NUM_BOLD);
    switch (family) {
      case FONT_INTER: return bold ? &FONT_INTER_HERO_BOLD : &FONT_INTER_HERO_MED;
      case FONT_ATKINSON: return bold ? &FONT_ATKINSON_HERO_BOLD : &FONT_ATKINSON_HERO_MED;
      case FONT_PLEX_MONO: return bold ? &FONT_PLEX_HERO_BOLD : &FONT_PLEX_HERO_MED;
      default: return nullptr;
    }
  }

  if (role == ROLE_HEADING) {
    switch (family) {
      case FONT_INTER: return &FONT_INTER_HEADING;
      case FONT_ATKINSON: return &FONT_ATKINSON_HEADING;
      case FONT_PLEX_MONO: return &FONT_PLEX_HEADING;
      default: return nullptr;
    }
  }

  // ROLE_BODY or ROLE_DIAG: select Compact / Normal / Large tier
  const uint8_t sz = text_size < TEXT_SIZE_COUNT ? text_size : TEXT_NORMAL;
  if (family == FONT_INTER) {
    return sz == TEXT_COMPACT ? &FONT_INTER_BODY_SM
         : (sz == TEXT_LARGE ? &FONT_INTER_BODY_LG : &FONT_INTER_BODY_MD);
  }
  if (family == FONT_ATKINSON) {
    return sz == TEXT_COMPACT ? &FONT_ATKINSON_BODY_SM
         : (sz == TEXT_LARGE ? &FONT_ATKINSON_BODY_LG : &FONT_ATKINSON_BODY_MD);
  }
  return sz == TEXT_COMPACT ? &FONT_PLEX_BODY_SM
       : (sz == TEXT_LARGE ? &FONT_PLEX_BODY_LG : &FONT_PLEX_BODY_MD);
}

/// Select the native clock numeral font: ROLE_HERO for 24-hour clocks, ROLE_CLOCK_12H for
/// 12-hour AM/PM clocks so both formats render at native 100% horizontal scale without column merges.
inline const UiBitmapFont *select_clock_font(uint8_t family, bool clock_24h,
                                             uint8_t text_size = TEXT_NORMAL,
                                             uint8_t num_weight = NUM_MEDIUM) {
  return select_bitmap_font(family, clock_24h ? ROLE_HERO : ROLE_CLOCK_12H, text_size, num_weight);
}

/// Decode next UTF-8 codepoint from s[pos..], advancing pos. Invalid bytes yield '?'.
inline uint32_t next_utf8_cp(std::string_view s, size_t &pos) {
  if (pos >= s.size())
    return 0;
  const uint8_t b0 = static_cast<uint8_t>(s[pos++]);
  if (b0 < 0x80u)
    return b0;
  if ((b0 & 0xE0u) == 0xC0u && pos < s.size()) {
    const uint8_t b1 = static_cast<uint8_t>(s[pos++]);
    if ((b1 & 0xC0u) == 0x80u)
      return ((uint32_t(b0 & 0x1Fu) << 6) | uint32_t(b1 & 0x3Fu));
  } else if ((b0 & 0xF0u) == 0xE0u && pos + 1 < s.size()) {
    const uint8_t b1 = static_cast<uint8_t>(s[pos++]);
    const uint8_t b2 = static_cast<uint8_t>(s[pos++]);
    if ((b1 & 0xC0u) == 0x80u && (b2 & 0xC0u) == 0x80u)
      return ((uint32_t(b0 & 0x0Fu) << 12) | (uint32_t(b1 & 0x3Fu) << 6) | uint32_t(b2 & 0x3Fu));
  } else if ((b0 & 0xF8u) == 0xF0u && pos + 2 < s.size()) {
    pos += 3;  // 4-byte emoji/astral: fall back cleanly to '?'
  }
  return '?';
}

/// Binary-search glyph by codepoint, with safe ASCII fallback ('?' or space).
inline const UiGlyph *find_glyph(const UiBitmapFont &font, uint32_t cp) {
  // Normalize common Unicode punctuation to supported glyphs
  if (cp == 0x2014u || cp == 0x2212u) cp = '-';       // em-dash / minus -> '-'
  else if (cp == 0x2018u || cp == 0x2019u) cp = '\''; // curly quotes
  else if (cp == 0x201Cu || cp == 0x201Du) cp = '"';
  else if (cp == 0x2022u) cp = 0x00B7u;               // bullet -> middle dot
  else if (cp == 0x03BCu) cp = 0x00B5u;               // Greek mu -> micro sign
  else if (cp == 0x2026u) cp = '.';                   // ellipsis

  auto lookup = [&](uint16_t target) -> const UiGlyph * {
    int lo = 0, hi = static_cast<int>(font.glyph_count) - 1;
    while (lo <= hi) {
      const int mid = (lo + hi) / 2;
      const uint16_t gcp = font.glyphs[mid].codepoint;
      if (gcp == target) return &font.glyphs[mid];
      if (gcp < target) lo = mid + 1;
      else hi = mid - 1;
    }
    return nullptr;
  };

  if (cp <= 0xFFFFu) {
    if (const auto *g = lookup(static_cast<uint16_t>(cp)))
      return g;
  }
  if (const auto *q = lookup('?'))
    return q;
  return lookup(' ');
}

inline int measure_bitmap_text(const UiBitmapFont &font, std::string_view text) {
  int w = 0;
  size_t pos = 0;
  while (pos < text.size()) {
    const uint32_t cp = next_utf8_cp(text, pos);
    const UiGlyph *g = find_glyph(font, cp);
    if (g) w += g->x_adv;
  }
  return w;
}

// Reserve both the pen advance and any ink that overhangs the last advance.
inline int bitmap_text_right_extent(const UiBitmapFont &font, std::string_view text) {
  int cursor = 0, right = 0;
  size_t pos = 0;
  while (pos < text.size()) {
    const auto *g = find_glyph(font, next_utf8_cp(text, pos));
    if (!g) continue;
    right = std::max(right, cursor + g->x_off + g->w);
    cursor += g->x_adv;
  }
  return std::max(cursor, right);
}

inline TextInkX bitmap_text_ink_x(const UiBitmapFont &font, std::string_view text) {
  TextInkX ink;
  int cursor = 0;
  size_t pos = 0;
  while (pos < text.size()) {
    const auto *g = find_glyph(font, next_utf8_cp(text, pos));
    if (!g) continue;
    if (g->w) {
      const int left = cursor + g->x_off;
      if (!ink.width()) ink.left = left;
      ink.left = std::min(ink.left, left);
      ink.right = std::max(ink.right, left + g->w);
    }
    cursor += g->x_adv;
  }
  return ink;
}

/// Return 4-bpp alpha (0..15) for glyph pixel (c, r) across 1-bpp, 2-bpp, and 4-bpp fonts.
inline uint8_t glyph_alpha4(const UiBitmapFont &font, const UiGlyph &g, int c, int r) {
  if (c < 0 || c >= g.w || r < 0 || r >= g.h)
    return 0u;
  if (font.bpp == 4u) {
    const int stride = (g.w + 1) >> 1;
    const uint8_t b = font.bitmap[g.data_off + r * stride + (c >> 1)];
    return static_cast<uint8_t>((c & 1) == 0 ? ((b >> 4) & 0x0Fu) : (b & 0x0Fu));
  }
  if (font.bpp == 2u) {
    const int stride = (g.w + 3) >> 2;
    const uint8_t b = font.bitmap[g.data_off + r * stride + (c >> 2)];
    const uint8_t v = static_cast<uint8_t>((b >> (6 - 2 * (c & 3))) & 0x03u);
    return static_cast<uint8_t>(v * 5u);  // 0, 5, 10, 15
  }
  const int stride = (g.w + 7) >> 3;
  return (font.bitmap[g.data_off + r * stride + (c >> 3)] & (0x80u >> (c & 7))) ? 15u : 0u;
}

inline int scale_glyph_x(int x, int percent) {
  if (percent == 100) return x;
  return x >= 0 ? x * percent / 100 : (x * percent - 99) / 100;
}

/// Draw UTF-8 string using 1/2/4-bpp bitmap font with configurable 4-bpp foreground luminance.
/// align: 0 = TOP_LEFT, 1 = TOP_RIGHT, 2 = TOP_CENTER.
/// fg_level: target foreground brightness 0..15 (0xF = full white).
/// outline: when true (for hero numerals), draws crisp 1px perimeter outline.
/// binary_fallback: when true, thresholds pixels to 0 or fg_level (Panel A / binary mode).
template <typename PlotGray>
inline void draw_bitmap_text_gray(const UiBitmapFont &font, int x, int y, int align,
                                  std::string_view text, PlotGray &&plot_gray,
                                  uint8_t fg_level = 15u, bool outline = false,
                                  bool binary_fallback = false, int width_percent = 100) {
  const int total_w = (align == 0) ? 0 : measure_bitmap_text(font, text);
  const int scaled_w = scale_glyph_x(total_w, width_percent);
  const int origin = align == 2 ? x - scaled_w / 2 : (align == 1 ? x - scaled_w : x);
  int cursor = 0;
  const uint8_t fg = fg_level > 15u ? 15u : fg_level;

  size_t pos = 0;
  while (pos < text.size()) {
    const uint32_t cp = next_utf8_cp(text, pos);
    const UiGlyph *g = find_glyph(font, cp);
    if (!g) continue;
    for (int r = 0; r < g->h; ++r) {
      int last_x = -1;
      uint16_t sum = 0u;
      uint16_t count = 0u;
      const bool area_avg = (width_percent < 100 && !outline && !binary_fallback);
      auto flush = [&]() {
        if (count > 0u) {
          const uint8_t out_lvl = area_avg
                                      ? static_cast<uint8_t>((sum + count / 2u) / count)
                                      : static_cast<uint8_t>(sum);
          if (out_lvl) plot_gray(last_x, y + g->y_off + r, out_lvl);
        }
      };
      for (int c = 0; c < g->w; ++c) {
        const uint8_t a = glyph_alpha4(font, *g, c, r);
        uint8_t lvl = 0u;
        if (a != 0u) {
          bool keep = true;
          if (outline) {
            if (a < 8u) {
              keep = false;
            } else {
              const bool interior = glyph_alpha4(font, *g, c - 1, r) >= 8u &&
                                    glyph_alpha4(font, *g, c + 1, r) >= 8u &&
                                    glyph_alpha4(font, *g, c, r - 1) >= 8u &&
                                    glyph_alpha4(font, *g, c, r + 1) >= 8u;
              if (interior)
                keep = false;
            }
          }
          if (keep) {
            lvl = binary_fallback
                      ? ((a >= 8u) ? fg : 0u)
                      : static_cast<uint8_t>((static_cast<uint16_t>(a) * fg + 7u) / 15u);
          }
        }
        if (!area_avg && !lvl)
          continue;
        const int px = origin + scale_glyph_x(cursor + g->x_off + c, width_percent);
        if (px != last_x) {
          flush();
          last_x = px;
          sum = 0u;
          count = 0u;
        }
        if (area_avg) {
          sum += lvl;
          ++count;
        } else {
          sum = count ? std::max<uint16_t>(sum, lvl) : static_cast<uint16_t>(lvl);
          count = 1u;
        }
      }
      flush();
    }
    cursor += g->x_adv;
  }
}

/// Legacy 1-bpp wrapper: plots binary pixels (thresholded >= 8).
template <typename Plot>
inline void draw_bitmap_text(const UiBitmapFont &font, int x, int y, int align,
                             std::string_view text, Plot &&plot, bool outline = false) {
  draw_bitmap_text_gray(
      font, x, y, align, text,
      [&](int px, int py, uint8_t) { plot(px, py); },
      15u, outline, true);
}

}  // namespace esphome::cgdn1_display
