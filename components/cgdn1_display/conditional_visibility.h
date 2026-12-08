#pragma once

#include <cmath>
#include "page_manager.h"

namespace esphome::cgdn1_display {

// Host-tested policy for future per-sensor configuration. Callers supply freshness,
// warm-up state and user targets. This policy has no preference or sensor side effects.
enum class VisibilityMode : uint8_t { ALWAYS, OUTSIDE_TARGET, HIDDEN };

struct SensorTarget {
  float low;
  float high;
  float hysteresis;
  bool one_sided{false};

  bool valid() const {
    return std::isfinite(low) && std::isfinite(high) && std::isfinite(hysteresis) &&
           low < high && hysteresis > 0 &&
           (this->one_sided ? (low >= 0 && hysteresis < (high - low)) : hysteresis < (high - low) / 2);
  }
};

class SensorVisibility {
 public:
  bool update(VisibilityMode mode, const SensorTarget &target, float value,
              bool fresh, bool warming_up, uint32_t now,
              uint32_t sample_timestamp = 0, bool require_second_sample = false) {
    if (mode != VisibilityMode::OUTSIDE_TARGET || !fresh || warming_up ||
        !std::isfinite(value) || !target.valid()) {
      this->visible_ = mode != VisibilityMode::HIDDEN;
      this->pending_ = false;
      this->attention_ = false;
      return this->visible_;
    }
    const bool low_ok = target.one_sided ? (value >= target.low) : (value >= target.low + target.hysteresis);
    const bool recovered = low_ok && value <= target.high - target.hysteresis;
    const int8_t direction = value < target.low ? -1 : value > target.high ? 1 : 0;
    const bool entering_or_flip = direction != 0 && (!this->attention_ || direction != this->active_side_);
    if (!entering_or_flip && !(this->visible_ && recovered)) {
      this->pending_ = false;
      return this->visible_;
    }
    if (!this->pending_ || this->direction_ != direction) {
      this->since_ = now;
      this->sample_ = sample_timestamp;
      this->direction_ = direction;
      this->pending_ = true;
    } else if (now - this->since_ >= (direction ? 30000u : 60000u) &&
               (!require_second_sample || this->sample_ != sample_timestamp)) {
      this->visible_ = direction != 0;
      this->attention_ = this->visible_;
      this->active_side_ = direction;
      this->pending_ = false;
    }
    return this->visible_;
  }

  bool attention() const { return this->attention_; }
  int8_t active_side() const { return this->active_side_; }
  bool pending() const { return this->pending_; }

 private:
  bool visible_{true};
  bool pending_{false};
  bool attention_{false};
  int8_t direction_{0};
  int8_t active_side_{0};
  uint32_t since_{0};
  uint32_t sample_{0};
};

// Signed severity tiers for sensor dismissal/resurface (pure, zero heap, rollover-safe):
// 0 = in target band, +1/+2/+3 = above target escalating, -1/-2 = below target escalating.
// Outward/opposite-side transitions require 30 s + 2 samples; inward recovery requires 60 s + 2 samples.
struct SensorTiers {
  SensorTarget band{};
  float hi2{0}, hi2_hyst{0};
  float hi3{0}, hi3_hyst{0};
  float lo2{0}, lo2_hyst{0};
  bool has_hi2{false}, has_hi3{false}, has_lo2{false};
};

class SensorTierTracker {
 public:
  int8_t update(const SensorTiers &t, float value, bool fresh, uint32_t now, uint32_t sample_ts = 0,
                bool require_second_sample = false) {
    if (!fresh || !std::isfinite(value) || !t.band.valid()) return this->tier_;
    const int8_t raw = classify_(t, value, this->tier_);
    if (raw == this->tier_) {
      this->pending_ = false;
      return this->tier_;
    }
    const bool outward =
        (raw != 0 && this->tier_ == 0) ||
        (raw != 0 && this->tier_ != 0 && ((raw > 0) != (this->tier_ > 0))) ||
        (std::abs(raw) > std::abs(this->tier_));
    const uint32_t hold_ms = outward ? 30000u : 60000u;
    if (!this->pending_ || this->cand_ != raw) {
      this->pending_ = true;
      this->cand_ = raw;
      this->since_ = now;
      this->sample_ = sample_ts;
    } else if (now - this->since_ >= hold_ms && (!require_second_sample || this->sample_ != sample_ts)) {
      this->tier_ = raw;
      this->pending_ = false;
    }
    return this->tier_;
  }

  int8_t tier() const { return this->tier_; }
  void reset() { *this = {}; }

 private:
  static int8_t classify_(const SensorTiers &t, float v, int8_t cur) {
    // High side (+3 -> +2 -> +1) with hysteresis on downward crossings.
    if (t.has_hi3 && (cur >= 3 ? v > t.hi3 - t.hi3_hyst : v > t.hi3)) return 3;
    if (t.has_hi2 && (cur >= 2 ? v > t.hi2 - t.hi2_hyst : v > t.hi2)) return 2;
    if (cur >= 1 ? v > t.band.high - t.band.hysteresis : v > t.band.high) return 1;
    // Low side (-2 -> -1) for two-sided sensors (Temperature / Humidity).
    if (!t.band.one_sided) {
      if (t.has_lo2 && (cur <= -2 ? v < t.lo2 + t.lo2_hyst : v < t.lo2)) return -2;
      if (cur <= -1 ? v < t.band.low + t.band.hysteresis : v < t.band.low) return -1;
    }
    return 0;
  }

  int8_t tier_{0};
  int8_t cand_{0};
  bool pending_{false};
  uint32_t since_{0};
  uint32_t sample_{0};
};

constexpr uint32_t CONDITIONAL_SENSOR_MASK = (1u << (RH_PAGE + 1)) - (1u << PM1_PAGE);

inline PageSettings effective_page_settings(PageSettings configured, uint32_t unmet_conditions) {
  constexpr uint32_t FILTERABLE = CONDITIONAL_SENSOR_MASK | (1u << ASSISTANT_PAGE) |
                                  (1u << FORECAST_PAGE) | CONDITIONAL_INFRA_MASK |
                                  CONDITIONAL_INTEL_MASK | PRODUCTIVITY_MASK;
  configured.page_mask &= ~(unmet_conditions & FILTERABLE);
  configured.rotation_mask &= configured.page_mask;
  if (!(configured.page_mask & (1u << configured.home_page)))
    configured.home_page = configured.page_mask & (1u << CLOCK_PAGE) ? CLOCK_PAGE : INFO_PAGE;
  return configured;
}

}  // namespace esphome::cgdn1_display
