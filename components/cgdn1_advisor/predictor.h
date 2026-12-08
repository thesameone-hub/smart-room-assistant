// predictor.h - Bounded short-term environmental threshold prediction for CGDN1.
//
// Pure C++ (zero ESPHome dependencies) so host unit tests compile it with g++.
// Prioritizes CO2 approaching the configured advisory threshold, validates sample coverage,
// observation duration, slope magnitude, R2 fit, and short-vs-medium stability, and formats
// approximate ETA ranges rather than artificial precision.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <string>

#include "trends.h"

namespace cgdn1_advisor {

enum class PredictionState : uint8_t {
  NONE = 0,
  INSUFFICIENT_DATA = 1,
  UNSTABLE = 2,
  ALREADY_EXCEEDED = 3,
  APPROACHING = 4,
};

enum class PredMetric : uint8_t {
  NONE = 0,
  CO2 = 1,
  PM25 = 2,
  TEMP = 3,
  HUMI = 4,
};

inline const char *pred_state_code(PredictionState s) {
  switch (s) {
    case PredictionState::APPROACHING: return "approaching";
    case PredictionState::ALREADY_EXCEEDED: return "exceeded";
    case PredictionState::UNSTABLE: return "unstable";
    case PredictionState::INSUFFICIENT_DATA: return "insufficient";
    default: return "none";
  }
}

inline const char *pred_metric_name(PredMetric m) {
  switch (m) {
    case PredMetric::CO2: return "CO2";
    case PredMetric::PM25: return "PM2.5";
    case PredMetric::TEMP: return "Temp";
    case PredMetric::HUMI: return "Humidity";
    default: return "Air";
  }
}

struct PredictionConfig {
  bool enabled{true};
  uint8_t horizon_min{15};  // Valid options: 5, 15, 30 min
};

struct PredictionResult {
  PredictionState state{PredictionState::NONE};
  PredMetric metric{PredMetric::NONE};
  float current{NAN};
  float target{NAN};
  float rate_per_min{NAN};
  float eta_min{NAN};
  uint8_t eta_low_min{0};
  uint8_t eta_high_min{0};
  TrendConfidence confidence{TrendConfidence::NONE};
  std::string summary{"No threshold exceedance expected"};

  bool has_warning() const {
    return this->state == PredictionState::APPROACHING &&
           static_cast<uint8_t>(this->confidence) >= static_cast<uint8_t>(TrendConfidence::MEDIUM);
  }
};

class Predictor {
 public:
  static PredictionResult evaluate_metric(PredMetric metric, const SensorTrend &trend, float target,
                                          uint8_t horizon_min, float min_rate_per_min, bool high_direction = true) {
    PredictionResult r{};
    r.metric = metric;
    r.current = trend.current;
    r.target = target;
    r.rate_per_min = trend.rate_per_min;
    const uint8_t horizon = std::max<uint8_t>(5, std::min<uint8_t>(30, horizon_min));
    const uint8_t min_samples = horizon <= 5 ? 4 : 6;
    const uint16_t min_span_s = horizon <= 5 ? 180 : 360;

    if (!trend.fresh || !std::isfinite(trend.current) || !std::isfinite(target)) {
      r.state = PredictionState::INSUFFICIENT_DATA;
      r.summary = "Insufficient fresh readings";
      return r;
    }

    if (high_direction ? (trend.current >= target) : (trend.current <= target)) {
      r.state = PredictionState::ALREADY_EXCEEDED;
      r.confidence = trend.confidence;
      r.summary = std::string(pred_metric_name(metric)) + " already at target";
      return r;
    }

    if (trend.sample_count < min_samples || trend.span_s < min_span_s || trend.coverage_pct < 70 ||
        !std::isfinite(trend.rate_per_min)) {
      r.state = PredictionState::INSUFFICIENT_DATA;
      r.summary = "Insufficient observation history";
      return r;
    }

    const float signed_rate = high_direction ? trend.rate_per_min : -trend.rate_per_min;
    if (signed_rate < min_rate_per_min) {
      r.state = PredictionState::NONE;
      r.confidence = trend.confidence;
      r.summary = std::string(pred_metric_name(metric)) + " stable or falling";
      return r;
    }

    // Check short-vs-medium slope direction agreement and regression R2 stability.
    const bool short_disagrees = std::isfinite(trend.short_rate_per_min) &&
                                 ((high_direction ? trend.short_rate_per_min : -trend.short_rate_per_min) <=
                                  min_rate_per_min * 0.15f);
    if (trend.r2 < 0.65f || short_disagrees) {
      r.state = PredictionState::UNSTABLE;
      r.confidence = TrendConfidence::LOW;
      r.summary = std::string(pred_metric_name(metric)) + " trend unstable";
      return r;
    }

    const float gap = high_direction ? (target - trend.current) : (trend.current - target);
    const float eta = gap / signed_rate;
    if (!std::isfinite(eta) || eta < 1.0f || eta > static_cast<float>(horizon)) {
      r.state = PredictionState::NONE;
      r.confidence = trend.confidence;
      r.summary = std::string(pred_metric_name(metric)) + " outside prediction window";
      return r;
    }

    r.eta_min = eta;
    const float spread = std::max(1.5f, eta * 0.22f);
    const int lo = std::max(1, static_cast<int>(std::floor(eta - spread)));
    const int hi = std::min(45, std::max(lo + 2, static_cast<int>(std::ceil(eta + spread))));
    r.eta_low_min = static_cast<uint8_t>(lo);
    r.eta_high_min = static_cast<uint8_t>(hi);
    r.state = PredictionState::APPROACHING;
    r.confidence = (trend.r2 >= 0.85f && trend.span_s >= 600 && trend.sample_count >= 8)
                       ? TrendConfidence::HIGH
                       : TrendConfidence::MEDIUM;

    char buf[72];
    std::snprintf(buf, sizeof(buf), "%s rising; ~%u-%um to %.0f", pred_metric_name(metric),
                  unsigned(r.eta_low_min), unsigned(r.eta_high_min), target);
    r.summary = buf;
    return r;
  }

  static PredictionResult evaluate(const TrendSnapshot &trends, float co2_target, float pm25_target,
                                   float temp_high_target, float humi_high_target, const PredictionConfig &cfg) {
    if (!cfg.enabled) {
      PredictionResult off{};
      off.summary = "Predictions paused";
      return off;
    }
    const auto co2_res = evaluate_metric(PredMetric::CO2, trends.co2_detail, co2_target, cfg.horizon_min, 4.0f, true);
    if (co2_res.has_warning())
      return co2_res;

    const auto pm25_res = evaluate_metric(PredMetric::PM25, trends.pm25_detail, pm25_target, cfg.horizon_min, 0.8f, true);
    if (pm25_res.has_warning())
      return pm25_res;

    const auto temp_res = evaluate_metric(PredMetric::TEMP, trends.temp_detail, temp_high_target, cfg.horizon_min, 0.05f, true);
    if (temp_res.state == PredictionState::APPROACHING && temp_res.confidence == TrendConfidence::HIGH)
      return temp_res;

    const auto humi_res = evaluate_metric(PredMetric::HUMI, trends.humi_detail, humi_high_target, cfg.horizon_min, 0.35f, true);
    if (humi_res.state == PredictionState::APPROACHING && humi_res.confidence == TrendConfidence::HIGH)
      return humi_res;

    // Return informative non-warning status for primary CO2 (already exceeded / unstable / insufficient / none).
    return co2_res;
  }
};

}  // namespace cgdn1_advisor
