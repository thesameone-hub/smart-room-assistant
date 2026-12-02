#pragma once
// Pure C++ bounded I2C bus recovery policy (evaluated from noxend/qingping-cgdn1
// drivers/touch_bus.c and sensors/sensors.c). No ESPHome/IDF includes.

#include <cstdint>

namespace cgdn1_bus {

// Sensor bus (I2C0): only trigger a hardware bus reset after ALL monitored sensors
// have produced zero valid readings for SILENT_MS while respecting COOLDOWN_MS.
class SensorBusGuard {
 public:
  static constexpr uint32_t DEFAULT_SILENT_MS = 180000u;   // 3 min total bus silence
  static constexpr uint32_t DEFAULT_COOLDOWN_MS = 60000u;  // >= 60 s between resets

  explicit SensorBusGuard(uint32_t silent_ms = DEFAULT_SILENT_MS, uint32_t cooldown_ms = DEFAULT_COOLDOWN_MS)
      : silent_ms_(silent_ms), cooldown_ms_(cooldown_ms) {}

  void note_activity(uint32_t now_ms) {
    this->last_activity_ms_ = now_ms;
    this->activity_seen_ = true;
  }

  bool poll_reset_needed(uint32_t now_ms) {
    if (!this->started_) {
      this->started_ = true;
      this->last_activity_ms_ = now_ms;
      return false;
    }
    if (now_ms - this->last_activity_ms_ < this->silent_ms_)
      return false;
    if (this->reset_count_ > 0 && now_ms - this->last_reset_ms_ < this->cooldown_ms_)
      return false;
    this->last_reset_ms_ = now_ms;
    this->reset_count_++;
    return true;
  }

  uint32_t reset_count() const { return this->reset_count_; }
  bool activity_seen() const { return this->activity_seen_; }

 private:
  uint32_t silent_ms_;
  uint32_t cooldown_ms_;
  uint32_t last_activity_ms_{0};
  uint32_t last_reset_ms_{0};
  uint32_t reset_count_{0};
  bool started_{false};
  bool activity_seen_{false};
};

// Touch bus (I2C1): rate-limited reset trigger after sustained consecutive I2C errors
// while a touch/ready line is active (never resets an idle bus).
class TouchBusResetPolicy {
 public:
  static constexpr uint32_t RESET_AFTER = 8u;
  static constexpr uint32_t RESET_EVERY = 30u;

  bool should_reset(uint32_t consecutive_errors) const {
    if (consecutive_errors < RESET_AFTER)
      return false;
    return ((consecutive_errors - RESET_AFTER) % RESET_EVERY) == 0;
  }
};

}  // namespace cgdn1_bus
