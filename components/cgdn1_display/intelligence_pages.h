// intelligence_pages.h - Pure C++ 160x128 OLED renderers for V0.5 intelligence pages.
//
// Zero ESPHome dependencies so host tests & PNG preview generators execute the exact
// production drawing routines within SAFE_MARGIN >= 2 px and +-2 px pixel shift.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <string>
#include "provider_tag.h"
#include "infra_pages.h"
#if __has_include("esphome/components/cgdn1_advisor/advisor.h")
#include "esphome/components/cgdn1_advisor/advisor.h"
#else
#include "cgdn1_advisor/advisor.h"
#endif

namespace esphome::cgdn1_display {

struct OutlookView {
  bool enabled{true};
  bool ready{false};
  bool stale{false};
  cgdn1_advisor::PredictionState state{cgdn1_advisor::PredictionState::NONE};
  cgdn1_advisor::PredMetric metric{cgdn1_advisor::PredMetric::CO2};
  cgdn1_advisor::TrendConfidence confidence{cgdn1_advisor::TrendConfidence::NONE};
  cgdn1_advisor::TrendDir dir{cgdn1_advisor::TrendDir::UNKNOWN};
  float current{NAN};
  float target{NAN};
  float rate_per_min{NAN};
  uint8_t eta_low_min{0};
  uint8_t eta_high_min{0};
  uint8_t horizon_min{15};
  uint8_t coverage_pct{0};
};

struct VentilationView {
  bool guidance_enabled{true};
  cgdn1_advisor::VentState state{cgdn1_advisor::VentState::UNAVAILABLE};
  cgdn1_advisor::OutdoorTrend outdoor_trend{cgdn1_advisor::OutdoorTrend::UNKNOWN};
  int8_t opportunity_in_hours{-1};
  float co2{NAN};
  float pm25{NAN};
  bool co2_fresh{false};
  bool pm25_fresh{false};
  float outdoor_pm25{NAN};
  int outdoor_aqi{-1};
  float temp_delta_c{NAN};
  bool outdoor_fresh{false};
  bool outdoor_mqtt{false};  // PM2.5 came from the MQTT publisher (CAMS via Open-Meteo)
  std::string headline{"Ventilation"};
  std::string guidance{"Checking conditions"};
};

struct ActionView {
  bool active{false};
  bool recent_visible{false};
  cgdn1_advisor::ActionType type{cgdn1_advisor::ActionType::NONE};
  cgdn1_advisor::ActionOutcome outcome{cgdn1_advisor::ActionOutcome::IDLE};
  cgdn1_advisor::TrendConfidence confidence{cgdn1_advisor::TrendConfidence::NONE};
  uint32_t elapsed_s{0};
  float primary_baseline{NAN};
  float primary_current{NAN};
  float primary_rate_per_min{NAN};
  float pct_change{NAN};
  bool targets_co2{true};
  bool mixed_changes{false};
  uint8_t coverage_pct{0};
};

template <typename MeasureInfo, typename Print>
inline void draw_intel_header(const char *title, const char *tag, MeasureInfo &&m_info, Print &&print) {
  const auto hdr = layout_two_col(title, tag, 160, 6, 6, m_info);
  if (!hdr.left.empty())
    print(hdr.left_x, 18, 0, false, hdr.left.c_str());
  if (!hdr.right.empty())
    print(hdr.right_x, 18, 1, false, hdr.right.c_str());
}

template <typename MeasureInfo, typename MeasureTitle, typename Print, typename Plot>
inline void draw_outlook_page(const OutlookView &v, MeasureInfo &&m_info, MeasureTitle &&m_title,
                              Print &&print, Plot &&plot) {
  using namespace cgdn1_advisor;
  const char *tag = "OK";
  if (!v.enabled) tag = "OFF";
  else if (v.state == PredictionState::APPROACHING)
    tag = v.confidence == TrendConfidence::HIGH ? "HIGH" : "MED";
  else if (v.state == PredictionState::ALREADY_EXCEEDED) tag = "NOW";
  else if (v.state == PredictionState::UNSTABLE) tag = "VAR";
  else if (v.stale || v.state == PredictionState::INSUFFICIENT_DATA) tag = "WAIT";

  draw_intel_header("OUTLOOK", tag, m_info, print);

  const UiIcon &icon = !v.enabled ? UI_ICON_WAITING
                     : (v.state == PredictionState::APPROACHING) ? UI_ICON_ALERT
                     : (v.state == PredictionState::ALREADY_EXCEEDED) ? UI_ICON_WIND
                     : (v.state == PredictionState::INSUFFICIENT_DATA || v.stale) ? UI_ICON_WAITING
                     : (v.state == PredictionState::UNSTABLE) ? UI_ICON_UNKNOWN
                     : UI_ICON_CHECK_CIRCLE;
  draw_ui_icon(icon, 4, 36, plot);

  char line1[48] = "";
  if (!v.enabled) {
    std::snprintf(line1, sizeof(line1), "Predictions off");
  } else if (v.stale || !std::isfinite(v.current)) {
    std::snprintf(line1, sizeof(line1), "Prediction unavailable");
  } else if (v.metric == PredMetric::TEMP) {
    std::snprintf(line1, sizeof(line1), "Temp %.1f°C", v.current);
  } else if (v.metric == PredMetric::HUMI) {
    std::snprintf(line1, sizeof(line1), "Humidity %.0f%%", v.current);
  } else if (v.metric == PredMetric::PM25) {
    std::snprintf(line1, sizeof(line1), "PM2.5 %.0f µg/m³", v.current);
  } else {
    std::snprintf(line1, sizeof(line1), "CO2 %.0f ppm", v.current);
  }
  const int max_w = 132;
  const bool use_title = m_title(line1) <= max_w;
  const std::string l1 = fit_text_width(line1, max_w, use_title ? m_title : m_info);
  print(24, use_title ? 35 : 37, 0, use_title, l1.c_str());

  char line2[56] = "";
  char line3[56] = "";
  char line4[56] = "";
  if (!v.enabled) {
    std::snprintf(line2, sizeof(line2), "Enable in Insights");
    std::snprintf(line3, sizeof(line3), "Horizon: %u min", unsigned(v.horizon_min));
    std::snprintf(line4, sizeof(line4), "Immediate alerts active");
  } else if (v.stale) {
    std::snprintf(line2, sizeof(line2), "Sensor reading stale");
    std::snprintf(line3, sizeof(line3), "Prediction unavailable");
  } else if (v.state == PredictionState::APPROACHING) {
    if (v.eta_low_min == v.eta_high_min)
      std::snprintf(line2, sizeof(line2), "Target in ~%u min", unsigned(v.eta_high_min));
    else
      std::snprintf(line2, sizeof(line2), "Target in ~%u-%u min",
                    unsigned(v.eta_low_min), unsigned(v.eta_high_min));
    std::snprintf(line3, sizeof(line3), "%+.1f/m · %s conf",
                  v.rate_per_min, confidence_label(v.confidence));
    std::snprintf(line4, sizeof(line4), "Target %.0f · air soon", v.target);
  } else if (v.state == PredictionState::ALREADY_EXCEEDED) {
    std::snprintf(line2, sizeof(line2), "Above target (%.0f)", v.target);
    if (std::isfinite(v.rate_per_min))
      std::snprintf(line3, sizeof(line3), "Rate %+.1f/min", v.rate_per_min);
    else
      std::snprintf(line3, sizeof(line3), "Monitoring trend");
    std::snprintf(line4, sizeof(line4), "See Air Assistant");
  } else if (v.state == PredictionState::UNSTABLE) {
    std::snprintf(line2, sizeof(line2), "Trend uncertain");
    std::snprintf(line3, sizeof(line3), "Prediction unavailable");
    std::snprintf(line4, sizeof(line4), "Monitoring stability");
  } else if (v.state == PredictionState::INSUFFICIENT_DATA) {
    std::snprintf(line2, sizeof(line2), "Collecting data");
    std::snprintf(line3, sizeof(line3), "Coverage %u%%", unsigned(v.coverage_pct));
    std::snprintf(line4, sizeof(line4), "Prediction unavailable");
  } else {
    const char *mname = v.metric == PredMetric::PM25 ? "PM2.5" : "CO2";
    std::snprintf(line2, sizeof(line2), "%s %s", mname,
                  v.dir == TrendDir::STABLE ? "stable" : trend_label(v.dir, v.ready));
    std::snprintf(line3, sizeof(line3), "No crossing in %u min", unsigned(v.horizon_min));
    if (std::isfinite(v.rate_per_min))
      std::snprintf(line4, sizeof(line4), "Rate %+.1f/min", v.rate_per_min);
  }
  infra_detail::draw_centered(60, false, line2, m_info, print);
  if (line3[0]) infra_detail::draw_centered(79, false, line3, m_info, print);
  if (line4[0]) infra_detail::draw_centered(98, false, line4, m_info, print);
}

template <typename MeasureInfo, typename MeasureTitle, typename Print, typename Plot>
inline void draw_ventilation_page(const VentilationView &v, MeasureInfo &&m_info, MeasureTitle &&m_title,
                                  Print &&print, Plot &&plot) {
  using namespace cgdn1_advisor;
  draw_intel_header("VENTILATION", "", m_info, print);
  // The line under the value names CAMS; Open-Meteo, which delivers it, goes above the header.
  if (v.outdoor_mqtt && v.outdoor_fresh && std::isfinite(v.outdoor_pm25))
    draw_provider_tag(6, 4, TAG_OPEN_METEO, plot);

  const UiIcon &icon = (v.state == VentState::FAVORABLE || v.state == VentState::OPPORTUNITY)
                           ? UI_ICON_WIND
                           : (v.state == VentState::BOTH_ELEVATED_PM ||
                              v.state == VentState::CONFLICT_CO2_OUTDOOR_PM)
                                 ? UI_ICON_WINDOW_SHUT
                                 : (v.state == VentState::UNAVAILABLE ? UI_ICON_HOURGLASS : UI_ICON_PURIFIER);
  draw_ui_icon(icon, 4, 38, plot);

  const char *oled_hl = v.state == VentState::CONFLICT_CO2_OUTDOOR_PM ? "Air briefly, purify"
                      : v.state == VentState::BOTH_ELEVATED_PM ? "Keep shut; purify"
                      : v.state == VentState::OPPORTUNITY ? "Good time to air"
                      : v.headline.c_str();
  const bool use_title = m_title(oled_hl) <= 132;
  const std::string hl = fit_text_width(oled_hl, 132, use_title ? m_title : m_info);
  print(24, use_title ? 37 : 39, 0, use_title, hl.c_str());

  char indoor[40] = "Indoor PM2.5 waiting";
  char outdoor[40] = "Outdoor PM2.5 unavailable";
  char context[40] = "";
  if (v.pm25_fresh && std::isfinite(v.pm25))
    std::snprintf(indoor, sizeof(indoor), "Indoor PM2.5 %.0f µg/m³", v.pm25);
  if (v.outdoor_fresh && std::isfinite(v.outdoor_pm25))
    std::snprintf(outdoor, sizeof(outdoor), "Outdoor PM2.5 ~%.0f", v.outdoor_pm25);
  if (v.co2_fresh && std::isfinite(v.co2))
    std::snprintf(context, sizeof(context), "CO2 %.0f ppm", v.co2);
  else if (v.opportunity_in_hours > 0)
    std::snprintf(context, sizeof(context), "Better in about %d h", int(v.opportunity_in_hours));
  else if (!v.guidance_enabled)
    std::snprintf(context, sizeof(context), "Ventilation hints paused");
  infra_detail::draw_centered(58, false, indoor, m_info, print);
  infra_detail::draw_centered(73, false, outdoor, m_info, print);
  if (v.outdoor_fresh && std::isfinite(v.outdoor_pm25))
    infra_detail::draw_centered(88, false, v.outdoor_mqtt ? "CAMS model (µg/m³)" : "Model estimate (µg/m³)", m_info, print);
  if (context[0])
    infra_detail::draw_centered(103, false, context, m_info, print);
}

template <typename MeasureInfo, typename MeasureTitle, typename Print, typename Plot>
inline void draw_action_page(const ActionView &v, MeasureInfo &&m_info, MeasureTitle &&m_title,
                             Print &&print, Plot &&plot) {
  using namespace cgdn1_advisor;
  char tag[12] = "IDLE";
  if (v.active) {
    const unsigned mins = static_cast<unsigned>(v.elapsed_s / 60u);
    std::snprintf(tag, sizeof(tag), "%um", mins);
  } else if (v.recent_visible) {
    std::snprintf(tag, sizeof(tag), v.outcome == ActionOutcome::CANCELLED ? "CANC" : "DONE");
  }
  draw_intel_header("ACTION", tag, m_info, print);

  const UiIcon &icon = (!v.active && !v.recent_visible) ? UI_ICON_WAITING
                     : (v.outcome == ActionOutcome::TARGET_REACHED || v.outcome == ActionOutcome::IMPROVING)
                           ? UI_ICON_CHECK_CIRCLE
                     : (v.outcome == ActionOutcome::WORSENING) ? UI_ICON_ALERT
                     : (v.outcome == ActionOutcome::CANCELLED) ? UI_ICON_FAILURE
                     : (v.type == ActionType::PURIFIER_START || v.type == ActionType::SOURCE_REDUCED)
                           ? UI_ICON_PURIFIER
                     : (v.type == ActionType::VENTILATION_START) ? UI_ICON_WIND
                     : UI_ICON_WAITING;
  draw_ui_icon(icon, 4, 36, plot);

  const char *title = (!v.active && !v.recent_visible) ? "No active tracking" : action_type_label(v.type);
  const bool use_title = m_title(title) <= 132;
  const std::string tl = fit_text_width(title, 132, use_title ? m_title : m_info);
  print(24, use_title ? 35 : 37, 0, use_title, tl.c_str());

  char line2[56] = "";
  char line3[56] = "";
  char line4[56] = "";
  if (!v.active && !v.recent_visible) {
    std::snprintf(line2, sizeof(line2), "Start from dashboard.");
  } else {
    const char *mname = v.targets_co2 ? "CO2" : "PM2.5";
    const char *unit = v.targets_co2 ? "ppm" : "µg/m³";
    if (std::isfinite(v.primary_baseline) && std::isfinite(v.primary_current)) {
      if (std::isfinite(v.pct_change)) {
        std::snprintf(line2, sizeof(line2), "%s %.0f→%.0f (%+.0f%%)", mname, v.primary_baseline,
                      v.primary_current, v.pct_change);
      } else {
        std::snprintf(line2, sizeof(line2), "%s %.0f→%.0f %s", mname, v.primary_baseline,
                      v.primary_current, unit);
      }
    } else {
      std::snprintf(line2, sizeof(line2), "Baseline pending");
    }
    const char *out_lbl = v.outcome == ActionOutcome::CANCELLED ? "Cancelled"
                        : v.outcome == ActionOutcome::INCONCLUSIVE ? "Inconclusive"
                        : v.outcome == ActionOutcome::WORSENING ? "Worsening"
                        : v.outcome == ActionOutcome::IMPROVING ? "Improving"
                        : v.outcome == ActionOutcome::TARGET_REACHED ? "Target reached"
                        : action_outcome_label(v.outcome);
    std::snprintf(line3, sizeof(line3), "Observed: %s", out_lbl);
    if (v.mixed_changes) {
      std::snprintf(line4, sizeof(line4), "CO2 & PM moved apart");
    } else if (std::isfinite(v.primary_rate_per_min)) {
      std::snprintf(line4, sizeof(line4), "Rate %+.1f/m · %s conf",
                    v.primary_rate_per_min, confidence_label(v.confidence));
    } else {
      std::snprintf(line4, sizeof(line4), "Confidence: %s", confidence_label(v.confidence));
    }
  }
  infra_detail::draw_centered(62, false, line2, m_info, print);
  if (line3[0]) infra_detail::draw_centered(81, false, line3, m_info, print);
  if (line4[0]) infra_detail::draw_centered(100, false, line4, m_info, print);
}

}  // namespace esphome::cgdn1_display
