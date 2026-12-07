// led_controller.h - Multi-mode RGB LED arbiter for CGDN1 Production firmware.
//
// Pure C++ (no ESPHome includes) so host tests compile it with g++.
// Wraps the untouched stock 4.8.5 cgdn1_led::Engine and adds:
//   - AUTO_AQI: stock sensor-level AQI colours + configurable brightness scaling (0..1)
//   - MANUAL:   independent RGB colour & brightness (works regardless of OLED/page state)
//   - OFF:      LED disabled (OTA white safety indicator still takes priority)
#pragma once

#include <algorithm>
#include <array>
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
  int8_t notification_colour{8};
  int8_t session_colour{-1};
  bool critical_environment{false};
  bool quiet_hours{false};
  int8_t environment_colour{-1};
  float progress{-1};
  int8_t particle_target_colour{-1};
};

inline float clamp01(float v) { return v < 0.0f ? 0.0f : (v > 1.0f ? 1.0f : v); }

class Controller {
 public:
  struct Behaviour {
    uint8_t source{0}, effect{0}, period{4}, quiet_pct{100};
  };
  const Behaviour &behaviour() const { return behaviour_; }
  bool configure_behaviour(int source, int effect, int period, int quiet_pct) {
    if (source < 0 || source > 9 || effect < 0 || effect > 3 || period < 2 || period > 10 ||
        quiet_pct < 0 || quiet_pct > 100) return false;
    if (source == behaviour_.source && effect == behaviour_.effect && period == behaviour_.period &&
        quiet_pct == behaviour_.quiet_pct) return false;
    behaviour_ = {uint8_t(source),uint8_t(effect),uint8_t(period),uint8_t(quiet_pct)};
    return true;
  }
  // The ten portable palette keys are stable across regional PM standards.
  static constexpr std::array<uint32_t,10> defaults{
      0x00ff00,0xffff00,0xff6600,0xff0000,0x539bff,0x00a884,0xffad40,0xffc266,0x0099d9,0x202020};
  bool configure_colour(int key, uint32_t rgb, bool enabled) {
    if (key < 0 || key >= int(defaults.size()) || rgb > 0xffffff) return false;
    if (colours_[key] == rgb && enabled == colour_enabled(key)) return false;
    colours_[key] = rgb;
    if (enabled) overrides_ |= 1u << key;
    else overrides_ &= ~(1u << key);
    return true;
  }
  uint32_t colour_value(unsigned key) const { return key < colours_.size() ? colours_[key] : 0; }
  bool colour_enabled(int key) const { return key >= 0 && key < 10 && (overrides_ & (1u << key)); }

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
      if (!in.notify_urgent && colour_enabled(in.notification_colour)) {
        this->last_ = from_rgb(colours_[in.notification_colour],amp);
      } else if (in.notify_urgent) {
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
    const auto colour = this->engine_.colour();
    if (behaviour_.source && auto_in.display_on) {
      int key = -1;
      if (in.critical_environment || behaviour_.source == 1) key = in.environment_colour;
      else if (behaviour_.source == 8) key = in.session_colour >= 0 ? in.session_colour : 9;
      else if (behaviour_.source == 9) key = in.progress >= 0 ? 6 : 9;
      else if (behaviour_.source == 2) key = in.particle_target_colour;
      else if (colour == GREEN || colour == BLUE) key = 0;
      else if (colour == YELLOW) key = 1;
      else if (colour == ORANGE) key = 2;
      else if (colour == RED || colour == DEEP_RED || colour == PURPLE) key = 3;
      if (key >= 0) {
        float gain = scale * (in.quiet_hours && !in.critical_environment ? behaviour_.quiet_pct * 0.01f : 1.0f);
        const uint32_t period = 1000u * behaviour_.period;
        if (key != effect_key_) { effect_key_ = key; effect_since_ = in.tick_ms; }
        const auto elapsed = in.tick_ms - effect_since_;
        const float phase = float(elapsed % period) / period;
        if (!in.critical_environment) {
          if (behaviour_.effect == 1) gain *= 0.2f + 0.8f * (1 - std::fabs(2 * phase - 1));
          else if (behaviour_.effect == 2 && elapsed < 3 * period) gain *= phase < 0.25f ? 1.0f : 0.2f;
          else if (behaviour_.effect == 3 && in.progress >= 0) gain *= 0.15f + 0.85f * clamp01(in.progress);
        }
        return this->last_ = from_rgb(colour_enabled(key) ? colours_[key] : defaults[key],gain);
      }
      if (behaviour_.source <= 2) return this->last_ = {};
    }
    if (auto_in.display_on && !in.critical_environment && colour_enabled(in.session_colour))
      return this->last_ = from_rgb(colours_[in.session_colour],scale);
    const int band = colour == GREEN ? 0 : colour == YELLOW ? 1 : colour == ORANGE ? 2 :
        (colour == RED || colour == DEEP_RED || colour == PURPLE) ? 3 :
        (colour == OFF && auto_in.display_on && auto_in.sensor == SENSOR_NONE) ? 9 : -1;
    if (colour_enabled(band)) return this->last_ = from_rgb(colours_[band],scale);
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
  static FloatRgb from_rgb(uint32_t value, float level) {
    const float scale = clamp01(level) / 255.0f;
    return {float(value >> 16) * scale, float((value >> 8) & 255) * scale, float(value & 255) * scale};
  }
  std::array<uint32_t,10> colours_{defaults};
  Behaviour behaviour_{};
  int effect_key_{-1};
  uint32_t effect_since_{0};
  uint16_t overrides_{0};
  Engine engine_{};
  FloatRgb last_{};
};

}  // namespace cgdn1_led
