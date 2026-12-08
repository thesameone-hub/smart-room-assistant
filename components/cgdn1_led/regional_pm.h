#pragma once

#include <array>
#include <cstdint>

namespace cgdn1_led {

struct RegionalPmProfile {
  std::array<float, 5> pm25_bands;
  std::array<float, 5> pm10_bands;
  int16_t pm25_target;
  int16_t pm10_target;
};

// Upper category bounds used by the six-colour indoor indicator.
// Application targets are for the display and Air Assistant. Hysteresis is a
// separate application buffer that prevents readings near the target chattering.
inline constexpr RegionalPmProfile REGIONAL_PM[] = {
    {{35, 60, 115, 150, 250}, {50, 120, 250, 350, 420}, 35, 50},       // China HJ 633–2026
    {{9, 35.4f, 55.4f, 125.4f, 225.4f}, {54, 154, 254, 354, 424}, 15, 54},  // US EPA 2024
    {{5, 15, 50, 90, 140}, {15, 45, 120, 195, 270}, 15, 45},            // European EEA
    {{30, 60, 90, 120, 250}, {50, 100, 250, 350, 430}, 30, 50},         // India CPCB
};
inline constexpr int16_t PM25_RECOVERY_BUFFER = 5;
inline constexpr int16_t PM10_RECOVERY_BUFFER = 10;

inline constexpr const RegionalPmProfile &regional_pm(unsigned scale) {
  return REGIONAL_PM[scale < 4 ? scale : 0];
}

}  // namespace cgdn1_led
