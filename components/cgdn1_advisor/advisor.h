// advisor.h - Hysteresis-guarded indoor environmental recommendation engine for CGDN1.
//
// Pure C++ (zero ESPHome dependencies) so host tests compile it directly with g++.
// Combines indoor CO2, PM2.5, Temperature, Humidity, 15-minute trends, sensor freshness,
// sustained-exposure tracking, and optional outdoor PM2.5/Temperature into a prioritized,
// non-flapping recommendation with snooze, cooldowns, and escalation support.
//
// Safety invariants (KI-01):
// - Never interpret NaN, unavailable, stale, or warming-up primary air sensors as GOOD air.
// - Never output misleading OK reassurance when PM2.5 is elevated (e.g. ~46 ug/m3).
// - Never assume outdoor air is clean when outdoor_pm25 is unknown (NaN).
// - Distinguish instantaneous ("now") vs sustained ("15m+") exposure without claiming
//   24-hour health-guideline compliance from a single reading.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <string>

#include "trends.h"
#include "predictor.h"
#include "ventilation.h"
#include "action_tracker.h"

namespace cgdn1_advisor {

enum class Severity : uint8_t {
  UNKNOWN = 0,   // Warming up, incomplete, or stale primary sensors (never reported as GOOD)
  GOOD = 1,      // All primary air sensors fresh and within normal range
  NOTICE = 2,    // Elevated PM2.5/CO2 or thermal/humidity comfort tip
  ADVISORY = 3,  // High CO2 or PM2.5 (triggers interactive advisory popup)
  ALERT = 4,     // Very high CO2 or PM2.5 (breaks snooze/cooldown, urgent popup)
};

inline const char *severity_tag(Severity s) {
  switch (s) {
    case Severity::ALERT:
      return "ALERT";
    case Severity::ADVISORY:
      return "HIGH";
    case Severity::NOTICE:
      return "MOD";
    case Severity::GOOD:
      return "OK";
    default:
      return "WAIT";
  }
}

enum class AdviceCode : uint8_t {
  ALL_GOOD = 0,
  SENSORS_WARMING,
  SENSORS_UNAVAILABLE,
  SENSORS_INCOMPLETE,
  SENSORS_STALE,
  CO2_VERY_HIGH,
  CO2_HIGH,
  CO2_ELEVATED,
  PM25_ALERT,
  PM25_HIGH_CLOSE_WINDOW,
  PM25_HIGH_OPEN_WINDOW,
  PM25_HIGH_PURIFY,
  PM25_ELEVATED,
  TEMP_HIGH,
  TEMP_LOW,
  HUMI_HIGH,
  HUMI_LOW,
  CONFLICT_CO2_OUTDOOR_PM,
  CONFLICT_BOTH_PM,
  ACTION_IN_PROGRESS,
  ACTION_TARGET_REACHED,
  PRED_CO2_APPROACHING,
  PRED_PM25_APPROACHING,
  VENT_OPPORTUNITY,
};

enum class OutdoorAir : uint8_t { UNKNOWN, FAVORABLE, MIXED, HIGH_PM };

struct AdvisorThresholds {
  // CO2 (ppm) — normal < 850, elevated 850..999, high 1000..1499, alert >= 1500
  float co2_elevated_enter{850.0f};
  float co2_elevated_clear{780.0f};
  float co2_high_enter{1000.0f};
  float co2_high_clear{900.0f};
  float co2_alert_enter{1500.0f};
  float co2_alert_clear{1350.0f};

  // PM2.5 (ug/m3, instantaneous) — normal < 25, elevated 25..54, high 55..114, alert >= 115
  // Note: WHO 24-h guideline is 15 ug/m3; US EPA Moderate starts at 12.1 and USG at 35.5.
  // Keeping default elevated enter at 25 ug/m3 ensures ~46 ug/m3 is NEVER labeled OK.
  float pm25_elevated_enter{25.0f};
  float pm25_elevated_clear{20.0f};
  float pm25_high_enter{55.0f};
  float pm25_high_clear{45.0f};
  float pm25_alert_enter{115.0f};
  float pm25_alert_clear{95.0f};

  // Thermal & humidity comfort bands
  float temp_high_enter{29.0f};
  float temp_high_clear{28.0f};
  float temp_low_enter{17.0f};
  float temp_low_clear{18.0f};
  float humi_high_enter{68.0f};
  float humi_high_clear{63.0f};
  float humi_low_enter{28.0f};
  float humi_low_clear{33.0f};

  // Freshness, warmup, sustained-exposure & popup cooldown timers
  uint32_t warmup_ms{65000u};          // SCD40 first cycle is ~60s
  uint32_t stale_ms{180000u};          // Readings older than 3 min treated as stale
  uint32_t sustained_ms{900000u};      // 15 min continuous elevation = sustained exposure
  uint32_t popup_cooldown_ms{900000u}; // 15 min min gap between non-escalating popups
};

struct AdvisorInputs {
  float co2{NAN};
  float pm25{NAN};
  float temp{NAN};
  float humi{NAN};
  // Sensor reading ages in ms (0 = fresh/unknown caller timestamp; > stale_ms = stale).
  uint32_t co2_age_ms{0};
  uint32_t pm25_age_ms{0};
  uint32_t temp_age_ms{0};
  uint32_t humi_age_ms{0};
  // Device uptime (ms) used to distinguish startup warmup from sensor fault.
  uint32_t uptime_ms{120000u};
  // Optional outdoor context (NaN when unavailable; filled by the authenticated API or MQTT).
  float outdoor_pm25{NAN};
  float outdoor_temp{NAN};
  TrendSnapshot trends{};
  PredictionResult prediction{};
  VentilationAssessment ventilation{};
  ActionSnapshot action{};
};

struct Recommendation {
  Severity severity{Severity::UNKNOWN};
  AdviceCode code{AdviceCode::SENSORS_WARMING};
  std::string headline;
  std::string detail;
  const char *guidance{""};
  OutdoorAir outdoor_air{OutdoorAir::UNKNOWN};
  bool snoozed{false};
  bool sustained{false};
  uint8_t tier{6};
  bool predictive{false};
  TrendConfidence confidence{TrendConfidence::NONE};
  PredictionResult prediction{};
  VentilationAssessment ventilation{};
  ActionSnapshot action{};
};

class AdvisorEngine {
 public:
  static constexpr uint32_t DEFAULT_SNOOZE_MS = 30u * 60u * 1000u;  // 30 minutes

  void set_thresholds(const AdvisorThresholds &th) { this->th_ = th; }
  const AdvisorThresholds &thresholds() const { return this->th_; }

  /// Convenience setter for user-configurable PM2.5 elevated & CO2 high thresholds (preserves safe hysteresis).
  void configure_user_thresholds(float pm25_elevated, float co2_high) {
    if (!std::isnan(pm25_elevated)) {
      const float e = std::max(12.0f, std::min(50.0f, pm25_elevated));
      this->th_.pm25_elevated_enter = e;
      this->th_.pm25_elevated_clear = std::max(8.0f, e - 5.0f);
      // Ensure high band stays cleanly above elevated band.
      this->th_.pm25_high_enter = std::max(55.0f, e + 15.0f);
      this->th_.pm25_high_clear = this->th_.pm25_high_enter - 10.0f;
    }
    if (!std::isnan(co2_high)) {
      const float h = std::max(800.0f, std::min(1400.0f, co2_high));
      this->th_.co2_high_enter = h;
      this->th_.co2_high_clear = std::max(700.0f, h - 100.0f);
      this->th_.co2_elevated_enter = std::max(700.0f, h - 150.0f);
      this->th_.co2_elevated_clear = std::max(650.0f, this->th_.co2_elevated_enter - 70.0f);
      this->th_.co2_alert_enter = std::max(1500.0f, h + 300.0f);
      this->th_.co2_alert_clear = this->th_.co2_alert_enter - 150.0f;
    }
  }

  Recommendation evaluate(const AdvisorInputs &in, uint32_t now_ms) {
    const bool co2_stale = !std::isnan(in.co2) && in.co2_age_ms > this->th_.stale_ms;
    const bool pm25_stale = !std::isnan(in.pm25) && in.pm25_age_ms > this->th_.stale_ms;
    const bool temp_stale = !std::isnan(in.temp) && in.temp_age_ms > this->th_.stale_ms;
    const bool humi_stale = !std::isnan(in.humi) && in.humi_age_ms > this->th_.stale_ms;

    const float co2_v = co2_stale ? NAN : in.co2;
    const float pm25_v = pm25_stale ? NAN : in.pm25;
    const float temp_v = temp_stale ? NAN : in.temp;
    const float humi_v = humi_stale ? NAN : in.humi;

    const bool co2_ok = !std::isnan(co2_v);
    const bool pm25_ok = !std::isnan(pm25_v);
    const bool temp_ok = !std::isnan(temp_v);
    const bool humi_ok = !std::isnan(humi_v);

    // Update hysteresis latches independently on fresh values only.
    this->co2_alert_ = latch_high_(this->co2_alert_, co2_v, this->th_.co2_alert_enter, this->th_.co2_alert_clear);
    this->co2_high_ = latch_high_(this->co2_high_, co2_v, this->th_.co2_high_enter, this->th_.co2_high_clear);
    this->co2_elev_ = latch_high_(this->co2_elev_, co2_v, this->th_.co2_elevated_enter, this->th_.co2_elevated_clear);

    this->pm25_alert_ = latch_high_(this->pm25_alert_, pm25_v, this->th_.pm25_alert_enter, this->th_.pm25_alert_clear);
    this->pm25_high_ = latch_high_(this->pm25_high_, pm25_v, this->th_.pm25_high_enter, this->th_.pm25_high_clear);
    this->pm25_elev_ = latch_high_(this->pm25_elev_, pm25_v, this->th_.pm25_elevated_enter, this->th_.pm25_elevated_clear);

    this->temp_high_ = latch_high_(this->temp_high_, temp_v, this->th_.temp_high_enter, this->th_.temp_high_clear);
    this->temp_low_ = latch_low_(this->temp_low_, temp_v, this->th_.temp_low_enter, this->th_.temp_low_clear);
    this->humi_high_ = latch_high_(this->humi_high_, humi_v, this->th_.humi_high_enter, this->th_.humi_high_clear);
    this->humi_low_ = latch_low_(this->humi_low_, humi_v, this->th_.humi_low_enter, this->th_.humi_low_clear);

    // Track continuous elevation duration (instantaneous vs sustained exposure).
    const bool pm25_any = this->pm25_elev_ || this->pm25_high_ || this->pm25_alert_;
    if (pm25_any) {
      if (!this->pm25_elev_active_) {
        this->pm25_elev_active_ = true;
        this->pm25_elev_since_ms_ = now_ms;
      }
    } else {
      this->pm25_elev_active_ = false;
    }
    const bool pm25_sustained = this->pm25_elev_active_ && (now_ms - this->pm25_elev_since_ms_ >= this->th_.sustained_ms);

    const bool co2_any = this->co2_elev_ || this->co2_high_ || this->co2_alert_;
    if (co2_any) {
      if (!this->co2_elev_active_) {
        this->co2_elev_active_ = true;
        this->co2_elev_since_ms_ = now_ms;
      }
    } else {
      this->co2_elev_active_ = false;
    }
    const bool co2_sustained = this->co2_elev_active_ && (now_ms - this->co2_elev_since_ms_ >= this->th_.sustained_ms);

    Recommendation rec{};
    rec.prediction = in.prediction;
    rec.ventilation = in.ventilation;
    rec.action = in.action;
    rec.confidence = in.trends.co2_detail.fresh ? in.trends.co2_detail.confidence : TrendConfidence::NONE;
    char buf[84];
    const bool has_out_pm = in.outdoor_pm25 >= 0.0f && in.outdoor_pm25 <= 1000.0f;
    const bool outdoor_favorable = has_out_pm && in.outdoor_pm25 <= 25.0f;
    const bool outdoor_hazy = has_out_pm && in.outdoor_pm25 >= 55.0f;
    rec.outdoor_air = !has_out_pm ? OutdoorAir::UNKNOWN :
                      outdoor_hazy ? OutdoorAir::HIGH_PM :
                      outdoor_favorable ? OutdoorAir::FAVORABLE : OutdoorAir::MIXED;

    // Tier 1: Actual severe ALERTs, HIGH advisories, elevated NOTICE, or missing/warming/stale sensors
    if (this->co2_alert_) {
      rec.tier = 1;
      rec.severity = Severity::ALERT;
      rec.code = AdviceCode::CO2_VERY_HIGH;
      rec.sustained = co2_sustained;
      rec.headline = "CO2 very high";
      std::snprintf(buf, sizeof(buf), "CO2 %.0f ppm %s", co2_v,
                    in.trends.co2 == TrendDir::RISING ? "(rising)" : (co2_sustained ? "(15m+)" : "(now)"));
      rec.detail = buf;
    } else if (this->pm25_alert_) {
      rec.tier = 1;
      rec.severity = Severity::ALERT;
      rec.code = AdviceCode::PM25_ALERT;
      rec.sustained = pm25_sustained;
      rec.headline = outdoor_hazy ? "Close windows & purify" : "Run air purifier now";
      std::snprintf(buf, sizeof(buf), "PM2.5 %.0f ug/m3 %s", pm25_v, pm25_sustained ? "(sustained)" : "(very high)");
      rec.detail = buf;
    } else if (this->co2_high_) {
      rec.tier = 1;
      rec.severity = Severity::ADVISORY;
      rec.code = AdviceCode::CO2_HIGH;
      rec.sustained = co2_sustained;
      rec.headline = "CO2 high";
      std::snprintf(buf, sizeof(buf), "CO2 %.0f ppm %s", co2_v,
                    in.trends.co2 == TrendDir::RISING ? "(rising)" : (co2_sustained ? "(15m+)" : "(now)"));
      rec.detail = buf;
    } else if (this->pm25_high_) {
      rec.tier = 1;
      rec.severity = Severity::ADVISORY;
      rec.sustained = pm25_sustained;
      if (outdoor_favorable && in.outdoor_pm25 + 15.0f < pm25_v) {
        rec.code = AdviceCode::PM25_HIGH_OPEN_WINDOW;
        rec.headline = "PM2.5 high";
        rec.guidance = "Outdoor PM2.5 is lower. Ventilation may help if other outdoor conditions allow.";
        std::snprintf(buf, sizeof(buf), "PM2.5 %.0f > out %.0f", pm25_v, in.outdoor_pm25);
      } else if (outdoor_hazy) {
        rec.code = AdviceCode::PM25_HIGH_CLOSE_WINDOW;
        rec.headline = "Keep windows shut";
        std::snprintf(buf, sizeof(buf), "PM2.5 %.0f (out %.0f)", pm25_v, in.outdoor_pm25);
      } else {
        rec.code = AdviceCode::PM25_HIGH_PURIFY;
        rec.headline = "Run air purifier";
        std::snprintf(buf, sizeof(buf), "PM2.5 %.0f ug/m3 %s", pm25_v,
                      in.trends.pm25 == TrendDir::RISING ? "(rising)" : (pm25_sustained ? "(15m+)" : "(now)"));
      }
      rec.detail = buf;
    } else if (this->pm25_elev_) {
      rec.tier = 1;
      rec.severity = Severity::NOTICE;
      rec.code = AdviceCode::PM25_ELEVATED;
      rec.sustained = pm25_sustained;
      rec.headline = pm25_sustained ? "PM2.5 elevated (15m+)" : "PM2.5 elevated";
      if (has_out_pm && in.outdoor_pm25 + 10.0f < pm25_v && in.outdoor_pm25 <= 20.0f) {
        std::snprintf(buf, sizeof(buf), "%.0f ug/m3 — out %.0f cleaner", pm25_v, in.outdoor_pm25);
      } else if (has_out_pm && in.outdoor_pm25 >= 35.0f) {
        std::snprintf(buf, sizeof(buf), "%.0f ug/m3 — keep shut/purify", pm25_v);
      } else {
        std::snprintf(buf, sizeof(buf), "%.0f ug/m3 (%s) — consider purifier", pm25_v,
                      pm25_sustained ? "15m+" : "now");
      }
      rec.detail = buf;
    } else if (this->co2_elev_) {
      rec.tier = 1;
      rec.severity = Severity::NOTICE;
      rec.code = AdviceCode::CO2_ELEVATED;
      rec.sustained = co2_sustained;
      rec.headline = "CO2 rising / elevated";
      std::snprintf(buf, sizeof(buf), "CO2 %.0f ppm (%s) — plan air", co2_v,
                    co2_sustained ? "15m+" : "now");
      rec.detail = buf;
    } else if (!co2_ok && !pm25_ok) {
      rec.tier = 1;
      rec.severity = Severity::UNKNOWN;
      if (co2_stale || pm25_stale) {
        rec.code = AdviceCode::SENSORS_STALE;
        rec.headline = "Air data stale";
        rec.detail = "Waiting for fresh sensor data";
      } else if (in.uptime_ms < this->th_.warmup_ms) {
        rec.code = AdviceCode::SENSORS_WARMING;
        rec.headline = "Sensors warming up";
        rec.detail = "CO2 & PM2.5 initializing";
      } else {
        rec.code = AdviceCode::SENSORS_UNAVAILABLE;
        rec.headline = "Air sensors offline";
        rec.detail = "No CO2 or PM2.5 readings";
      }
    } else if (!co2_ok || !pm25_ok) {
      rec.tier = 1;
      rec.severity = Severity::UNKNOWN;
      const char *missing = !co2_ok ? "CO2" : "PM2.5";
      const bool was_stale = (!co2_ok && co2_stale) || (!pm25_ok && pm25_stale);
      if (was_stale) {
        rec.code = AdviceCode::SENSORS_STALE;
        rec.headline = "Partial air data";
        std::snprintf(buf, sizeof(buf), "%s reading stale", missing);
        rec.detail = buf;
      } else if (in.uptime_ms < this->th_.warmup_ms) {
        rec.code = AdviceCode::SENSORS_WARMING;
        rec.headline = "Warming up sensors";
        std::snprintf(buf, sizeof(buf), "%s initializing", missing);
        rec.detail = buf;
      } else {
        rec.code = AdviceCode::SENSORS_INCOMPLETE;
        rec.headline = "Partial air data";
        std::snprintf(buf, sizeof(buf), "%s unavailable", missing);
        rec.detail = buf;
      }
    } else if (this->temp_high_) {
      rec.tier = 1;
      rec.severity = Severity::NOTICE;
      rec.code = AdviceCode::TEMP_HIGH;
      rec.headline = "Room is warm";
      std::snprintf(buf, sizeof(buf), "%.1f C — cool or fan on", temp_v);
      rec.detail = buf;
    } else if (this->temp_low_) {
      rec.tier = 1;
      rec.severity = Severity::NOTICE;
      rec.code = AdviceCode::TEMP_LOW;
      rec.headline = "Room is cool";
      std::snprintf(buf, sizeof(buf), "%.1f C — consider heating", temp_v);
      rec.detail = buf;
    } else if (this->humi_high_) {
      rec.tier = 1;
      rec.severity = Severity::NOTICE;
      rec.code = AdviceCode::HUMI_HIGH;
      rec.headline = "High humidity";
      std::snprintf(buf, sizeof(buf), "%.0f%% RH — dehumidify", humi_v);
      rec.detail = buf;
    } else if (this->humi_low_) {
      rec.tier = 1;
      rec.severity = Severity::NOTICE;
      rec.code = AdviceCode::HUMI_LOW;
      rec.headline = "Air is dry";
      std::snprintf(buf, sizeof(buf), "%.0f%% RH — humidify", humi_v);
      rec.detail = buf;

    // Tier 2: Conflicting ventilation conditions (e.g. CO2 approaching while outdoor PM is high)
    } else if (in.ventilation.conflict &&
               (in.ventilation.state == VentState::CONFLICT_CO2_OUTDOOR_PM ||
                in.ventilation.state == VentState::BOTH_ELEVATED_PM)) {
      rec.tier = 2;
      rec.severity = Severity::NOTICE;
      rec.code = in.ventilation.state == VentState::BOTH_ELEVATED_PM
                     ? AdviceCode::CONFLICT_BOTH_PM
                     : AdviceCode::CONFLICT_CO2_OUTDOOR_PM;
      rec.headline = in.ventilation.headline;
      rec.detail = in.ventilation.guidance;

    // Tier 3: Tracked intervention already in progress (or target reached)
    } else if (in.action.active || in.action.outcome == ActionOutcome::TARGET_REACHED) {
      rec.tier = 3;
      rec.severity = in.action.outcome == ActionOutcome::TARGET_REACHED ? Severity::GOOD : Severity::NOTICE;
      rec.code = in.action.outcome == ActionOutcome::TARGET_REACHED
                     ? AdviceCode::ACTION_TARGET_REACHED
                     : AdviceCode::ACTION_IN_PROGRESS;
      rec.headline = in.action.outcome == ActionOutcome::TARGET_REACHED
                         ? "Action target reached"
                         : action_type_label(in.action.type);
      rec.detail = in.action.summary;
      rec.confidence = in.action.confidence;

    // Tier 4: Approaching threshold prediction (never suppresses Tier 1-3)
    } else if (in.prediction.has_warning()) {
      rec.tier = 4;
      rec.severity = Severity::NOTICE;
      rec.predictive = true;
      rec.confidence = in.prediction.confidence;
      rec.code = in.prediction.metric == PredMetric::PM25
                     ? AdviceCode::PRED_PM25_APPROACHING
                     : AdviceCode::PRED_CO2_APPROACHING;
      std::snprintf(buf, sizeof(buf), "%s ~%u-%um to %.0f", pred_metric_name(in.prediction.metric),
                    unsigned(in.prediction.eta_low_min), unsigned(in.prediction.eta_high_min),
                    in.prediction.target);
      rec.headline = in.prediction.metric == PredMetric::PM25 ? "PM2.5 approaching limit" : "CO2 approaching high";
      rec.detail = buf;
      rec.guidance = "Consider early airing or source check before threshold is crossed.";

    // Tier 5: Comparatively favorable ventilation opportunity
    } else if (in.ventilation.state == VentState::OPPORTUNITY) {
      rec.tier = 5;
      rec.severity = Severity::GOOD;
      rec.code = AdviceCode::VENT_OPPORTUNITY;
      rec.headline = in.ventilation.headline;
      rec.detail = in.ventilation.guidance;

    // Tier 6: All primary sensors fresh & within normal instantaneous bands
    } else {
      rec.tier = 6;
      rec.severity = Severity::GOOD;
      rec.code = AdviceCode::ALL_GOOD;
      rec.headline = "Air looks good";
      if (!temp_ok || !humi_ok) {
        rec.detail = "CO2 & PM2.5 normal (T/RH wait)";
      } else {
        rec.detail = "Current readings normal";
      }
    }

    const bool co2_advisory = this->co2_high_ || this->co2_alert_;
    if (co2_advisory || rec.code == AdviceCode::CO2_ELEVATED) {
      switch (rec.outdoor_air) {
        case OutdoorAir::FAVORABLE:
          rec.guidance = pm25_any && in.outdoor_pm25 < pm25_v
                             ? "Outdoor PM2.5 is lower. Ventilation may help both indoor CO2 and particles."
                             : "Outdoor PM2.5 is relatively low. Ventilation may help lower CO2.";
          break;
        case OutdoorAir::HIGH_PM:
          rec.guidance = "Outdoor PM2.5 is high. Consider filtered fresh air where available to address CO2.";
          break;
        case OutdoorAir::MIXED:
          rec.guidance = "Outdoor PM2.5 warrants caution. Consider filtered fresh air where available.";
          break;
        case OutdoorAir::UNKNOWN:
          rec.guidance = "Outdoor PM2.5 is unavailable. Check outdoor conditions before opening windows.";
          break;
      }
    } else if (pm25_any && !has_out_pm) {
      rec.guidance = "Outdoor PM2.5 is unavailable. Consider indoor filtration and check outdoor conditions.";
    }

    // Clear popup/snooze latches once room returns to GOOD (or UNKNOWN).
    if (rec.severity <= Severity::GOOD) {
      this->snooze_active_ = false;
      this->last_popup_code_ = AdviceCode::ALL_GOOD;
      this->last_popup_severity_ = Severity::UNKNOWN;
    } else if (this->snooze_active_) {
      const bool expired = static_cast<int32_t>(now_ms - this->snooze_until_ms_) >= 0;
      const bool escalated = static_cast<uint8_t>(rec.severity) > static_cast<uint8_t>(this->snooze_severity_);
      if (expired || escalated) {
        this->snooze_active_ = false;
      }
    }

    rec.snoozed = this->snooze_active_;
    this->last_eval_ms_ = now_ms;
    this->current_ = rec;
    return rec;
  }

  void acknowledge(uint32_t now_ms, uint32_t snooze_ms = DEFAULT_SNOOZE_MS) {
    if (this->current_.severity <= Severity::GOOD)
      return;
    this->snooze_active_ = true;
    this->snooze_until_ms_ = now_ms + snooze_ms;
    this->snooze_severity_ = this->current_.severity;
    this->current_.snoozed = true;
  }

  /// Returns true once per new ADVISORY/ALERT episode when not snoozed and outside popup cooldown
  /// (severity escalation above the recent popup severity always overrides cooldown and snooze).
  bool should_popup() const {
    if (this->current_.severity < Severity::ADVISORY || this->current_.snoozed)
      return false;
    const bool episode_escalated =
        static_cast<uint8_t>(this->current_.severity) > static_cast<uint8_t>(this->last_popup_severity_);
    if (this->current_.code == this->last_popup_code_ && !episode_escalated)
      return false;
    const bool in_cooldown = this->has_popped_ && (this->last_eval_ms_ - this->last_popup_ms_ < this->th_.popup_cooldown_ms);
    const bool cooldown_escalated =
        static_cast<uint8_t>(this->current_.severity) > static_cast<uint8_t>(this->last_cooldown_severity_);
    if (in_cooldown && !cooldown_escalated)
      return false;
    return true;
  }

  void mark_popped() {
    this->has_popped_ = true;
    this->last_popup_ms_ = this->last_eval_ms_;
    this->last_popup_code_ = this->current_.code;
    this->last_popup_severity_ = this->current_.severity;
    this->last_cooldown_severity_ = this->current_.severity;
  }

  // Conservative predictive, ventilation, and action notifications (never emergency/urgent,
  // respect snooze, require MEDIUM/HIGH confidence, and enforce bounded cooldowns).
  bool should_notify_prediction(uint32_t now_ms) const {
    if (this->current_.snoozed || this->current_.tier != 4 || !this->current_.prediction.has_warning())
      return false;
    if (this->has_pred_notified_ && (now_ms - this->last_pred_notify_ms_ < 1800000u))  // 30 min cooldown
      return false;
    return this->last_pred_metric_ != this->current_.prediction.metric ||
           (now_ms - this->last_pred_notify_ms_ >= 1800000u);
  }

  void mark_prediction_notified(uint32_t now_ms) {
    this->has_pred_notified_ = true;
    this->last_pred_notify_ms_ = now_ms;
    this->last_pred_metric_ = this->current_.prediction.metric;
  }

  bool should_notify_vent(uint32_t now_ms) const {
    if (this->current_.snoozed || this->current_.severity == Severity::ALERT)
      return false;
    const auto st = this->current_.ventilation.state;
    if (st != VentState::OPPORTUNITY && st != VentState::CONFLICT_CO2_OUTDOOR_PM)
      return false;
    if (this->has_vent_notified_ && st == this->last_vent_state_ &&
        (now_ms - this->last_vent_notify_ms_ < 3600000u))  // 60 min cooldown
      return false;
    return true;
  }

  void mark_vent_notified(uint32_t now_ms) {
    this->has_vent_notified_ = true;
    this->last_vent_notify_ms_ = now_ms;
    this->last_vent_state_ = this->current_.ventilation.state;
  }

  bool should_notify_action() const {
    if (this->current_.snoozed || this->current_.action.id.empty())
      return false;
    const auto out = this->current_.action.outcome;
    if (out != ActionOutcome::TARGET_REACHED && out != ActionOutcome::WORSENING)
      return false;
    if (this->current_.action.id == this->last_action_notify_id_ &&
        out == this->last_action_notify_outcome_)
      return false;
    return true;
  }

  void mark_action_notified() {
    this->last_action_notify_id_ = this->current_.action.id;
    this->last_action_notify_outcome_ = this->current_.action.outcome;
  }

  const Recommendation &current() const { return this->current_; }
  uint32_t snooze_remaining_ms(uint32_t now_ms) const {
    if (!this->snooze_active_) return 0;
    const int32_t rem = static_cast<int32_t>(this->snooze_until_ms_ - now_ms);
    return rem > 0 ? static_cast<uint32_t>(rem) : 0u;
  }

 protected:
  static bool latch_high_(bool prev, float v, float enter_th, float clear_th) {
    if (std::isnan(v))
      return false;
    return prev ? (v >= clear_th) : (v >= enter_th);
  }

  static bool latch_low_(bool prev, float v, float enter_th, float clear_th) {
    if (std::isnan(v))
      return false;
    return prev ? (v <= clear_th) : (v <= enter_th);
  }

  AdvisorThresholds th_{};

  bool co2_alert_{false};
  bool co2_high_{false};
  bool co2_elev_{false};
  bool pm25_alert_{false};
  bool pm25_high_{false};
  bool pm25_elev_{false};
  bool temp_high_{false};
  bool temp_low_{false};
  bool humi_high_{false};
  bool humi_low_{false};

  bool pm25_elev_active_{false};
  uint32_t pm25_elev_since_ms_{0};
  bool co2_elev_active_{false};
  uint32_t co2_elev_since_ms_{0};

  bool snooze_active_{false};
  uint32_t snooze_until_ms_{0};
  Severity snooze_severity_{Severity::UNKNOWN};

  bool has_popped_{false};
  uint32_t last_popup_ms_{0};
  uint32_t last_eval_ms_{0};
  AdviceCode last_popup_code_{AdviceCode::ALL_GOOD};
  Severity last_popup_severity_{Severity::UNKNOWN};
  Severity last_cooldown_severity_{Severity::UNKNOWN};

  bool has_pred_notified_{false};
  uint32_t last_pred_notify_ms_{0};
  PredMetric last_pred_metric_{PredMetric::NONE};
  bool has_vent_notified_{false};
  uint32_t last_vent_notify_ms_{0};
  VentState last_vent_state_{VentState::UNAVAILABLE};
  std::string last_action_notify_id_{};
  ActionOutcome last_action_notify_outcome_{ActionOutcome::IDLE};

  Recommendation current_{};
};

}  // namespace cgdn1_advisor
