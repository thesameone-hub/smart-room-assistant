#pragma once

// 5x7 capitals for the data-provider credit on screens with no free text line (docs/CREDITS.md).
// The smallest UI font is 14 px high. Zero ESPHome dependencies.

#include <cstdint>
#include <cstring>

namespace esphome::cgdn1_display {

constexpr const char *TAG_OPEN_METEO = "OPEN-METEO";
constexpr const char *TAG_CAMS_OPEN_METEO = "CAMS/OPEN-METEO";
constexpr int PROVIDER_TAG_HEIGHT = 7;

inline int provider_tag_width(const char *text) { return static_cast<int>(std::strlen(text)) * 6 - 1; }

/// plot(x, y) receives page coordinates; only the letters of the two tags above are defined.
template<typename Plot>
inline void draw_provider_tag(int x, int y, const char *text, Plot &&plot) {
  struct Glyph {
    char c;
    uint8_t rows[PROVIDER_TAG_HEIGHT];
  };
  static constexpr Glyph GLYPHS[] = {
      {'O', {0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E}}, {'P', {0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10}},
      {'E', {0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F}}, {'N', {0x11, 0x19, 0x19, 0x15, 0x13, 0x13, 0x11}},
      {'M', {0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11}}, {'T', {0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04}},
      {'C', {0x0E, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0E}}, {'A', {0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11}},
      {'S', {0x0F, 0x10, 0x10, 0x0E, 0x01, 0x01, 0x1E}}, {'-', {0x00, 0x00, 0x00, 0x0E, 0x00, 0x00, 0x00}},
      {'/', {0x01, 0x01, 0x02, 0x04, 0x08, 0x10, 0x10}},
  };
  for (; *text; ++text, x += 6)
    for (const auto &glyph : GLYPHS)
      if (glyph.c == *text)
        for (int row = 0; row < PROVIDER_TAG_HEIGHT; ++row)
          for (int column = 0; column < 5; ++column)
            if (glyph.rows[row] & (0x10 >> column)) plot(x + column, y + row);
}

}  // namespace esphome::cgdn1_display
