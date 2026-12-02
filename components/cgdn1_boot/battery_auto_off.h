// battery_auto_off.h - Pure C++ idle auto-power-off policy for battery operation.
//
// Never fires on USB power, during OTA, during active touch, before power-off is
// armed after boot, or when timeout_min == 0 (disabled).
#pragma once

#include <cstdint>

namespace cgdn1_battery {

struct AutoOffInputs {
  uint32_t timeout_min{0};     // 0 = disabled
  bool usb_present{true};      // true when powered by USB (never auto-off on USB)
  bool power_off_armed{false}; // cgdn1_boot::power_off_armed()
  bool touch_active{false};    // true while finger is on touch strip
  bool ota_active{false};      // true while OTA transfer is running
  uint32_t idle_ms{0};         // milliseconds since last touch / button / USB unplug
};

constexpr bool should_auto_power_off(const AutoOffInputs &in) {
  if (in.timeout_min == 0)
    return false;
  if (in.usb_present || !in.power_off_armed || in.touch_active || in.ota_active)
    return false;
  const uint64_t limit_ms = static_cast<uint64_t>(in.timeout_min) * 60000ULL;
  return static_cast<uint64_t>(in.idle_ms) >= limit_ms;
}

}  // namespace cgdn1_battery
