#pragma once

#include "text_layout.h"
#include "ui_icons.h"
#include "page_manager.h"
#include "productivity.h"
#include "provider_tag.h"

namespace esphome::cgdn1_display {

inline bool valid_clock_pm25(float value) { return value >= 0.0f && value <= 1000.0f; }

struct ClockDate {
  const char *weekday{""}, *month_day{""}, *numeric{""};
};

// Text and icon callbacks share the production display's page offset and pixel shift.
template<typename Measure, typename Print, typename Plot>
void draw_clock_weather(const ClockDate &date, float temp, int wmo, bool night, int width, int inset,
                        Measure measure, Print print, Plot plot, bool temp_enabled = true,
                        bool icon_enabled = true, int y = 10) {
  const bool fresh = temp >= -40.0f && temp <= 60.0f;
  const bool show_temp = temp_enabled && fresh;
  const bool show_icon = icon_enabled && fresh && wmo >= 0 && wmo <= 99;
  char label[20] = "";
  if (show_temp)
    std::snprintf(label, sizeof(label), "Out %.0f°", temp);
  const int icon_width = show_icon ? (show_temp ? 14 : 12) : 0;
  const int weather_width = icon_width + (show_temp ? measure(label) : 0);
  const int date_width = width - 2 * inset - (weather_width ? weather_width + 6 : 0);
  const char *fitted_date = "";
  for (const char *candidate : {date.weekday, date.month_day, date.numeric}) {
    if (*candidate && measure(candidate) <= date_width) {
      fitted_date = candidate;
      break;
    }
  }
  if (*fitted_date)
    print(weather_width ? inset : width / 2, y, !weather_width, fitted_date);
  const int weather_x = *fitted_date ? width - inset - weather_width : (width - weather_width) / 2;
  if (show_icon)
    draw_ui_icon(weather_icon_for_wmo(wmo, night), weather_x, y, plot);
  if (show_temp)
    print(weather_x + icon_width, y, false, label);
}

struct ClockReadings {
  ClockDate date;
  bool synced{false}, usb{false};
  int daylight{-1};  // -1 when there is no forecast for the current hour
  uint8_t ambient_severity{0};
  int hour{0}, minute{0}, wmo{-1}, aqi{-1};
  float outdoor{NAN}, temperature{NAN}, humidity{NAN}, battery{NAN};
  float co2{NAN}, indoor_pm{NAN}, outdoor_pm{NAN};
  bool show_time{true};
  bool weather_mqtt{false};
  // Outdoor PM2.5 / AQI came from the MQTT publisher (CAMS via Open-Meteo), so name the model.
  bool air_mqtt{false};
  // Null inherits the stored layout. An empty string suppresses the footer.
  const char *summary_footer{nullptr};
};

inline const char *clock_summary_footer(uint8_t footer, const ClockReadings &readings, char (&summary)[48],
                                        float pm1_value, float pm10_value, const char *severity,
                                        const cgdn1_productivity::Engine &engine, uint32_t wall) {
  using namespace cgdn1_productivity;
  if (!footer) return nullptr;
  summary[0] = 0;
  const char *result = summary;
  switch (footer) {
    case 1: case 2: case 3: {
      const bool pm1 = footer == 1, pm10 = footer == 3;
      const float value = pm1 ? pm1_value :
          pm10 ? pm10_value : readings.indoor_pm;
      const char *label = pm1 ? "PM1.0" : pm10 ? "PM10" : "PM2.5";
      if (valid_clock_pm25(value)) std::snprintf(summary, sizeof(summary), "%s %.0f ug/m3", label, value);
      else std::snprintf(summary, sizeof(summary), "%s unavailable", label);
      break;
    }
    case 4:
      std::snprintf(summary, sizeof(summary), "Air: %s", severity);
      break;
    case 5:
      result = readings.usb ? "USB power" : "Battery power";
      break;
    case 6: {
      const Occurrence *next = nullptr;
      uint32_t earliest = UINT32_MAX;
      for (const auto &item : engine.agenda) {
        const auto due = item.disposition == Disposition::Snoozed ? item.snoozed_until : item.due;
        if (item.id[0] && item.category == Category::Reminder && item.disposition < Disposition::Dismissed &&
            wall && item.expires > wall && due < earliest) {
          next = &item;
          earliest = due;
        }
      }
      result = !wall ? "Waiting for local time" :
          next ? next->label.data() : "No cached reminder";
      break;
    }
    case 7: {
      result = "No active session";
      const auto active = [](const Session &s) {
        return s.state == State::Running || s.state == State::Paused || s.state == State::Waiting;
      };
      const Session *session = active(engine.focus) ? &engine.focus : nullptr;
      if (!session)
        for (const auto &timer : engine.timers) if (active(timer)) { session = &timer; break; }
      if (session) {
        std::snprintf(summary, sizeof(summary), "%s %s %lu s",
            session == &engine.focus ? phase_name(engine.phase) : "Timer", state_name(session->state),
            (unsigned long)((session->remaining() + 999) / 1000));
        result = summary;
      }
      break;
    }
  }
  return result;
}

inline bool clock_weather_night(int hour, int daylight) {
  return daylight < 0 ? hour < 6 || hour >= 19 : daylight == 0;
}

/// True when the clock shows only the centred time (Minimal style, nothing on the top, middle or
/// bottom rows). This is the sparse layout that tolerates a wider pixel shift (shift_slack.h).
inline bool clock_minimal_centered(const PageSettings &prefs, const ClockReadings &r) {
  const bool has_top = (prefs.clock_fields & (SHOW_DATE | SHOW_OUTDOOR_TEMP | SHOW_WEATHER_ICON)) != 0;
  const bool temp = (prefs.clock_fields & SHOW_INDOOR_TEMP) && r.temperature >= -40 && r.temperature <= 85;
  const bool humidity = (prefs.clock_fields & SHOW_INDOOR_HUMIDITY) && r.humidity >= 0 && r.humidity <= 100;
  const bool battery = std::isfinite(r.battery) && (prefs.battery_icon == BATTERY_ALWAYS ||
      (!r.usb && (prefs.battery_icon == BATTERY_AUTO || r.battery <= 15)));
  return (prefs.style == MINIMAL_CLOCK) && !has_top && !(temp || humidity || battery) && prefs.bottom_row == NO_ROW;
}
template<typename Measure, typename PeriodInk, typename HeroInk, typename Print, typename PrintHero, typename Plot>
void draw_clock(const PageSettings &prefs, const ClockReadings &r, Measure measure,
                PeriodInk period_ink, HeroInk hero_ink, int baseline_gap,
                Print print, PrintHero print_hero, Plot plot) {
  constexpr int width = 160;
  constexpr int inset = 8, content_width = width - 2 * inset;
  constexpr int weather_inset = 6;
  constexpr int period_gap = 5;
  const auto small = [&](int x, int y, bool center, const char *text) { print(x, y, center, text); };
  const bool has_top = (prefs.clock_fields & (SHOW_DATE | SHOW_OUTDOOR_TEMP | SHOW_WEATHER_ICON)) != 0;
  const bool temp = (prefs.clock_fields & SHOW_INDOOR_TEMP) && r.temperature >= -40 && r.temperature <= 85;
  const bool humidity = (prefs.clock_fields & SHOW_INDOOR_HUMIDITY) && r.humidity >= 0 && r.humidity <= 100;
  const bool battery = std::isfinite(r.battery) && (prefs.battery_icon == BATTERY_ALWAYS ||
      (!r.usb && (prefs.battery_icon == BATTERY_AUTO || r.battery <= 15)));
  const bool has_mid = temp || humidity || battery;
  const bool minimal_center = clock_minimal_centered(prefs, r);
  const int time_y = minimal_center ? 44 : 36;
  // Credit only values that came from the MQTT publisher and are on screen this frame.
  const bool weather_credit = r.synced && r.weather_mqtt && r.outdoor >= -40.0f && r.outdoor <= 60.0f &&
      ((prefs.clock_fields & SHOW_OUTDOOR_TEMP) ||
       ((prefs.clock_fields & SHOW_WEATHER_ICON) && r.wmo >= 0 && r.wmo <= 99));
  const bool air_credit = r.air_mqtt && r.summary_footer == nullptr &&
      ((prefs.bottom_row == PARTICLE_ROW && valid_clock_pm25(r.outdoor_pm)) ||
       (prefs.bottom_row == AQI_ROW && r.aqi >= 0));
  // An empty bottom row holds a normal-size credit; otherwise a small tag sits in the top-left corner.
  const bool footer_credit = weather_credit && prefs.bottom_row == NO_ROW && r.summary_footer == nullptr;
  const char *tag = footer_credit ? nullptr : weather_credit ? TAG_OPEN_METEO
      : air_credit ? TAG_CAMS_OPEN_METEO : nullptr;
  if (tag) draw_provider_tag(4, 4, tag, plot);
  if (r.ambient_severity && !minimal_center) {
    const int radius = r.ambient_severity >= 4 ? 12 : r.ambient_severity >= 2 ? 9 : 6;
    // The long tag reaches the centre, so the severity bar moves below it.
    const int bar_y = tag == TAG_CAMS_OPEN_METEO ? 12 : 5;
    for (int y = bar_y; y < bar_y + 3; ++y)
      for (int x = width / 2 - radius; x < width / 2 + radius; ++x) plot(x, y);
  }

  const auto time_block = [&](const char *time, const char *period) {
    const int suffix = *period ? period_gap + std::max(period_ink("AM").width(), period_ink("PM").width()) : 0;
    // Fix the compression for each font pair and time format so hours and minutes
    // do not resize as the reading changes. The centered block includes the suffix.
    const int scale = std::min(100, (content_width - suffix) * 100 / std::max(1, hero_ink("88:88").width() + 2));
    const auto time_ink = hero_ink(time);
    const int left = (time_ink.left * scale - (time_ink.left < 0 ? 99 : 0)) / 100;
    const int right = (time_ink.right - 1) * scale / 100 + 1;
    const auto period_bounds = *period ? period_ink(period) : TextInkX{};
    const int time_width = right - left;
    const int actual_suffix = *period ? period_gap + period_bounds.width() : 0;
    const int start = (width - time_width - actual_suffix) / 2;
    print_hero(start - left, time_y, scale, time);
    if (*period)
      small(start + time_width + period_gap - period_bounds.left, time_y + baseline_gap, false, period);
  };

  if (r.synced) {
    if (has_top) {
      draw_clock_weather((prefs.clock_fields & SHOW_DATE) ? r.date : ClockDate{}, r.outdoor, r.wmo,
                         clock_weather_night(r.hour, r.daylight), width, weather_inset, measure, small, plot,
                         prefs.clock_fields & SHOW_OUTDOOR_TEMP, prefs.clock_fields & SHOW_WEATHER_ICON, 16);
    }
    char time[12], period[4];
    format_clock_time(r.hour, r.minute, prefs.clock_24h != 0, time, sizeof(time), period, sizeof(period));
    if (r.show_time) time_block(time, period);
  } else if (r.show_time) {
    small(width / 2, 16, true, "Syncing clock...");
    time_block("--:--", "");
  }

  if (has_mid) {
    char temperature[16] = "", relative[12] = "", charge[12] = "";
    if (temp) std::snprintf(temperature, sizeof(temperature), "%.1f°", r.temperature);
    if (humidity) std::snprintf(relative, sizeof(relative), "%.0f%%", r.humidity);
    if (battery) std::snprintf(charge, sizeof(charge), "%.0f%%", std::clamp(r.battery, 0.0f, 100.0f));
    const int wt = temp ? 13 + measure(temperature) : 0;
    const int wh = humidity ? 13 + measure(relative) : 0;
    const int wb = battery ? 13 + measure(charge) : 0;
    const int gap = 12;
    const int row_width = wt + wh + (temp && humidity ? gap : 0);
    int x = std::max(inset, (width - row_width) / 2);
    const int mid_y = 84;
    const auto field = [&](const UiIcon &icon, const char *value, int field_width) {
      if (!field_width) return;
      draw_ui_icon(icon, x, mid_y + 1, plot);
      small(x + 13, mid_y, false, value);
      x += field_width + gap;
    };
    field(UI_ICON_THERMO_SM, temperature, wt);
    field(UI_ICON_DROPLET_SM, relative, wh);
    if (battery) {
      const int battery_x = width - inset - wb;
      draw_ui_icon(UI_ICON_BATTERY_SM, battery_x, 4, plot);
      small(battery_x + 13, 4, false, charge);
    }
  }

  if (r.summary_footer != nullptr) {
    if (*r.summary_footer)
      small(width / 2, 108, true, fit_text_width(r.summary_footer, content_width, measure).c_str());
    return;
  }
  const bool indoor_pm = valid_clock_pm25(r.indoor_pm);
  const bool outdoor_pm = valid_clock_pm25(r.outdoor_pm);
  const bool co2 = std::isfinite(r.co2) && r.co2 >= 0 && r.co2 <= 40000;
  char footer[36] = "";
  if (prefs.bottom_row == PARTICLE_ROW) {
    if (indoor_pm && outdoor_pm) {
      char inside[8], outside[8];
      std::snprintf(inside, sizeof(inside), "%.0f", r.indoor_pm);
      std::snprintf(outside, sizeof(outside), "%.0f", r.outdoor_pm);
      small(44, 100, true, "PM2.5 In");
      small(116, 100, true, r.air_mqtt ? "Out CAMS" : "Out model");
      small(44, 112, true, inside);
      small(116, 112, true, outside);
    } else if (indoor_pm) {
      if (co2) std::snprintf(footer, sizeof(footer), "CO2 %.0f   PM2.5 %.0f", r.co2, r.indoor_pm);
      if (!co2 || measure(footer) > content_width)
        std::snprintf(footer, sizeof(footer), "PM2.5 %.0f", r.indoor_pm);
    } else if (outdoor_pm) {
      std::snprintf(footer, sizeof(footer), "PM2.5 %s %.0f", r.air_mqtt ? "CAMS" : "model", r.outdoor_pm);
    } else if (co2) {
      std::snprintf(footer, sizeof(footer), "CO2 %.0f ppm", r.co2);
    }
  } else if (prefs.bottom_row == CO2_ROW && co2)
    std::snprintf(footer, sizeof(footer), "CO2 %.0f ppm", r.co2);
  else if (prefs.bottom_row == AQI_ROW && r.aqi >= 0)
    std::snprintf(footer, sizeof(footer), "US AQI %s %d", r.air_mqtt ? "CAMS" : "model", r.aqi);
  else if (footer_credit) {
    small(width / 2, 105, true, "Open-Meteo");
    return;
  }
  if (*footer)
    small(width / 2, 108, true, footer);
}

}  // namespace esphome::cgdn1_display
