#pragma once
// Logical 160 x 128 sensor pages with an injected pixel callback for host tests.
#include <cmath>
#include <cstdint>

#include "display_math.h"
#include "sensor_assets.h"

namespace esphome::cgdn1_display {

/// Stable sensor kinds shared by the production profiles and the page layout.
enum class PageKind : uint8_t { PM25, PM10, CO2, TEMP, HUMI, PM1 };
enum class PageState : uint8_t { VALUE, LOADING, ERROR };

/// Visible state and scaled reading. Temperature uses tenths of a degree.
struct StockPage {
  PageKind kind;
  PageState state;
  int value;
  uint8_t loader_frame;
};

/// A centered digital number. For temperature, pen marks the end of the integer part.
struct HugeNumber {
  struct Part {
    const StockIcon *icon;
    int x;
  };
  Part parts[6];
  int n;
  int width;
  int pen;
};

static constexpr int HUGE_Y = 37;
static constexpr int HUGE_DOT_Y = HUGE_Y + ICON_HUGE_0.height - ICON_HUGE_DOT.height;
static constexpr int LABEL_Y = 104;
static constexpr int E2_X = (160 - ICON_E2.width) / 2, E2_Y = 56;
static constexpr int LOADER_X = (160 - ICON_LOADER_0.width) / 2, LOADER_Y = 58;
static constexpr int DOTS_Y = 12;

static constexpr uint32_t LOADING_MAX_MS = 300000;
static constexpr uint32_t LOADER_FRAME_MS = 420;

inline HugeNumber huge_number(int value, bool tenths) {
  HugeNumber result{};
  value = std::max(0, value);
  const int tenth = tenths ? value % 10 : 0;
  if (tenths)
    value /= 10;

  int digits[4];
  int count = 0;
  do {
    digits[count++] = value % 10;
    value /= 10;
  } while (value > 0 && count < 4);

  constexpr int width = ICON_HUGE_0.width;
  constexpr int gap = ICON_HUGE_0.advance - ICON_HUGE_0.width;
  result.width = count * width + (count - 1) * gap;
  if (tenths)
    result.width += 2 * gap + ICON_HUGE_DOT.width + width;

  int x = (160 - result.width) / 2;
  for (int i = count - 1; i >= 0; --i) {
    result.parts[result.n++] = {HUGE_DIGITS[digits[i]], x};
    x += width + gap;
  }
  result.pen = x - gap;
  if (tenths)
    result.parts[result.n++] = {HUGE_DIGITS[tenth], x + ICON_HUGE_DOT.width + gap};
  return result;
}

/// Preserve the established sensor-page scaling and saturation rules.
inline int stock_value(PageKind kind, float v) {
  if (std::isnan(v))
    return 0;
  const float scaled = kind == PageKind::TEMP ? v * 10.0f : v;
  const float t = std::trunc(scaled);
  int max;
  switch (kind) {
    case PageKind::PM25:
    case PageKind::PM10:
    case PageKind::PM1:
      max = 999;
      break;
    case PageKind::CO2:
      max = 9999;
      break;
    case PageKind::TEMP:
      max = 500;
      break;
    default:
      max = 99;
      break;
  }
  return t <= 0.0f ? 0 : t >= (float) max ? max : (int) t;
}

/// Missing readings show a loader during warm-up, followed by an unavailable message.
inline StockPage make_page(PageKind kind, float v, uint32_t uptime_ms) {
  StockPage p{kind, PageState::VALUE, 0, 0};
  if (std::isnan(v)) {
    p.state = uptime_ms < LOADING_MAX_MS ? PageState::LOADING : PageState::ERROR;
    p.loader_frame = (uint8_t) ((uptime_ms / LOADER_FRAME_MS) % 3);
  } else {
    p.value = stock_value(kind, v);
  }
  return p;
}

/// Calls plot(x, y) for every lit pixel of `icon` placed with its top-left at (x, y): upright,
/// row-major, MSB = leftmost, rows padded to whole bytes.
template<typename Plot> void draw_stock_icon(const StockIcon &icon, int x, int y, Plot plot) {
  const int stride = (icon.width + 7) / 8;
  for (int r = 0; r < icon.height; r++)
    for (int c = 0; c < icon.width; c++)
      if (icon.data[r * stride + c / 8] & (0x80 >> (c & 7)))
        plot(x + c, y + r);
}

inline const StockIcon &page_label(PageKind kind, int *dx) {
  const StockIcon *label = &ICON_DROPLET;
  switch (kind) {
    case PageKind::PM25: label = &ICON_PM25; break;
    case PageKind::PM10: label = &ICON_PM10; break;
    case PageKind::PM1: label = &ICON_PM1; break;
    case PageKind::CO2: label = &ICON_CO2; break;
    case PageKind::TEMP: label = &ICON_THERMOMETER; break;
    case PageKind::HUMI: break;
  }
  *dx = -label->width / 2;
  return *label;
}

template<typename Plot> void draw_page(const StockPage &p, int ox, int oy, Plot plot) {
  int dx;
  const StockIcon &label = page_label(p.kind, &dx);
  draw_stock_icon(label, ox + 80 + dx, oy + LABEL_Y, plot);
  if (p.state == PageState::LOADING) {
    draw_stock_icon(*LOADER_FRAMES[p.loader_frame % 3], ox + LOADER_X, oy + LOADER_Y, plot);
  } else if (p.state == PageState::ERROR) {
    draw_stock_icon(ICON_E2, ox + E2_X, oy + E2_Y, plot);
  } else {
    const bool temp = p.kind == PageKind::TEMP;
    const HugeNumber number = huge_number(p.value, temp);
    for (int i = 0; i < number.n; ++i)
      draw_stock_icon(*number.parts[i].icon, ox + number.parts[i].x, oy + HUGE_Y, plot);
    if (temp)
      draw_stock_icon(ICON_HUGE_DOT, ox + number.pen + 4, oy + HUGE_DOT_Y, plot);
  }
}

/// Exact lit-pixel bounding box of draw_page at origin (0, 0), scanned from the glyph bitmaps
/// (not their rectangles: the glyphs have empty margins). Feeds the bounce range.
inline Rect page_ink(const StockPage &p) {
  Rect r;
  bool any = false;
  draw_page(p, 0, 0, [&](int x, int y) {
    const Rect px{x, y, x + 1, y + 1};
    r = any ? r.united(px) : px;
    any = true;
  });
  return r;
}

/// Keep moving ink clear of the glass edge and the stationary page indicator.
static constexpr int BOUNCE_MARGIN = 3;
static constexpr int BOUNCE_TOP_MARGIN = DOTS_Y + 4 + 1;
/// While a slide runs the bounce range is the arriving page's from the first frame; a point left
/// outside it is walked in at most this many px per redraw (Bouncer::step_range max_pull), i.e.
/// up to 45 px over the 15-frame slide, instead of a jump.
static constexpr int BOUNCE_SLIDE_PULL = 3;

/// Range of the bounce offset for a page with ink `ink` (page_ink) on a w x h canvas.
struct BounceRange {
  int min_x, max_x, min_y, max_y;
};
inline BounceRange bounce_range(const Rect &ink, int w, int h, int inset = 0) {
  const int min_x = BOUNCE_MARGIN - ink.x0 + inset;
  const int min_y = BOUNCE_TOP_MARGIN - ink.y0 + inset;
  return {min_x, std::max(min_x, w - BOUNCE_MARGIN - ink.x1 - inset),
          min_y, std::max(min_y, h - BOUNCE_MARGIN - ink.y1 - inset)};
}

/// Center the page marks. A filled capsule identifies the active page.
template<typename Plot> void draw_page_dots(int active, int count, Plot plot) {
  constexpr int pitch = 8;
  if (active < 0 || active >= count || count > 160 / pitch - 1)
    return;
  const int x0 = (160 - pitch * (count - 1)) / 2;
  for (int page = 0; page < count; ++page) {
    const int x = x0 + pitch * page;
    if (page == active) {
      for (int dx = -2; dx <= 2; ++dx) {
        plot(x + dx, DOTS_Y);
        plot(x + dx, DOTS_Y + 2);
      }
      for (int dx = -3; dx <= 3; ++dx)
        plot(x + dx, DOTS_Y + 1);
    } else {
      plot(x, DOTS_Y + 1);
      plot(x, DOTS_Y + 2);
    }
  }
}

}  // namespace esphome::cgdn1_display
