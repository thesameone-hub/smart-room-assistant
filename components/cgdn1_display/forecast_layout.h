#pragma once

#include <array>
#include <cmath>
#include "esphome/components/cgdn1_display/weather_clock.h"

namespace esphome::cgdn1_display {

struct ForecastRow {
  char time[6]{};
  int temp{0};
  int wmo{0};
  bool night{false};
  int rain{-1};
};

template<typename Measure, typename Print, typename Plot>
void draw_forecast(const std::array<ForecastRow, 4> &rows, float current, int current_wmo,
                   bool night, bool daily, int high, int low, Measure measure, Print print, Plot plot,
                   const char *heading = "FORECAST", const char *credit = "Open-Meteo.com") {
  const bool live = std::isfinite(current) && current >= -40 && current <= 60;
  char tag[18] = "";
  if (!rows[0].time[0]) {
    std::snprintf(tag, sizeof(tag), "WAIT");
  } else if (daily) {
    std::snprintf(tag, sizeof(tag), "H%d° L%d°", high, low);
  } else if (live) {
    std::snprintf(tag, sizeof(tag), "Now %.0f°", current);
  }
  const auto hdr = layout_two_col(heading, tag, 160, 4, 6, measure);
  if (!hdr.left.empty())
    print(hdr.left_x, 12, false, hdr.left.c_str());
  if (!hdr.right.empty())
    print(hdr.right_x - measure(hdr.right), 12, false, hdr.right.c_str());
  if (!rows[0].time[0]) {
    print(80, 56, true, "Forecast unavailable");
    print(80, 74, true, "Waiting for weather");
    return;
  }

  char summary[27]{};
  if (live && daily)
    std::snprintf(summary, sizeof(summary), "Now %.0f°", current);
  else if (live)
    std::snprintf(summary, sizeof(summary), "Now %.0f°", current);
  if (*summary) {
    const bool icon = live && current_wmo >= 0 && current_wmo <= 99;
    const auto fitted = fit_text_width(summary, icon ? 134 : 152, measure);
    const int start = (160 - measure(fitted) - (icon ? 16 : 0)) / 2;
    if (icon)
      draw_ui_icon(weather_icon_for_wmo(current_wmo, night), start, 30, plot);
    print(start + (icon ? 16 : 0), 30, false, fitted.c_str());
  }
  for (size_t i = 0; i < rows.size() && rows[i].time[0]; ++i) {
    const auto &row = rows[i];
    const int y = *summary ? 45 + 15 * i : 36 + 17 * i;
    print(6, y, false, row.time);
    draw_ui_icon(weather_icon_for_wmo(row.wmo, row.night), 58, y + 1, plot);
    char value[10];
    std::snprintf(value, sizeof(value), "%d°", row.temp);
    print(106 - measure(value), y, false, value);
    if (row.rain >= 0) {
      std::snprintf(value, sizeof(value), "%d%%", row.rain);
      print(154 - measure(value), y, false, value);
    }
  }
  // Provider credit (CC BY 4.0), shown with the data it describes. It ends above the
  // page-indicator row (y 121-123) and above the detail-card progress bar (y 118).
  if (credit != nullptr && credit[0] != '\0')
    print(80, *summary ? 105 : 103, true, credit);
}

}  // namespace esphome::cgdn1_display
