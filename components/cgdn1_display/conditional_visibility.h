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

  bool valid() const {
    return std::isfinite(low) && std::isfinite(high) && std::isfinite(hysteresis) &&
           low < high && hysteresis > 0 && hysteresis < (high - low) / 2;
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
    const bool recovered = value >= target.low + target.hysteresis &&
                           value <= target.high - target.hysteresis;
    const int8_t direction = value < target.low ? -1 : value > target.high ? 1 : 0;
    if (!(direction != 0 && !this->attention_) && !(this->visible_ && recovered)) {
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
      this->pending_ = false;
    }
    return this->visible_;
  }

  bool attention() const { return this->attention_; }
  bool pending() const { return this->pending_; }

 private:
  bool visible_{true};
  bool pending_{false};
  bool attention_{false};
  int8_t direction_{0};
  uint32_t since_{0};
  uint32_t sample_{0};
};

constexpr uint16_t CONDITIONAL_SENSOR_MASK = (1u << (RH_PAGE + 1)) - (1u << PM1_PAGE);

inline PageSettings effective_page_settings(PageSettings configured, uint16_t unmet_conditions) {
  constexpr uint16_t FILTERABLE = CONDITIONAL_SENSOR_MASK | (1u << ASSISTANT_PAGE) |
                                  (1u << FORECAST_PAGE) | CONDITIONAL_INFRA_MASK;
  configured.page_mask &= ~(unmet_conditions & FILTERABLE);
  configured.rotation_mask &= configured.page_mask;
  if (!(configured.page_mask & (1u << configured.home_page)))
    configured.home_page = configured.page_mask & (1u << CLOCK_PAGE) ? CLOCK_PAGE : INFO_PAGE;
  return configured;
}

}  // namespace esphome::cgdn1_display
