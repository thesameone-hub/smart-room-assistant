// Include guard, not #pragma once: the MQTT build holds two copies of this header
// (esphome.includes and the cgdn1_display component).
#ifndef CGDN1_BRIEFING_H
#define CGDN1_BRIEFING_H

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <string_view>

namespace cgdn1_briefing {

constexpr size_t MAX_LINES = 3;
constexpr size_t MAX_LINE_LEN = 22;

struct AirSummary {
  bool fresh{false};
  uint16_t co2_min{0};
  uint16_t co2_max{0};
  float pm25_max{NAN};
  float temp_c{NAN};
  uint8_t alerts{0};
};

struct ForecastSummary {
  bool fresh{false};
  int8_t low_c{0};
  int8_t high_c{0};
  uint8_t rain_pct{255};  // 255 = unknown
};

struct NextEvent {
  bool present{false};
  bool all_day{false};
  uint8_t hour{0};
  uint8_t minute{0};
  std::array<char, 25> title{};
};

struct BriefingInput {
  AirSummary air{};
  ForecastSummary forecast{};
  bool calendar_fresh{false};
  NextEvent next_event{};
  uint8_t pending_reminders{0};
};

struct Briefing {
  std::array<std::array<char, MAX_LINE_LEN + 1>, MAX_LINES> lines{};
  uint8_t line_count{0};

  std::string body() const {
    std::string out;
    for (uint8_t i = 0; i < line_count && i < MAX_LINES; ++i) {
      if (i > 0) out += '\n';
      out += lines[i].data();
    }
    return out;
  }
};

namespace detail {

inline void put_line(Briefing &b, std::string_view text) {
  if (b.line_count >= MAX_LINES) return;
  auto &dst = b.lines[b.line_count++];
  dst.fill(0);
  const size_t n = std::min<size_t>(text.size(), MAX_LINE_LEN);
  for (size_t i = 0; i < n; ++i) {
    const unsigned char c = static_cast<unsigned char>(text[i]);
    dst[i] = (c >= 0x20 && c <= 0x7e) ? static_cast<char>(c) : ' ';
  }
}

inline int clamp_int(int v, int lo, int hi) {
  return v < lo ? lo : (v > hi ? hi : v);
}

inline void format_air(Briefing &b, const AirSummary &air, bool overnight) {
  if (!air.fresh) {
    put_line(b, overnight ? "Night air: unknown" : "Air: unknown");
    return;
  }
  char buf[32]{};
  const int lo = clamp_int(air.co2_min, 0, 9999);
  const int hi = clamp_int(air.co2_max, lo, 9999);
  const bool has_pm = std::isfinite(air.pm25_max) && air.pm25_max >= 0.0f;
  const bool has_t = std::isfinite(air.temp_c) && air.temp_c >= -40.0f && air.temp_c <= 85.0f;
  const int pm = has_pm ? clamp_int(static_cast<int>(std::lround(air.pm25_max)), 0, 999) : -1;
  const int tc = has_t ? clamp_int(static_cast<int>(std::lround(air.temp_c)), -40, 85) : 0;

  if (air.alerts > 0) {
    const int al = clamp_int(air.alerts, 1, 99);
    if (has_pm) std::snprintf(buf, sizeof(buf), "CO2 %d P%d !%d", hi, pm, al);
    else std::snprintf(buf, sizeof(buf), "CO2 %d-%d !%d", lo, hi, al);
  } else if (has_pm && has_t) {
    std::snprintf(buf, sizeof(buf), "CO2 %d-%d P%d %dC", lo, hi, pm, tc);
    if (std::strlen(buf) > MAX_LINE_LEN)
      std::snprintf(buf, sizeof(buf), "CO2 %d P%d %dC", hi, pm, tc);
  } else if (has_t) {
    std::snprintf(buf, sizeof(buf), "CO2 %d-%d %dC", lo, hi, tc);
  } else if (has_pm) {
    std::snprintf(buf, sizeof(buf), "CO2 %d-%d P%d", lo, hi, pm);
  } else {
    std::snprintf(buf, sizeof(buf), "CO2 %d-%d ppm", lo, hi);
  }
  put_line(b, buf);
}

inline void format_forecast(Briefing &b, const ForecastSummary &fc, bool overnight) {
  if (!fc.fresh) {
    put_line(b, overnight ? "Forecast: unknown" : "Out: unknown");
    return;
  }
  char buf[32]{};
  const int lo = clamp_int(fc.low_c, -40, 60);
  const int hi = clamp_int(fc.high_c, lo, 60);
  const char *tag = overnight ? "Tmrw" : "Out";
  if (fc.rain_pct <= 100)
    std::snprintf(buf, sizeof(buf), "%s %d-%dC %u%%", tag, lo, hi, static_cast<unsigned>(fc.rain_pct));
  else
    std::snprintf(buf, sizeof(buf), "%s %d-%dC", tag, lo, hi);
  put_line(b, buf);
}

inline void format_schedule(Briefing &b, const BriefingInput &in, bool overnight) {
  char buf[40]{};
  const unsigned rem = std::min<unsigned>(in.pending_reminders, 99u);
  if (!in.calendar_fresh) {
    if (rem > 0) std::snprintf(buf, sizeof(buf), "Cal unknown, %u rem", rem);
    else std::snprintf(buf, sizeof(buf), "Cal: unknown");
    put_line(b, buf);
    return;
  }
  if (!in.next_event.present) {
    if (rem > 0) std::snprintf(buf, sizeof(buf), "No events, %u rem", rem);
    else std::snprintf(buf, sizeof(buf), overnight ? "No events, 0 rem" : "Clear day, 0 rem");
    put_line(b, buf);
    return;
  }
  const char *title = in.next_event.title[0] ? in.next_event.title.data() : "Event";
  if (in.next_event.all_day) {
    std::snprintf(buf, sizeof(buf), overnight ? "Next AllDay %s" : "AllDay %s", title);
  } else {
    const unsigned hh = std::min<unsigned>(in.next_event.hour, 23u);
    const unsigned mm = std::min<unsigned>(in.next_event.minute, 59u);
    std::snprintf(buf, sizeof(buf), overnight ? "Next %02u:%02u %s" : "%02u:%02u %s", hh, mm, title);
  }
  if (rem > 0) {
    char suffix[8]{};
    std::snprintf(suffix, sizeof(suffix), " +%u", rem);
    const size_t slen = std::strlen(suffix);
    const size_t max_head = MAX_LINE_LEN > slen ? MAX_LINE_LEN - slen : 0;
    std::string line(buf);
    if (line.size() > max_head) line.resize(max_head);
    line += suffix;
    put_line(b, line);
  } else {
    put_line(b, buf);
  }
}

}  // namespace detail

inline Briefing morning_briefing(const BriefingInput &in) {
  Briefing b;
  detail::format_air(b, in.air, false);
  detail::format_forecast(b, in.forecast, false);
  detail::format_schedule(b, in, false);
  return b;
}

inline Briefing overnight_briefing(const BriefingInput &in) {
  Briefing b;
  detail::format_air(b, in.air, true);
  detail::format_forecast(b, in.forecast, true);
  detail::format_schedule(b, in, true);
  return b;
}

// RAM-only daily gate (zero NVS keys); ensures at most one briefing message
// per local calendar day via cgdn1_notify::Queue.
struct DailyBriefingGate {
  uint32_t last_daily_day{0};
  uint32_t last_morning_day{0};
  uint32_t last_overnight_day{0};

  bool allow_daily(uint32_t local_day) {
    if (!local_day || local_day == last_daily_day) return false;
    last_daily_day = local_day;
    return true;
  }

  bool allow_morning(uint32_t local_day) {
    if (!local_day || local_day == last_morning_day) return false;
    last_morning_day = local_day;
    return true;
  }

  bool allow_overnight(uint32_t local_day) {
    if (!local_day || local_day == last_overnight_day) return false;
    last_overnight_day = local_day;
    return true;
  }
};

// Maps daily_briefing_hour select index: 0 = Off (-1), 1..24 = local hour 0..23.
inline int briefing_target_hour(size_t select_index) {
  return (select_index >= 1 && select_index <= 24) ? static_cast<int>(select_index - 1) : -1;
}

inline bool is_overnight_hour(uint8_t hour) {
  return hour >= 18;
}

// RAM-only rolling air-quality summary tracker for daily briefings (zero NVS).
struct NightAirTracker {
  uint32_t day{0};
  uint32_t last_sample_ms{0};
  bool has_co2{false};
  uint16_t co2_min{0};
  uint16_t co2_max{0};
  float pm25_max{NAN};
  float temp_c{NAN};
  uint8_t alerts{0};
  bool prev_alert{false};

  void reset_if_new_day(uint32_t local_day) {
    if (!local_day || local_day == day) return;
    day = local_day;
    has_co2 = false;
    co2_min = 0;
    co2_max = 0;
    pm25_max = NAN;
    temp_c = NAN;
    alerts = 0;
    prev_alert = false;
  }

  void record(uint32_t now_ms, float co2_ppm, float pm25_ug, float indoor_c, bool alert_active) {
    bool any = false;
    if (std::isfinite(co2_ppm) && co2_ppm >= 250.0f && co2_ppm <= 40000.0f) {
      const uint16_t v = static_cast<uint16_t>(std::lround(co2_ppm));
      if (!has_co2) {
        co2_min = co2_max = v;
        has_co2 = true;
      } else {
        if (v < co2_min) co2_min = v;
        if (v > co2_max) co2_max = v;
      }
      any = true;
    }
    if (std::isfinite(pm25_ug) && pm25_ug >= 0.0f && pm25_ug <= 1000.0f) {
      if (!std::isfinite(pm25_max) || pm25_ug > pm25_max) pm25_max = pm25_ug;
      any = true;
    }
    if (std::isfinite(indoor_c) && indoor_c >= -40.0f && indoor_c <= 85.0f) {
      temp_c = indoor_c;
      any = true;
    }
    if (alert_active && !prev_alert && alerts < 99) ++alerts;
    prev_alert = alert_active;
    if (any) last_sample_ms = now_ms ? now_ms : 1u;
  }

  AirSummary summary(uint32_t now_ms, uint32_t max_age_ms = 1800000u) const {
    AirSummary out;
    if (!has_co2 || !last_sample_ms || (now_ms - last_sample_ms) >= max_age_ms) return out;
    out.fresh = true;
    out.co2_min = co2_min;
    out.co2_max = co2_max;
    out.pm25_max = pm25_max;
    out.temp_c = temp_c;
    out.alerts = alerts;
    return out;
  }
};

}  // namespace cgdn1_briefing

#endif  // CGDN1_BRIEFING_H
