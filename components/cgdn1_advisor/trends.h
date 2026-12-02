// trends.h - Lightweight sliding-window sensor trend tracker for CGDN1 Smart Room Assistant.
//
// Pure C++ (zero ESPHome dependencies, zero heap allocations) so host tests compile it with g++.
// Stores 1-minute samples over a 15-minute window (16 samples per sensor) and computes direction
// using sensor-specific deadbands to prevent noisy arrow flicker.
#pragma once

#include <cmath>
#include <cstddef>
#include <cstdint>

namespace cgdn1_advisor {

enum class TrendDir : int8_t {
  FALLING = -1,
  STABLE = 0,
  RISING = 1,
};

inline const char *trend_arrow(TrendDir d, bool ready = true) {
  if (!ready)
    return "-";
  return d == TrendDir::RISING ? "^" : (d == TrendDir::FALLING ? "v" : "=");
}

inline const char *trend_label(TrendDir d, bool ready = true) {
  if (!ready)
    return "Warming";
  return d == TrendDir::RISING ? "Rising" : (d == TrendDir::FALLING ? "Falling" : "Stable");
}

template<size_t CAPACITY = 16>
class TrendWindow {
 public:
  void clear() {
    this->head_ = 0;
    this->count_ = 0;
  }

  void push(float v) {
    if (std::isnan(v))
      return;
    this->buf_[this->head_] = v;
    this->head_ = (this->head_ + 1) % CAPACITY;
    if (this->count_ < CAPACITY)
      this->count_++;
  }

  size_t count() const { return this->count_; }
  bool ready() const { return this->count_ >= 3; }

  float oldest() const {
    if (this->count_ == 0)
      return NAN;
    const size_t idx = (this->head_ + CAPACITY - this->count_) % CAPACITY;
    return this->buf_[idx];
  }

  float newest() const {
    if (this->count_ == 0)
      return NAN;
    const size_t idx = (this->head_ + CAPACITY - 1) % CAPACITY;
    return this->buf_[idx];
  }

  float delta() const {
    if (!this->ready())
      return NAN;
    return this->newest() - this->oldest();
  }

  TrendDir direction(float deadband) const {
    const float d = this->delta();
    if (std::isnan(d))
      return TrendDir::STABLE;
    if (d >= deadband)
      return TrendDir::RISING;
    if (d <= -deadband)
      return TrendDir::FALLING;
    return TrendDir::STABLE;
  }

 protected:
  float buf_[CAPACITY]{};
  size_t head_{0};
  size_t count_{0};
};

struct TrendSnapshot {
  TrendDir co2{TrendDir::STABLE};
  TrendDir pm25{TrendDir::STABLE};
  TrendDir temp{TrendDir::STABLE};
  TrendDir humi{TrendDir::STABLE};
  bool co2_ready{false};
  bool pm25_ready{false};
  bool temp_ready{false};
  bool humi_ready{false};
  float co2_delta{NAN};
  float pm25_delta{NAN};
  float temp_delta{NAN};
  float humi_delta{NAN};
};

class TrendTracker {
 public:
  static constexpr float CO2_DEADBAND = 40.0f;   // ppm over <= 15 min
  static constexpr float PM25_DEADBAND = 5.0f;   // ug/m3 over <= 15 min
  static constexpr float TEMP_DEADBAND = 0.4f;   // degC over <= 15 min
  static constexpr float HUMI_DEADBAND = 2.0f;   // %RH over <= 15 min

  void sample(float co2, float pm25, float temp, float humi) {
    this->co2_.push(co2);
    this->pm25_.push(pm25);
    this->temp_.push(temp);
    this->humi_.push(humi);
  }

  TrendSnapshot snapshot() const {
    TrendSnapshot s{};
    s.co2_ready = this->co2_.ready();
    s.pm25_ready = this->pm25_.ready();
    s.temp_ready = this->temp_.ready();
    s.humi_ready = this->humi_.ready();
    s.co2 = this->co2_.direction(CO2_DEADBAND);
    s.pm25 = this->pm25_.direction(PM25_DEADBAND);
    s.temp = this->temp_.direction(TEMP_DEADBAND);
    s.humi = this->humi_.direction(HUMI_DEADBAND);
    s.co2_delta = this->co2_.delta();
    s.pm25_delta = this->pm25_.delta();
    s.temp_delta = this->temp_.delta();
    s.humi_delta = this->humi_.delta();
    return s;
  }

 protected:
  TrendWindow<16> co2_{};
  TrendWindow<16> pm25_{};
  TrendWindow<16> temp_{};
  TrendWindow<16> humi_{};
};

}  // namespace cgdn1_advisor
