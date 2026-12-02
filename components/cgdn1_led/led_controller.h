// led_controller.h - Multi-mode RGB LED arbiter for CGDN1 Production firmware.
//
// Pure C++ (no ESPHome includes) so host tests compile it with g++.
// Wraps the untouched stock 4.8.5 cgdn1_led::Engine and adds:
//   - AUTO_AQI: stock sensor-level AQI colours + configurable brightness scaling (0..1)
//   - MANUAL:   independent RGB colour & brightness (works regardless of OLED/page state)
//   - OFF:      LED disabled (OTA white safety indicator still takes priority)
#pragma once

#include <algorithm>
#include <cstdint>

#include "led.h"

namespace cgdn1_led {

enum class LedMode : uint8_t {
  AUTO_AQI = 0,
  MANUAL = 1,
  OFF = 2,
};

struct FloatRgb {
  float r{0.0f};
  float g{0.0f};
  float b{0.0f};
};

struct ManualRgb {
  bool on{false};
  float r{0.0f};
  float g{0.0f};
  float b{0.0f};
};

struct ControllerInputs {
  Inputs auto_in{};
  LedMode mode{LedMode::AUTO_AQI};
  float auto_brightness{1.0f};  // 0.0..1.0 scaling applied to AUTO_AQI mode
  ManualRgb manual{};
  // Optional notification alert pulse (active while a notification card is shown and LED pulse is enabled).
  bool notify_pulse{false};
  bool notify_urgent{false};
  uint32_t tick_ms{0};
};

inline float clamp01(float v) { return v < 0.0f ? 0.0f : (v > 1.0f ? 1.0f : v); }

class Controller {
 public:
  FloatRgb tick(const ControllerInputs &in) {
    // Safety / system overrides always win regardless of mode.
    if (in.auto_in.powering_off || in.auto_in.test_pattern) {
      this->engine_.step(OFF);
      this->last_ = {0.0f, 0.0f, 0.0f};
      return this->last_;
    }
    if (in.auto_in.ota) {
      const Rgb d = this->engine_.step(WHITE);
      this->last_ = {d.r / 1024.0f, d.g / 1024.0f, d.b / 1024.0f};
      return this->last_;
    }
    if (in.notify_pulse) {
      this->engine_.step(OFF);
      // Smooth 2.0 s triangle wave (0.15 .. 0.85) in cyan (info) or amber (urgent alert).
      const uint32_t phase = in.tick_ms % 2000u;
      const float tri = phase < 1000u ? (phase / 1000.0f) : ((2000u - phase) / 1000.0f);
      const float amp = 0.15f + 0.70f * tri;
      if (in.notify_urgent) {
        this->last_ = {amp * 0.90f, amp * 0.35f, 0.0f};
      } else {
        this->last_ = {0.0f, amp * 0.60f, amp * 0.85f};
      }
      return this->last_;
    }

    if (in.mode == LedMode::OFF) {
      this->engine_.step(OFF);
      this->last_ = {0.0f, 0.0f, 0.0f};
      return this->last_;
    }

    if (in.mode == LedMode::MANUAL) {
      this->engine_.step(OFF);
      if (!in.manual.on) {
        this->last_ = {0.0f, 0.0f, 0.0f};
      } else {
        this->last_ = {clamp01(in.manual.r), clamp01(in.manual.g), clamp01(in.manual.b)};
      }
      return this->last_;
    }

    // AUTO_AQI: preserve exact stock 4.8.5 thresholds, colours, and orange-blink timing,
    // scaled by auto_brightness (default 1.0 = exact stock duties).
    Inputs auto_in = in.auto_in;
    auto_in.enabled = true;
    const Rgb d = this->engine_.tick(auto_in);
    const float scale = clamp01(in.auto_brightness);
    this->last_ = {
        (d.r / 1024.0f) * scale,
        (d.g / 1024.0f) * scale,
        (d.b / 1024.0f) * scale,
    };
    return this->last_;
  }

  Colour auto_colour() const { return this->engine_.colour(); }
  FloatRgb output() const { return this->last_; }

 protected:
  Engine engine_{};
  FloatRgb last_{};
};

}  // namespace cgdn1_led
