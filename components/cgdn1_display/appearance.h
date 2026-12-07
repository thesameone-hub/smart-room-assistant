// appearance.h - Pure C++ V0.5.1 OLED typography, appearance profiles, and pagination config.
//
// Zero ESPHome dependencies so host tests, renderer comparison tools, and firmware share
// identical validation, profile presets, per-page inheritance, and 10-byte wire packing.
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <string_view>

namespace esphome::cgdn1_display {

enum FontFamily : uint8_t {
  FONT_LEGACY = 0,     // Original Qingping / Roboto Condensed
  FONT_INTER = 1,      // Inter (OFL-1.1)
  FONT_ATKINSON = 2,   // Atkinson Hyperlegible Next (OFL-1.1)
  FONT_PLEX_MONO = 3,  // IBM Plex Mono (OFL-1.1)
  FONT_FAMILY_COUNT = 4,
};

enum AppearanceProfile : uint8_t {
  PROFILE_ORIGINAL = 0,          // Legacy typography & behavior (migration default)
  PROFILE_MODERN = 1,            // Inter filled numerals + balanced supporting text
  PROFILE_HIGH_READABILITY = 2,  // Atkinson Hyperlegible Next + bold numerals + clear contrast
  PROFILE_TECHNICAL = 3,         // IBM Plex Mono fixed-width + structured diagnostics
  PROFILE_CUSTOM = 4,            // Individual font-role selections
  PROFILE_COUNT = 5,
};

enum TextSizePreset : uint8_t {
  TEXT_COMPACT = 0,
  TEXT_NORMAL = 1,
  TEXT_LARGE = 2,
  TEXT_SIZE_COUNT = 3,
};

enum NumberWeight : uint8_t {
  NUM_MEDIUM = 0,
  NUM_BOLD = 1,
};

enum NumberStyle : uint8_t {
  NUM_FILLED = 0,
  NUM_OUTLINED = 1,
};

enum PageIndicatorMode : uint8_t {
  IND_OFF = 0,
  IND_DOTS = 1,
  IND_COMPACT_DOTS = 2,
  IND_NUMERIC = 3,
  IND_ON_NAV = 4,   // Default: preserves existing 3s post-navigation indicator behavior
  IND_AUTO = 5,     // Dots for <= 8 pages, compact dots for 9-12, numeric for > 12 (on nav)
  IND_MODE_COUNT = 6,
};

enum IconStyle : uint8_t {
  ICON_STANDARD = 0,
  ICON_BOLD = 1,
};

enum RenderMode : uint8_t {
  RENDER_AUTO = 0,       // Default: 4-bpp grayscale on Panel B, 1-bpp binary on Panel A
  RENDER_GRAYSCALE = 1,  // Explicit 4-bpp grayscale on Panel B (Panel A still falls back to 1-bpp)
  RENDER_BINARY = 2,     // Explicit 1-bpp binary rendering even on Panel B
  RENDER_MODE_COUNT = 3,
};

// Per-page appearance override: 0 = inherit global, 1..4 = Original/Modern/HighReadability/Technical
enum PageOverride : uint8_t {
  OVERRIDE_INHERIT = 0,
  OVERRIDE_ORIGINAL = 1,
  OVERRIDE_MODERN = 2,
  OVERRIDE_HIGH_READABILITY = 3,
  OVERRIDE_TECHNICAL = 4,
  OVERRIDE_COUNT = 5,
};

constexpr size_t APPEARANCE_PAGE_COUNT = 18;
constexpr size_t APPEARANCE_WIRE_SIZE = 10;  // 3 B global + 7 B per-page overrides (17 * 3 bits)

struct AppearanceSettings {
  uint8_t profile{PROFILE_ORIGINAL};
  uint8_t clock_font{FONT_LEGACY};
  uint8_t sensor_font{FONT_LEGACY};
  uint8_t body_font{FONT_LEGACY};
  uint8_t diag_font{FONT_LEGACY};
  uint8_t text_size{TEXT_NORMAL};
  uint8_t num_weight{NUM_MEDIUM};
  uint8_t num_style{NUM_FILLED};
  uint8_t indicator_mode{IND_ON_NAV};
  uint8_t icon_style{ICON_STANDARD};
  bool shift_enabled{true};          // V0.5.2: bounded pixel shift on/off (default true)
  uint8_t shift_distance_px{2};      // V0.5.2: 1 or 2 px (default 2)
  uint8_t render_mode{RENDER_AUTO};  // V0.5.2: 0=Auto, 1=Grayscale, 2=Binary
  std::array<uint8_t, APPEARANCE_PAGE_COUNT> page_overrides{};

  bool operator==(const AppearanceSettings &o) const {
    return profile == o.profile && clock_font == o.clock_font && sensor_font == o.sensor_font &&
           body_font == o.body_font && diag_font == o.diag_font && text_size == o.text_size &&
           num_weight == o.num_weight && num_style == o.num_style &&
           indicator_mode == o.indicator_mode && icon_style == o.icon_style &&
           shift_enabled == o.shift_enabled && shift_distance_px == o.shift_distance_px &&
           render_mode == o.render_mode && page_overrides == o.page_overrides;
  }
  bool operator!=(const AppearanceSettings &o) const { return !(*this == o); }
};

struct EffectivePageAppearance {
  uint8_t profile{PROFILE_ORIGINAL};
  uint8_t clock_font{FONT_LEGACY};
  uint8_t sensor_font{FONT_LEGACY};
  uint8_t body_font{FONT_LEGACY};
  uint8_t diag_font{FONT_LEGACY};
  uint8_t text_size{TEXT_NORMAL};
  uint8_t num_weight{NUM_MEDIUM};
  uint8_t num_style{NUM_FILLED};
  uint8_t icon_style{ICON_STANDARD};
};

inline void apply_profile_preset(AppearanceSettings &a, uint8_t profile) {
  a.profile = profile < PROFILE_COUNT ? profile : PROFILE_ORIGINAL;
  switch (a.profile) {
    case PROFILE_MODERN:
      a.clock_font = FONT_INTER;
      a.sensor_font = FONT_INTER;
      a.body_font = FONT_INTER;
      a.diag_font = FONT_INTER;
      a.num_weight = NUM_MEDIUM;
      a.num_style = NUM_FILLED;
      a.icon_style = ICON_STANDARD;
      break;
    case PROFILE_HIGH_READABILITY:
      a.clock_font = FONT_ATKINSON;
      a.sensor_font = FONT_ATKINSON;
      a.body_font = FONT_ATKINSON;
      a.diag_font = FONT_ATKINSON;
      a.num_weight = NUM_BOLD;
      a.num_style = NUM_FILLED;
      a.icon_style = ICON_BOLD;
      break;
    case PROFILE_TECHNICAL:
      a.clock_font = FONT_PLEX_MONO;
      a.sensor_font = FONT_PLEX_MONO;
      a.body_font = FONT_PLEX_MONO;
      a.diag_font = FONT_PLEX_MONO;
      a.num_weight = NUM_MEDIUM;
      a.num_style = NUM_FILLED;
      a.icon_style = ICON_STANDARD;
      break;
    case PROFILE_ORIGINAL:
      a.clock_font = FONT_LEGACY;
      a.sensor_font = FONT_LEGACY;
      a.body_font = FONT_LEGACY;
      a.diag_font = FONT_LEGACY;
      a.num_weight = NUM_MEDIUM;
      a.num_style = NUM_FILLED;
      a.icon_style = ICON_STANDARD;
      break;
    case PROFILE_CUSTOM:
    default:
      break;
  }
}

inline EffectivePageAppearance resolve_page_appearance(const AppearanceSettings &a, size_t page_id) {
  EffectivePageAppearance out{};
  out.text_size = a.text_size < TEXT_SIZE_COUNT ? a.text_size : TEXT_NORMAL;
  out.num_weight = a.num_weight ? NUM_BOLD : NUM_MEDIUM;
  out.num_style = a.num_style ? NUM_OUTLINED : NUM_FILLED;
  out.icon_style = a.icon_style ? ICON_BOLD : ICON_STANDARD;

  const uint8_t ov = page_id < APPEARANCE_PAGE_COUNT ? a.page_overrides[page_id] : OVERRIDE_INHERIT;
  if (ov >= OVERRIDE_ORIGINAL && ov <= OVERRIDE_TECHNICAL) {
    AppearanceSettings tmp = a;
    apply_profile_preset(tmp, ov - 1);
    out.profile = tmp.profile;
    out.clock_font = tmp.clock_font;
    out.sensor_font = tmp.sensor_font;
    out.body_font = tmp.body_font;
    out.diag_font = tmp.diag_font;
    if (ov == OVERRIDE_HIGH_READABILITY) {
      out.num_weight = NUM_BOLD;
      out.icon_style = ICON_BOLD;
    }
    return out;
  }

  out.profile = a.profile;
  out.clock_font = a.clock_font < FONT_FAMILY_COUNT ? a.clock_font : FONT_LEGACY;
  out.sensor_font = a.sensor_font < FONT_FAMILY_COUNT ? a.sensor_font : FONT_LEGACY;
  out.body_font = a.body_font < FONT_FAMILY_COUNT ? a.body_font : FONT_LEGACY;
  out.diag_font = a.diag_font < FONT_FAMILY_COUNT ? a.diag_font : FONT_LEGACY;
  return out;
}

inline bool valid_appearance_settings(const AppearanceSettings &a) {
  if (a.profile >= PROFILE_COUNT || a.clock_font >= FONT_FAMILY_COUNT ||
      a.sensor_font >= FONT_FAMILY_COUNT || a.body_font >= FONT_FAMILY_COUNT ||
      a.diag_font >= FONT_FAMILY_COUNT || a.text_size >= TEXT_SIZE_COUNT ||
      a.num_weight > NUM_BOLD || a.num_style > NUM_OUTLINED ||
      a.indicator_mode >= IND_MODE_COUNT || a.icon_style > ICON_BOLD ||
      (a.shift_distance_px != 1 && a.shift_distance_px != 2) ||
      a.render_mode >= RENDER_MODE_COUNT) {
    return false;
  }
  for (uint8_t ov : a.page_overrides) {
    if (ov >= OVERRIDE_COUNT)
      return false;
  }
  return true;
}

inline bool is_default_appearance(const AppearanceSettings &a) {
  return a == AppearanceSettings{};
}

inline void encode_appearance(const AppearanceSettings &a, uint8_t *out) {
  for (size_t i = 0; i < APPEARANCE_WIRE_SIZE; ++i)
    out[i] = 0;
  uint32_t g = 0;
  unsigned bit = 0;
  auto push = [&](unsigned w, unsigned v) {
    g |= (v & ((1u << w) - 1u)) << bit;
    bit += w;
  };
  push(3, a.profile);
  push(2, a.clock_font);
  push(2, a.sensor_font);
  push(2, a.body_font);
  push(2, a.diag_font);
  push(2, a.text_size);
  push(1, a.num_weight);
  push(1, a.num_style);
  push(3, a.indicator_mode);
  push(1, a.icon_style);
  push(1, a.shift_enabled ? 0u : 1u);           // bit 19: 0=enabled (V0.5.1 default), 1=disabled
  push(1, a.shift_distance_px == 1u ? 1u : 0u); // bit 20: 0=2px (V0.5.1 default), 1=1px
  push(2, a.render_mode);                       // bits 21..22: 0=Auto (V0.5.1 default), 1=Grayscale, 2=Binary
  // 23 bits packed into out[0..2] (backward compatible with V0.5.1 IU\x06)
  out[0] = static_cast<uint8_t>(g & 0xFFu);
  out[1] = static_cast<uint8_t>((g >> 8) & 0xFFu);
  out[2] = static_cast<uint8_t>((g >> 16) & 0xFFu);

  // 18 pages * 3 bits = 54 bits packed into out[3..9].
  for (size_t i = 0; i < APPEARANCE_PAGE_COUNT; ++i) {
    const unsigned pos = static_cast<unsigned>(i * 3);
    const uint16_t val = static_cast<uint16_t>(a.page_overrides[i] & 0x07u) << (pos % 8);
    out[3 + pos / 8] |= static_cast<uint8_t>(val & 0xFFu);
    if (pos / 8 + 1 < 7)
      out[3 + pos / 8 + 1] |= static_cast<uint8_t>((val >> 8) & 0xFFu);
  }
}

inline bool decode_appearance(const uint8_t *in, AppearanceSettings &out, bool productivity = false) {
  const uint32_t g = uint32_t(in[0]) | (uint32_t(in[1]) << 8) | (uint32_t(in[2]) << 16);
  if ((g >> 23) != 0 || (in[9] >> (productivity ? 6 : 3)) != 0)
    return false;
  AppearanceSettings next{};
  unsigned bit = 0;
  auto pull = [&](unsigned w) -> uint8_t {
    const uint8_t v = static_cast<uint8_t>((g >> bit) & ((1u << w) - 1u));
    bit += w;
    return v;
  };
  next.profile = pull(3);
  next.clock_font = pull(2);
  next.sensor_font = pull(2);
  next.body_font = pull(2);
  next.diag_font = pull(2);
  next.text_size = pull(2);
  next.num_weight = pull(1);
  next.num_style = pull(1);
  next.indicator_mode = pull(3);
  next.icon_style = pull(1);
  next.shift_enabled = (pull(1) == 0u);
  next.shift_distance_px = (pull(1) == 1u) ? 1u : 2u;
  next.render_mode = pull(2);

  for (size_t i = 0; i < APPEARANCE_PAGE_COUNT; ++i) {
    const unsigned pos = static_cast<unsigned>(i * 3);
    const uint16_t word = uint16_t(in[3 + pos / 8]) |
                          (pos / 8 + 1 < 7 ? uint16_t(in[3 + pos / 8 + 1]) << 8 : 0u);
    next.page_overrides[i] = static_cast<uint8_t>((word >> (pos % 8)) & 0x07u);
  }
  if (!valid_appearance_settings(next))
    return false;
  out = next;
  return true;
}

inline std::array<char, APPEARANCE_PAGE_COUNT + 1> overrides_to_str(const AppearanceSettings &a) {
  std::array<char, APPEARANCE_PAGE_COUNT + 1> s{};
  for (size_t i = 0; i < APPEARANCE_PAGE_COUNT; ++i)
    s[i] = static_cast<char>('0' + (a.page_overrides[i] < OVERRIDE_COUNT ? a.page_overrides[i] : 0));
  s[APPEARANCE_PAGE_COUNT] = '\0';
  return s;
}

inline bool parse_overrides_str(std::string_view s, std::array<uint8_t, APPEARANCE_PAGE_COUNT> &out) {
  if (s.size() != APPEARANCE_PAGE_COUNT && s.size() != APPEARANCE_PAGE_COUNT - 1)
    return false;
  std::array<uint8_t, APPEARANCE_PAGE_COUNT> tmp{};
  for (size_t i = 0; i < s.size(); ++i) {
    if (s[i] < '0' || s[i] >= static_cast<char>('0' + OVERRIDE_COUNT))
      return false;
    tmp[i] = static_cast<uint8_t>(s[i] - '0');
  }
  out = tmp;
  return true;
}

inline constexpr std::array<const char *, PROFILE_COUNT> APPEARANCE_PROFILE_NAMES{
    "Original", "Modern", "High Readability", "Technical", "Custom"};

inline constexpr std::array<const char *, FONT_FAMILY_COUNT> FONT_FAMILY_NAMES{
    "Legacy", "Inter", "Atkinson", "IBM Plex Mono"};

}  // namespace esphome::cgdn1_display
