// trends.h - Lightweight sliding-window sensor trend tracker for CGDN1 Smart Room Assistant.
//
// Pure C++ (zero ESPHome dependencies, zero heap allocations) so host tests compile it with g++.
// Evaluates bounded 5m, 15m, and 30m windows over timestamped samples with gap reset,
// staleness checks, implausible-value rejection, warmup suppression, and 3-point median spike filtering.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>

namespace cgdn1_advisor {

enum class TrendDir : int8_t {
  FALLING = -1,
  STABLE = 0,
  RISING = 1,
  UNKNOWN = 2,
};

enum class TrendConfidence : uint8_t {
  NONE = 0,
  LOW = 1,
  MEDIUM = 2,
  HIGH = 3,
};

inline const char *trend_label(TrendDir d, bool ready = true) {
  if (!ready)
    return "Warming";
  switch (d) {
    case TrendDir::RISING: return "Rising";
    case TrendDir::FALLING: return "Falling";
    case TrendDir::STABLE: return "Stable";
    default: return "Unknown";
  }
}

inline const char *confidence_label(TrendConfidence c) {
  switch (c) {
    case TrendConfidence::HIGH: return "high";
    case TrendConfidence::MEDIUM: return "medium";
    case TrendConfidence::LOW: return "low";
    default: return "none";
  }
}

struct TimedSample {
  uint32_t ts_ms{0};
  float value{NAN};
};

struct SensorTrend {
  float current{NAN};
  float delta_5m{NAN};
  float delta_15m{NAN};
  float delta_30m{NAN};
  float rate_per_min{NAN};       // Best robust linear slope over up to 15m
  float short_rate_per_min{NAN}; // Linear slope over 5m window
  float long_rate_per_min{NAN};  // Linear slope over 30m window
  float r2{0.0f};
  TrendDir direction{TrendDir::UNKNOWN};
  uint8_t coverage_pct{0};
  uint8_t sample_count{0};
  uint16_t span_s{0};
  bool fresh{false};
  bool ready{false};
  TrendConfidence confidence{TrendConfidence::NONE};
};

template<size_t CAPACITY = 32>
class TrendWindow {
 public:
  static constexpr uint32_t GAP_RESET_MS = 300000u;  // Reset after > 5 min gap
  static constexpr uint32_t STALE_MS = 180000u;      // Sample older than 3 min is stale

  void clear() {
    this->head_ = 0;
    this->count_ = 0;
  }

  // Legacy un-timestamped push increments synthetic time by 60 s per call.
  void push(float v) {
    const uint32_t next_ts = this->count_ == 0 ? 60000u : (this->newest_ts() + 60000u);
    this->push(next_ts, v);
  }

  void push(uint32_t ts_ms, float v, float min_val = -1e6f, float max_val = 1e6f) {
    if (!std::isfinite(v) || v < min_val || v > max_val)
      return;
    if (this->count_ > 0) {
      const uint32_t prev = this->newest_ts();
      if (static_cast<int32_t>(ts_ms - prev) <= 0)
        return;  // Ignore out-of-order or duplicate timestamps (rollover-safe)
      if (ts_ms - prev > GAP_RESET_MS)
        this->clear();
    }
    this->buf_[this->head_] = {ts_ms, v};
    this->head_ = (this->head_ + 1) % CAPACITY;
    if (this->count_ < CAPACITY)
      this->count_++;
  }

  size_t count() const { return this->count_; }
  bool ready() const { return this->count_ >= 3; }

  uint32_t newest_ts() const {
    if (this->count_ == 0)
      return 0;
    return this->at_(this->count_ - 1).ts_ms;
  }

  float oldest() const {
    return this->count_ == 0 ? NAN : this->at_(0).value;
  }

  float newest() const {
    return this->count_ == 0 ? NAN : this->at_(this->count_ - 1).value;
  }

  float delta() const {
    if (!this->ready())
      return NAN;
    return this->newest() - this->oldest();
  }

  TrendDir direction(float deadband) const {
    const float d = this->delta();
    if (!std::isfinite(d))
      return TrendDir::UNKNOWN;
    if (d >= deadband)
      return TrendDir::RISING;
    if (d <= -deadband)
      return TrendDir::FALLING;
    return TrendDir::STABLE;
  }

  SensorTrend analyze(uint32_t now_ms, float deadband_15m, bool warming_up = false) const {
    SensorTrend out{};
    if (warming_up || this->count_ == 0)
      return out;
    const uint32_t newest_t = this->newest_ts();
    if (static_cast<int32_t>(now_ms - newest_t) < 0 || now_ms - newest_t > STALE_MS)
      return out;  // Stale data -> fresh = false, direction = UNKNOWN

    out.fresh = true;
    out.current = this->newest();
    out.sample_count = static_cast<uint8_t>(this->count_);
    out.ready = this->count_ >= 3;
    const uint32_t span_ms = newest_t - this->at_(0).ts_ms;
    out.span_s = static_cast<uint16_t>(std::min<uint32_t>(span_ms / 1000u, 65535u));

    if (out.ready && span_ms > 0) {
      const float expected_samples = std::max(3.0f, (span_ms / 60000.0f) + 1.0f);
      const float cov = std::min(100.0f, (100.0f * static_cast<float>(this->count_)) / expected_samples);
      out.coverage_pct = static_cast<uint8_t>(std::lround(cov));
    }

    // Window deltas (exact window reach when >= 60% of window covered, else span delta for <= 15m)
    out.delta_5m = this->window_delta_(300000u, 120000u);
    out.delta_15m = this->window_delta_(900000u, 120000u);
    out.delta_30m = this->window_delta_(1800000u, 900000u);

    float dummy_r2 = 0.0f;
    out.short_rate_per_min = this->fit_window_(360000u, dummy_r2, 3);
    out.long_rate_per_min = this->fit_window_(1860000u, dummy_r2, 5);
    out.rate_per_min = this->fit_window_(960000u, out.r2, 3);
    if (!std::isfinite(out.rate_per_min))
      out.rate_per_min = this->fit_window_(1860000u, out.r2, 3);

    if (!out.ready) {
      out.direction = TrendDir::UNKNOWN;
      out.confidence = TrendConfidence::NONE;
      return out;
    }

    // Direction combines filtered OLS slope over span (when >= 3m) with deadband for flicker resistance.
    const float ref_delta = std::isfinite(out.rate_per_min) && out.span_s >= 120
                                ? out.rate_per_min * std::min(15.0f, out.span_s / 60.0f)
                                : out.delta_15m;
    const float effective_db = deadband_15m * std::max(0.35f, std::min(1.0f, (out.span_s / 60.0f) / 15.0f));
    if (!std::isfinite(ref_delta)) {
      out.direction = TrendDir::UNKNOWN;
    } else if (ref_delta >= effective_db) {
      out.direction = TrendDir::RISING;
    } else if (ref_delta <= -effective_db) {
      out.direction = TrendDir::FALLING;
    } else {
      out.direction = TrendDir::STABLE;
    }

    // Confidence classification
    if (out.span_s >= 600 && out.sample_count >= 8 && out.coverage_pct >= 75 &&
        (out.direction == TrendDir::STABLE || out.r2 >= 0.80f)) {
      out.confidence = TrendConfidence::HIGH;
    } else if (out.span_s >= 300 && out.sample_count >= 5 && out.coverage_pct >= 65 &&
               (out.direction == TrendDir::STABLE || out.r2 >= 0.60f)) {
      out.confidence = TrendConfidence::MEDIUM;
    } else {
      out.confidence = TrendConfidence::LOW;
    }
    return out;
  }

 protected:
  const TimedSample &at_(size_t logical) const {
    const size_t oldest = (this->head_ + CAPACITY - this->count_) % CAPACITY;
    return this->buf_[(oldest + logical) % CAPACITY];
  }

  static float median3_(float a, float b, float c) {
    if (a > b) std::swap(a, b);
    if (b > c) std::swap(b, c);
    if (a > b) std::swap(a, b);
    return b;
  }

  float window_delta_(uint32_t window_ms, uint32_t min_span_ms) const {
    if (this->count_ < 3)
      return NAN;
    const uint32_t newest_t = this->newest_ts();
    const uint32_t cutoff = newest_t > window_ms ? (newest_t - window_ms) : 0u;
    size_t first = 0;
    while (first + 1 < this->count_ && this->at_(first).ts_ms < cutoff)
      ++first;
    if (this->count_ - first < 3 || newest_t - this->at_(first).ts_ms < min_span_ms)
      return NAN;
    return this->at_(this->count_ - 1).value - this->at_(first).value;
  }

  // Computes spike-resistant (3-point median on interior) ordinary least squares slope (units/min) and R2.
  float fit_window_(uint32_t window_ms, float &r2_out, size_t min_pts) const {
    r2_out = 0.0f;
    if (this->count_ < min_pts)
      return NAN;
    const uint32_t newest_t = this->newest_ts();
    const uint32_t cutoff = newest_t > window_ms ? (newest_t - window_ms) : 0u;
    size_t start = 0;
    while (start + 1 < this->count_ && this->at_(start).ts_ms < cutoff)
      ++start;
    const size_t n = this->count_ - start;
    if (n < min_pts || newest_t <= this->at_(start).ts_ms)
      return NAN;

    float vals[CAPACITY];
    float times[CAPACITY];
    const uint32_t t0 = this->at_(start).ts_ms;
    for (size_t i = 0; i < n; ++i) {
      const size_t raw_idx = start + i;
      const auto &s = this->at_(raw_idx);
      times[i] = static_cast<float>(s.ts_ms - t0) / 60000.0f;
      if (this->count_ >= 5 && raw_idx > 0 && raw_idx + 1 < this->count_) {
        vals[i] = median3_(this->at_(raw_idx - 1).value, s.value, this->at_(raw_idx + 1).value);
      } else {
        vals[i] = s.value;
      }
    }
    // Suppress an isolated single-sample spike right at the newest endpoint.
    if (n >= 5) {
      const float tail_med = median3_(vals[n - 3], vals[n - 2], vals[n - 1]);
      if (std::fabs(vals[n - 1] - vals[n - 2]) > 2.5f * std::max(1.0f, std::fabs(vals[n - 2] - vals[n - 3]))) {
        vals[n - 1] = tail_med;
      }
    }

    float sx = 0.0f, sy = 0.0f;
    for (size_t i = 0; i < n; ++i) {
      sx += times[i];
      sy += vals[i];
    }
    const float mx = sx / static_cast<float>(n);
    const float my = sy / static_cast<float>(n);
    float sxx = 0.0f, sxy = 0.0f, syy = 0.0f;
    for (size_t i = 0; i < n; ++i) {
      const float dx = times[i] - mx;
      const float dy = vals[i] - my;
      sxx += dx * dx;
      sxy += dx * dy;
      syy += dy * dy;
    }
    if (sxx <= 1e-6f)
      return NAN;
    const float slope = sxy / sxx;
    r2_out = syy <= 1e-6f ? 1.0f : std::max(0.0f, std::min(1.0f, (sxy * sxy) / (sxx * syy)));
    return slope;
  }

  TimedSample buf_[CAPACITY]{};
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
  SensorTrend co2_detail{};
  SensorTrend pm25_detail{};
  SensorTrend pm10_detail{};
  SensorTrend temp_detail{};
  SensorTrend humi_detail{};
  SensorTrend pm1_detail{};
};

class TrendTracker {
 public:
  static constexpr float CO2_DEADBAND = 40.0f;   // ppm over <= 15 min
  static constexpr float PM_DEADBAND = 5.0f;     // ug/m3 over <= 15 min
  static constexpr float PM25_DEADBAND = 5.0f;   // backward-compat alias
  static constexpr float TEMP_DEADBAND = 0.4f;   // degC over <= 15 min
  static constexpr float HUMI_DEADBAND = 2.0f;   // %RH over <= 15 min

  void clear() {
    this->co2_.clear();
    this->pm25_.clear();
    this->pm10_.clear();
    this->temp_.clear();
    this->humi_.clear();
    this->pm1_.clear();
    this->last_now_ms_ = 0;
    this->warming_up_ = false;
  }

  // Backward-compatible 4-sensor overload (1-minute synthetic interval).
  void sample(float co2, float pm25, float temp, float humi) {
    const uint32_t next_ms = this->last_now_ms_ == 0 ? 120000u : (this->last_now_ms_ + 60000u);
    this->sample(next_ms, co2, pm25, NAN, temp, humi, NAN, next_ms);
  }

  // Full V0.5 timestamped 6-sensor ingestion with warmup & plausibility guards.
  void sample(uint32_t now_ms, float co2, float pm25, float pm10, float temp, float humi,
              float pm1 = NAN, uint32_t uptime_ms = 120000u) {
    this->last_now_ms_ = now_ms;
    this->warming_up_ = uptime_ms < 65000u;
    if (this->warming_up_)
      return;
    this->co2_.push(now_ms, co2, 250.0f, 40000.0f);
    this->pm25_.push(now_ms, pm25, 0.0f, 1000.0f);
    this->pm10_.push(now_ms, pm10, 0.0f, 1000.0f);
    this->temp_.push(now_ms, temp, -40.0f, 85.0f);
    this->humi_.push(now_ms, humi, 0.0f, 100.0f);
    this->pm1_.push(now_ms, pm1, 0.0f, 1000.0f);
  }

  TrendSnapshot snapshot() const { return this->snapshot(this->last_now_ms_); }

  TrendSnapshot snapshot(uint32_t now_ms) const {
    TrendSnapshot s{};
    s.co2_ready = this->co2_.ready();
    s.pm25_ready = this->pm25_.ready();
    s.temp_ready = this->temp_.ready();
    s.humi_ready = this->humi_.ready();
    s.co2_delta = this->co2_.delta();
    s.pm25_delta = this->pm25_.delta();
    s.temp_delta = this->temp_.delta();
    s.humi_delta = this->humi_.delta();

    s.co2_detail = this->co2_.analyze(now_ms, CO2_DEADBAND, this->warming_up_);
    s.pm25_detail = this->pm25_.analyze(now_ms, PM_DEADBAND, this->warming_up_);
    s.pm10_detail = this->pm10_.analyze(now_ms, PM_DEADBAND, this->warming_up_);
    s.temp_detail = this->temp_.analyze(now_ms, TEMP_DEADBAND, this->warming_up_);
    s.humi_detail = this->humi_.analyze(now_ms, HUMI_DEADBAND, this->warming_up_);
    s.pm1_detail = this->pm1_.analyze(now_ms, PM_DEADBAND, this->warming_up_);

    // Keep top-level TrendDir backward compatible (STABLE when not yet ready).
    auto legacy_dir = [](const TrendWindow<32> &w, float db, const SensorTrend &d) {
      if (!w.ready()) return TrendDir::STABLE;
      return d.fresh ? (d.direction == TrendDir::UNKNOWN ? w.direction(db) : d.direction) : TrendDir::STABLE;
    };
    s.co2 = legacy_dir(this->co2_, CO2_DEADBAND, s.co2_detail);
    s.pm25 = legacy_dir(this->pm25_, PM_DEADBAND, s.pm25_detail);
    s.temp = legacy_dir(this->temp_, TEMP_DEADBAND, s.temp_detail);
    s.humi = legacy_dir(this->humi_, HUMI_DEADBAND, s.humi_detail);
    return s;
  }

 protected:
  TrendWindow<32> co2_{};
  TrendWindow<32> pm25_{};
  TrendWindow<32> pm10_{};
  TrendWindow<32> temp_{};
  TrendWindow<32> humi_{};
  TrendWindow<32> pm1_{};
  uint32_t last_now_ms_{0};
  bool warming_up_{false};
};

}  // namespace cgdn1_advisor
