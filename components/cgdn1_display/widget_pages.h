#pragma once

#include <array>
#include <algorithm>
#include <cstdint>
#include <string_view>
#include "text_layout.h"
#include "history_spark.h"
#include "provider_tag.h"

namespace esphome::cgdn1_display {

constexpr int CUSTOM_PAGE_SLOTS = 2;
// 'y' and 'z' are the six-hour CO2 and PM2.5 sparklines; '0' and '1' their average and range.
inline int widget_index(char c) { return c >= 'a' ? c - 'a' : 26 + (c - '0'); }
constexpr char WIDGET_SOURCES[] = "abcdefghijklmnopqrstuvwxyz01";
inline bool history_source(char c) { return c == 'y' || c == 'z'; }
enum class WidgetLayout : uint8_t { Single, Rows, Columns, ThreeRows, Grid, Hero };

struct WidgetPage {
  std::array<char, 21> name{};
  std::array<char, 5> sources{};
  WidgetLayout layout{WidgetLayout::Single};
  uint8_t before{8};
  bool visible{false}, rotate{false}, home{false};

  bool operator==(const WidgetPage &other) const {
    return name == other.name && sources == other.sources && layout == other.layout &&
        before == other.before && visible == other.visible && rotate == other.rotate && home == other.home;
  }
};
static_assert(sizeof(WidgetPage) <= 32);

inline bool widget_page(std::string_view name, int layout, std::string_view sources, int before,
                        bool visible, bool rotate, bool home, WidgetPage &out) {
  constexpr uint8_t capacity[]{1, 2, 2, 3, 4, 3};
  if (layout < 0 || layout >= 6 || before < 0 || before >= 18 || name.size() > 20 ||
      sources.size() > capacity[layout] || (visible && (name.empty() || sources.empty())) ||
      (!visible && (rotate || home))) return false;
  if (name.empty() && (!sources.empty() || layout != 0 || before != 8)) return false;
  for (char c : name) if (c < 32 || c > 126) return false;
  if (!name.empty() && name.find_first_not_of(' ') == std::string_view::npos) return false;
  if (sources.find_first_not_of(WIDGET_SOURCES) != std::string_view::npos) return false;
  WidgetPage page;
  std::copy(name.begin(), name.end(), page.name.begin());
  std::copy(sources.begin(), sources.end(), page.sources.begin());
  page.layout = static_cast<WidgetLayout>(layout);
  page.before = static_cast<uint8_t>(before);
  page.visible = visible;
  page.rotate = rotate;
  page.home = home;
  out = page;
  return true;
}

struct WidgetCell { int x, y, width, height; };
inline WidgetCell widget_cell(WidgetLayout layout, int i) {
  switch (layout) {
    case WidgetLayout::Rows: return {8, 24 + 46*i, 144, 44};
    case WidgetLayout::Columns: return {8 + 74*i, 24, 70, 90};
    case WidgetLayout::ThreeRows: return {8, 24 + 31*i, 144, 29};
    case WidgetLayout::Grid: return {8 + 74*(i%2), 24 + 46*(i/2), 70, 44};
    case WidgetLayout::Hero:
      return i ? WidgetCell{8 + 74*(i-1), 75, 70, 39} : WidgetCell{8, 24, 144, 49};
    default: return {8, 24, 144, 90};
  }
}

inline const char *widget_provider_credit(bool has_p, bool has_q) {
  if (!has_p && !has_q) return nullptr;
  return has_q ? "CAMS/Open-Meteo" : "Open-Meteo";
}

// Label and value lines use a compact body font of at most 14 pixels high.
template<typename Measure, typename Print, typename Reading, typename Spark, typename Plot>
void draw_widgets(const WidgetPage &page, Measure measure, Print print, Reading reading, Spark spark,
                  Plot plot, bool provider_is_mqtt = true) {
  print(80, 6, fit_text_width(page.name.data(), 144, measure).c_str(), true);
  bool has_p = false, has_q = false;
  for (size_t i = 0; i < 4 && page.sources[i]; ++i) {
    if (page.sources[i] != 'p' && page.sources[i] != 'q') continue;
    if (std::string_view(reading(page.sources[i]).second) == "Unavailable") continue;
    (page.sources[i] == 'p' ? has_p : has_q) = true;
  }
  const char *credit = provider_is_mqtt ? widget_provider_credit(has_p, has_q) : nullptr;
  // Three rows fill the page: they move up 3 px to leave room for the small tag.
  const bool small_tag = credit && page.layout == WidgetLayout::ThreeRows;
  for (size_t i = 0; i < 4 && page.sources[i]; ++i) {
    auto cell = widget_cell(page.layout, i);
    if (small_tag) cell.y -= 3;
    const auto value = reading(page.sources[i]);
    const int x = cell.x + cell.width / 2, y = cell.y + (cell.height - 28) / 2;
    if (history_source(page.sources[i])) {
      const std::string heading = std::string(value.first) + " " + std::string(value.second);
      print(x, y, fit_text_width(heading, cell.width, measure).c_str(), false);
      spark(page.sources[i], WidgetCell{cell.x + 2, y + 15, cell.width - 4, 12});
      continue;
    }
    print(x, y, fit_text_width(value.first, cell.width, measure).c_str(), false);
    print(x, y + 14, fit_text_width(value.second, cell.width, measure).c_str(), true);
  }
  if (small_tag) {
    const char *tag = has_q ? TAG_CAMS_OPEN_METEO : TAG_OPEN_METEO;
    draw_provider_tag(80 - provider_tag_width(tag) / 2, 112, tag, plot);
  } else if (credit) {
    print(80, 108, fit_text_width(credit, 152, measure).c_str(), false);
  }
}

template<typename Measure, typename Print, typename Reading>
void draw_widgets(const WidgetPage &page, Measure measure, Print print, Reading reading) {
  draw_widgets(page, measure, print, reading, [](char, WidgetCell) {}, [](int, int) {});
}

}  // namespace esphome::cgdn1_display
