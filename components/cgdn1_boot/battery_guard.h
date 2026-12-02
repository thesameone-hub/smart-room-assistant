#pragma once
// Pure C++ low-battery protection policy (evaluated from noxend/qingping-cgdn1
// main.c and stock 4.8.5 Battery_Task thresholds). No ESPHome/IDF includes so
// host tests can verify every threshold and hysteresis path directly.

#include <cstdint>

namespace cgdn1_battery {

// Stock powers off below ~3308 mV (7 %) on battery; Noxend uses 3300 mV runtime
// cutoff (3 consecutive readings) and 3400 mV startup cutoff + brownout guard,
// ignoring invalid ADC readings <= 2500 mV (stock no-reading floor).
static constexpr int NO_READING_FLOOR_MV = 2500;
static constexpr int STARTUP_MIN_MV = 3400;
static constexpr int SHUTDOWN_MV = 3300;
static constexpr uint8_t CONSECUTIVE_LOW_REQUIRED = 3;

enum class Action : uint8_t {
  OK = 0,
  WARN_ONLY,
  SHUTDOWN,
};

// Startup check before Wi-Fi radio draw: never refuse boot on USB power.
inline bool should_refuse_startup(bool on_usb, int mv, bool brownout_reset) {
  if (on_usb)
    return false;
  if (brownout_reset)
    return true;
  return mv > NO_READING_FLOOR_MV && mv < STARTUP_MIN_MV;
}

class Monitor {
 public:
  // Feed one battery reading (e.g., every 10-60 s). `allow_cutoff` should stay
  // false in trial/bring-up builds so an uncalibrated ADC cannot cut power
  // unexpectedly; it still returns WARN_ONLY for logging.
  Action sample(bool on_usb, int mv, bool allow_cutoff) {
    if (on_usb || mv <= NO_READING_FLOOR_MV || mv >= SHUTDOWN_MV) {
      this->low_streak_ = 0;
      return Action::OK;
    }
    if (this->low_streak_ < CONSECUTIVE_LOW_REQUIRED)
      this->low_streak_++;
    if (this->low_streak_ >= CONSECUTIVE_LOW_REQUIRED)
      return allow_cutoff ? Action::SHUTDOWN : Action::WARN_ONLY;
    return Action::OK;
  }

  void reset() { this->low_streak_ = 0; }
  uint8_t low_streak() const { return this->low_streak_; }

 private:
  uint8_t low_streak_{0};
};

}  // namespace cgdn1_battery
