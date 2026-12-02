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
                   bool night, bool daily, int high, int low, Measure measure, Print print, Plot plot) {
  print(80, 13, true, rows[0].time[0] ? "Forecast (Open-Meteo)" : "Forecast");
  if (!rows[0].time[0]) {
    print(80, 61, true, "Forecast unavailable");
    return;
  }
  char summary[27]{};
  const bool live = std::isfinite(current) && current >= -40 && current <= 60;
  if (live && daily)
    std::snprintf(summary, sizeof(summary), "%.0f°  H%d° L%d°", current, high, low);
  else if (live)
    std::snprintf(summary, sizeof(summary), "Now %.0f°", current);
  else if (daily)
    std::snprintf(summary, sizeof(summary), "Today H%d° L%d°", high, low);
  if (*summary) {
    const bool icon = live && current_wmo >= 0 && current_wmo <= 99;
    const auto fitted = fit_text_width(summary, icon ? 134 : 152, measure);
    const int start = (160 - measure(fitted) - (icon ? 16 : 0)) / 2;
    if (icon)
      draw_ui_icon(weather_icon_for_wmo(current_wmo, night), start, 34, plot);
    print(start + (icon ? 16 : 0), 33, false, fitted.c_str());
  }
  for (size_t i = 0; i < rows.size() && rows[i].time[0]; ++i) {
    const auto &row = rows[i];
    const int y = *summary ? 52 + 17 * i : 42 + 20 * i;
    print(8, y, false, row.time);
    draw_ui_icon(weather_icon_for_wmo(row.wmo, row.night), 62, y + 1, plot);
    char value[10];
    std::snprintf(value, sizeof(value), "%d°", row.temp);
    print(107 - measure(value), y, false, value);
    if (row.rain >= 0) {
      std::snprintf(value, sizeof(value), "%d%%", row.rain);
      print(151 - measure(value), y, false, value);
    }
  }
}

}  // namespace esphome::cgdn1_display
