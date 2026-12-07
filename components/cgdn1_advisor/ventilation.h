// ventilation.h - Conflicting-condition-aware ventilation intelligence for CGDN1.
//
// Pure C++ (zero ESPHome dependencies) so host tests compile it with g++.
// Distinguishes indoor measured conditions, outdoor modeled context, and optional
// 24-hour modeled particulate outlook. Never claims outdoor air is medically safe
// solely by comparison and never recommends keeping windows closed indefinitely.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <string>

namespace cgdn1_advisor {

enum class VentState : uint8_t {
  UNAVAILABLE = 0,
  NOT_NEEDED = 1,
  FAVORABLE = 2,
  OPPORTUNITY = 3,
  CAUTION_OUTDOOR_PM = 4,
  CONFLICT_CO2_OUTDOOR_PM = 5,
  BOTH_ELEVATED_PM = 6,
  CONFLICT_THERMAL = 7,
};

enum class OutdoorTrend : uint8_t {
  UNKNOWN = 0,
  IMPROVING = 1,
  STABLE = 2,
  WORSENING = 3,
};

inline const char *vent_state_code(VentState s) {
  switch (s) {
    case VentState::FAVORABLE: return "favorable";
    case VentState::OPPORTUNITY: return "opportunity";
    case VentState::CAUTION_OUTDOOR_PM: return "caution";
    case VentState::CONFLICT_CO2_OUTDOOR_PM: return "conflict_co2_pm";
    case VentState::BOTH_ELEVATED_PM: return "both_pm";
    case VentState::CONFLICT_THERMAL: return "conflict_thermal";
    case VentState::NOT_NEEDED: return "not_needed";
    default: return "unavailable";
  }
}

struct VentilationInputs {
  float co2{NAN};
  float pm25{NAN};
  float pm10{NAN};
  float temp{NAN};
  float humi{NAN};
  bool co2_fresh{false};
  bool pm25_fresh{false};
  bool temp_fresh{false};
  bool humi_fresh{false};
  bool co2_rising_soon{false};

  float co2_target{1000.0f};
  float pm25_target{25.0f};

  float outdoor_pm25{NAN};
  float outdoor_pm10{NAN};
  int outdoor_aqi{-1};
  float outdoor_temp{NAN};
  float outdoor_humi{NAN};
  bool outdoor_fresh{false};

  bool aqi_forecast_valid{false};
  std::array<int16_t, 24> forecast_pm25{};  // -1 when missing
};

struct VentilationAssessment {
  VentState state{VentState::UNAVAILABLE};
  OutdoorTrend outdoor_trend{OutdoorTrend::UNKNOWN};
  int8_t opportunity_in_hours{-1};  // 0 = now, 1..12 = future hour, -1 = none
  float temp_delta_c{NAN};          // outdoor - indoor
  float pm25_diff{NAN};             // indoor - outdoor
  bool conflict{false};
  bool favorable{false};
  std::string headline{"Ventilation unavailable"};
  std::string guidance{"Outdoor data needed for comparison"};
};

class VentilationEngine {
 public:
  static VentilationAssessment evaluate(const VentilationInputs &in) {
    VentilationAssessment out{};

    if (in.temp_fresh && in.outdoor_fresh && std::isfinite(in.temp) && std::isfinite(in.outdoor_temp))
      out.temp_delta_c = in.outdoor_temp - in.temp;
    if (in.pm25_fresh && in.outdoor_fresh && std::isfinite(in.pm25) && std::isfinite(in.outdoor_pm25))
      out.pm25_diff = in.pm25 - in.outdoor_pm25;

    if (in.outdoor_fresh && in.aqi_forecast_valid && std::isfinite(in.outdoor_pm25)) {
      int count = 0;
      float sum_early = 0.0f;
      for (size_t h = 0; h < 6; ++h) {
        if (in.forecast_pm25[h] >= 0) {
          sum_early += static_cast<float>(in.forecast_pm25[h]);
          ++count;
        }
      }
      if (count >= 3) {
        const float avg = sum_early / static_cast<float>(count);
        if (avg <= in.outdoor_pm25 - 8.0f)
          out.outdoor_trend = OutdoorTrend::IMPROVING;
        else if (avg >= in.outdoor_pm25 + 8.0f)
          out.outdoor_trend = OutdoorTrend::WORSENING;
        else
          out.outdoor_trend = OutdoorTrend::STABLE;
      }
      for (int8_t h = 1; h <= 12; ++h) {
        if (in.forecast_pm25[static_cast<size_t>(h)] >= 0 &&
            in.forecast_pm25[static_cast<size_t>(h)] <= 25) {
          out.opportunity_in_hours = h;
          break;
        }
      }
    }

    if (!in.outdoor_fresh || !std::isfinite(in.outdoor_pm25)) {
      out.state = VentState::UNAVAILABLE;
      out.headline = "Outdoor data unavailable";
      out.guidance = (!in.co2_fresh && !in.pm25_fresh)
                         ? "Indoor and outdoor air context missing"
                         : "Outdoor modeled PM2.5 stale or offline; check outdoors directly";
      return out;
    }

    if (!in.co2_fresh && !in.pm25_fresh) {
      out.state = VentState::UNAVAILABLE;
      out.headline = "Indoor sensors not ready";
      out.guidance = "Waiting for fresh indoor CO2 and PM2.5 readings";
      return out;
    }

    const bool indoor_co2_issue = in.co2_fresh && (in.co2 >= in.co2_target * 0.85f || in.co2_rising_soon);
    const bool indoor_pm_issue = in.pm25_fresh && in.pm25 >= in.pm25_target;
    const bool out_pm_high = in.outdoor_pm25 >= 55.0f || in.outdoor_aqi >= 151;
    const bool out_pm_low = in.outdoor_pm25 <= std::min(25.0f, in.pm25_target);
    const bool thermal_extreme = std::isfinite(in.outdoor_temp) && (in.outdoor_temp >= 34.0f || in.outdoor_temp <= 8.0f);

    if (out_pm_low && ((in.co2_fresh && in.co2 >= 750.0f) || indoor_co2_issue || indoor_pm_issue))
      out.opportunity_in_hours = 0;

    // 1. Conflicting: Indoor CO2 elevated/rising AND outdoor PM elevated.
    if (indoor_co2_issue && out_pm_high) {
      out.state = VentState::CONFLICT_CO2_OUTDOOR_PM;
      out.conflict = true;
      out.headline = "Tradeoff: CO2 vs out PM";
      if (out.opportunity_in_hours > 0) {
        char buf[96];
        std::snprintf(buf, sizeof(buf), "Short airing or filter; purifiers do not remove CO2 (cleaner ~%dh)",
                      static_cast<int>(out.opportunity_in_hours));
        out.guidance = buf;
      } else {
        out.guidance = "Short airing or filtered fresh air; purifiers do not remove CO2";
      }
      return out;
    }

    // 2. Both indoor and outdoor particulate pollution elevated.
    if (indoor_pm_issue && out_pm_high) {
      out.state = VentState::BOTH_ELEVATED_PM;
      out.conflict = true;
      out.headline = "Indoor & outdoor PM high";
      out.guidance = "Prefer indoor filtration now; air briefly only if CO2 rises";
      return out;
    }

    // 3. Indoor PM high, outdoor PM comparatively lower.
    if (indoor_pm_issue && out_pm_low && in.outdoor_pm25 + 10.0f < in.pm25) {
      out.state = VentState::FAVORABLE;
      out.favorable = true;
      out.headline = "Outdoor PM is lower";
      out.guidance = "Outdoor modeled PM2.5 is lower than indoors; check thermal comfort";
      return out;
    }

    // 4. CO2 elevated/rising, outdoor PM acceptable, outdoor temp unfavorable.
    if (indoor_co2_issue && thermal_extreme && !out_pm_high) {
      out.state = VentState::CONFLICT_THERMAL;
      out.conflict = true;
      out.headline = "Brief airing advised";
      out.guidance = in.outdoor_temp >= 34.0f
                         ? "Outdoor air is hot; brief cross-ventilation limits heat gain"
                         : "Outdoor air is cold; brief cross-ventilation limits chill";
      return out;
    }

    // 5. CO2 elevated/rising with clean/moderate outdoor PM.
    if (indoor_co2_issue) {
      if (out_pm_low) {
        out.state = VentState::FAVORABLE;
        out.favorable = true;
        out.headline = "Airing looks favorable";
        out.guidance = "Outdoor modeled PM2.5 is relatively low for reducing CO2";
      } else {
        out.state = VentState::CAUTION_OUTDOOR_PM;
        out.headline = "Moderate outdoor PM";
        out.guidance = "Outdoor modeled PM2.5 is moderate; air briefly or filter";
      }
      return out;
    }

    // 6. Proactive favorable ventilation opportunity (CO2 creeping up >= 750 or improving window)
    if (out_pm_low && in.co2_fresh && in.co2 >= 750.0f) {
      out.state = VentState::OPPORTUNITY;
      out.favorable = true;
      out.opportunity_in_hours = 0;
      out.headline = "Ventilation window open";
      out.guidance = "Outdoor modeled PM2.5 is lower; helpful window to refresh CO2";
      return out;
    }

    out.state = VentState::NOT_NEEDED;
    out.headline = "No airing needed now";
    out.guidance = out_pm_high ? "Indoor air within targets; outdoor modeled PM is elevated"
                               : "Current indoor CO2 and PM2.5 are within targets";
    return out;
  }
};

}  // namespace cgdn1_advisor
