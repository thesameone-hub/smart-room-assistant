#pragma once

#include "esphome/components/cgdn1_display/text_layout.h"
#include "esphome/components/cgdn1_display/ui_icons.h"
#include "esphome/components/cgdn1_display/page_manager.h"

namespace esphome::cgdn1_display {

inline bool valid_clock_pm25(float value) { return value >= 0.0f && value <= 1000.0f; }

// Text and icon callbacks share the production display's page offset and pixel shift.
template<typename Measure, typename Print, typename Plot>
void draw_clock_weather(const char *date, float temp, int wmo, bool night, int width, int inset,
                        Measure measure, Print print, Plot plot, bool temp_enabled = true,
                        bool icon_enabled = true) {
  const bool fresh = temp >= -40.0f && temp <= 60.0f;
  const bool show_temp = temp_enabled && fresh;
  const bool show_icon = icon_enabled && fresh && wmo >= 0 && wmo <= 99;
  if (!show_temp && !show_icon) {
    if (*date) {
      const auto fitted = fit_text_width(date, width - 2 * inset, measure);
      print(width / 2, 16, true, fitted.c_str());
    }
    return;
  }

  char label[20] = "";
  if (show_temp)
    std::snprintf(label, sizeof(label), "Out %.0f°", temp);
  const int text_x = width - inset - (show_temp ? measure(label) + 2 : 0);
  const int weather_x = show_icon ? text_x - (show_temp ? 14 : 12) : text_x;
  const auto fitted_date = fit_text_width(date, weather_x - inset - 6, measure);
  if (*date)
    print(inset, 16, false, fitted_date.c_str());
  if (show_icon)
    draw_ui_icon(weather_icon_for_wmo(wmo, night), weather_x, 17, plot);
  if (show_temp)
    print(text_x, 16, false, label);
}

inline void format_clock_air(char (&line)[36], float co2, float indoor_pm, float outdoor_pm) {
  if (valid_clock_pm25(indoor_pm) && valid_clock_pm25(outdoor_pm)) {
    std::snprintf(line, sizeof(line), "PM2.5 In %.0f Out %.0f", indoor_pm, outdoor_pm);
    return;
  }
  char co2_text[16] = "--";
  char pm_text[16] = "--";
  if (std::isfinite(co2))
    std::snprintf(co2_text, sizeof(co2_text), "%.0f", co2);
  if (valid_clock_pm25(indoor_pm))
    std::snprintf(pm_text, sizeof(pm_text), "%.0f", indoor_pm);
  if (std::isfinite(co2) || valid_clock_pm25(indoor_pm))
    std::snprintf(line, sizeof(line), "CO2 %s  PM2.5 %s", co2_text, pm_text);
  else
    std::snprintf(line, sizeof(line), "Sensors warming up");
}

struct ClockReadings {
  const char *date{""};
  bool synced{false}, usb{false};
  int hour{0}, minute{0}, wmo{-1}, aqi{-1};
  float outdoor{NAN}, temperature{NAN}, humidity{NAN}, battery{NAN};
  float co2{NAN}, indoor_pm{NAN}, outdoor_pm{NAN};
  bool modeled_weather{false}, modeled_air{false};
};

template<typename Measure, typename MeasureClock, typename Print, typename Plot>
void draw_clock(const PageSettings &prefs, const ClockReadings &r, int inset, Measure measure,
                MeasureClock measure_clock, Print print, Plot plot) {
  constexpr int width = 160;
  const auto small = [&](int x, int y, bool center, const char *text) { print(x, y, center, false, text); };
  if (r.synced) {
    draw_clock_weather((prefs.clock_fields & SHOW_DATE) ? r.date : "", r.outdoor, r.wmo,
                       r.hour < 6 || r.hour >= 19, width, inset, measure, small, plot,
                       prefs.clock_fields & SHOW_OUTDOOR_TEMP, prefs.clock_fields & SHOW_WEATHER_ICON);
    char time[12], period[4];
    format_clock_time(r.hour, r.minute, prefs.clock_24h != 0, time, sizeof(time), period, sizeof(period));
    if (*period) {
      const int tw = measure_clock(time);
      const int start = std::max(inset, (width - tw - 4 - measure(period)) / 2);
      print(start, 34, false, true, time);
      small(start + tw + 4, 62, false, period);
    } else {
      print(width / 2, 34, true, true, time);
    }
  } else {
    small(width / 2, 16, true, "Syncing clock...");
    print(width / 2, 34, true, true, "--:--");
  }

  const bool weather_visible = r.synced && r.modeled_weather &&
      ((prefs.clock_fields & SHOW_OUTDOOR_TEMP) ||
       ((prefs.clock_fields & SHOW_WEATHER_ICON) && r.wmo >= 0 && r.wmo <= 99));
  const bool air_visible = r.modeled_air &&
      ((prefs.bottom_row == AQI_ROW && r.aqi >= 0) ||
       (prefs.bottom_row == PARTICLE_ROW && valid_clock_pm25(r.indoor_pm) && valid_clock_pm25(r.outdoor_pm)));
  const bool has_credit = weather_visible || air_visible;
  const int indoor_y = has_credit ? 80 : 88;

  const bool temp = prefs.clock_fields & SHOW_INDOOR_TEMP;
  const bool humidity = prefs.clock_fields & SHOW_INDOOR_HUMIDITY;
  const bool battery = std::isfinite(r.battery) && (prefs.battery_icon == BATTERY_ALWAYS ||
      (!r.usb && (prefs.battery_icon == BATTERY_AUTO || r.battery <= 15)));
  char temperature[16] = "--°", relative[12] = "--%", charge[12] = "";
  if (r.temperature >= -40 && r.temperature <= 85) std::snprintf(temperature, sizeof(temperature), "%.1f°", r.temperature);
  if (r.humidity >= 0 && r.humidity <= 100) std::snprintf(relative, sizeof(relative), "%.0f%%", r.humidity);
  if (battery) std::snprintf(charge, sizeof(charge), "%.0f%%", std::clamp(r.battery, 0.0f, 100.0f));
  const int wt = temp ? 13 + measure(temperature) : 0;
  const int wh = humidity ? 13 + measure(relative) : 0;
  const int wb = battery ? 13 + measure(charge) : 0;
  const int gap = battery ? 7 : 12;
  const int row_width = wt + wh + wb + gap * std::max(0, temp + humidity + battery - 1);
  int x = std::max(inset, (width - row_width) / 2);
  const auto field = [&](const UiIcon &icon, const char *value, int field_width) {
    if (!field_width) return;
    draw_ui_icon(icon, x, indoor_y + 1, plot);
    small(x + 13, indoor_y, false, value);
    x += field_width + gap;
  };
  field(UI_ICON_THERMO_SM, temperature, wt);
  field(UI_ICON_DROPLET_SM, relative, wh);
  field(UI_ICON_BATTERY_SM, charge, wb);

  char footer[36] = "";
  if (prefs.bottom_row == PARTICLE_ROW)
    format_clock_air(footer, r.co2, r.indoor_pm, r.outdoor_pm);
  else if (prefs.bottom_row == CO2_ROW && std::isfinite(r.co2))
    std::snprintf(footer, sizeof(footer), "CO2 %.0f ppm", r.co2);
  else if (prefs.bottom_row == AQI_ROW && r.aqi >= 0)
    std::snprintf(footer, sizeof(footer), "Outdoor US AQI %d", r.aqi);
  if (*footer)
    small(width / 2, has_credit ? 94 : 107, true, fit_text_width(footer, width - 2 * inset, measure).c_str());
  if (has_credit)
    small(width / 2, 109, true, air_visible ? "Open-Meteo / CAMS" : "Open-Meteo model");
}

}  // namespace esphome::cgdn1_display
