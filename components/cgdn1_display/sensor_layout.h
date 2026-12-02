#pragma once

#include <cstdio>
#include "smart_pages.h"
#include "text_layout.h"

namespace esphome::cgdn1_display {

inline const char *sensor_unit(int page) {
  return page == CO2_PAGE ? "ppm" : page == TEMP_PAGE ? "°C" : page == RH_PAGE ? "%" : "µg/m³";
}

template<typename Measure, typename Draw>
void draw_sensor_layout(int page, const SmartSettings &p, float reading, bool fresh, Measure measure, Draw draw,
                        const char *trend = nullptr) {
  const size_t sensor = page - PM1_PAGE;
  const auto layout = p.layouts[sensor];
  const auto unit = sensor_unit(page);
  char number[24];
  if (!fresh || !std::isfinite(reading)) {
    std::snprintf(number, sizeof(number), "--");
  } else if (page == TEMP_PAGE || page == RH_PAGE) {
    std::snprintf(number, sizeof(number), "%.1f", reading);
  } else {
    std::snprintf(number, sizeof(number), "%.0f", reading);
  }
  auto row = [&](int y, bool large, const std::string &label) {
    const auto line = fit_text_width(label, 152, [&](const std::string &text) { return measure(large, text); });
    draw(y, large, line.c_str());
  };
  if (layout == SENSOR_MINIMAL) {
    row(36, true, number);
    row(87, false, std::string(PAGE_NAMES[page]) + " (" + unit + ")");
    return;
  }
  row(layout == SENSOR_DETAILED ? 11 : 16, false, PAGE_NAMES[page]);
  row(layout == SENSOR_DETAILED ? 28 : 40, true, number);
  std::string context = fresh ? unit : "Reading unavailable";
  if (fresh && trend) context += std::string("  ") + trend;
  row(layout == SENSOR_DETAILED ? 76 : 91, false, context);
  if (layout == SENSOR_DETAILED && p.targets[sensor].hysteresis > 0) {
    const auto range = p.targets[sensor];
    const float scale = page == TEMP_PAGE || page == RH_PAGE ? 0.1f : 1.0f;
    char label[42];
    std::snprintf(label, sizeof(label), "Target %g to %g", range.low * scale, range.high * scale);
    row(96, false, label);
  }
}

}  // namespace esphome::cgdn1_display
