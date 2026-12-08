// action_tracker.h - Bounded RAM-only intervention tracking for CGDN1.
//
// Pure C++ (zero ESPHome dependencies) so host unit tests compile it with g++.
// Computes robust pre-action baselines, elapsed time, deltas, rates, coverage,
// confidence, simultaneous opposing changes, and bounded post-completion display.
// Avoids claiming causation from correlation.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <string>

#include "trends.h"

namespace cgdn1_advisor {

enum class ActionType : uint8_t {
  NONE = 0,
  VENTILATION_START = 1,
  VENTILATION_END = 2,
  PURIFIER_START = 3,
  PURIFIER_END = 4,
  SOURCE_REDUCED = 5,
  OTHER = 6,
};

enum class ActionOutcome : uint8_t {
  IDLE = 0,
  TRACKING = 1,
  IMPROVING = 2,
  TARGET_REACHED = 3,
  NO_CHANGE = 4,
  WORSENING = 5,
  INCONCLUSIVE = 6,
  CANCELLED = 7,
};

inline const char *action_type_label(ActionType t) {
  switch (t) {
    case ActionType::VENTILATION_START: return "Ventilation started";
    case ActionType::VENTILATION_END: return "Ventilation ended";
    case ActionType::PURIFIER_START: return "Purifier started";
    case ActionType::PURIFIER_END: return "Purifier stopped";
    case ActionType::SOURCE_REDUCED: return "Source reduced";
    case ActionType::OTHER: return "Other action";
    default: return "No active action";
  }
}

inline ActionType parse_action_type(const std::string &code) {
  if (code == "vent_start") return ActionType::VENTILATION_START;
  if (code == "vent_end") return ActionType::VENTILATION_END;
  if (code == "purifier_start") return ActionType::PURIFIER_START;
  if (code == "purifier_end") return ActionType::PURIFIER_END;
  if (code == "source_reduced") return ActionType::SOURCE_REDUCED;
  if (code == "other") return ActionType::OTHER;
  return ActionType::NONE;
}

inline const char *action_outcome_label(ActionOutcome o) {
  switch (o) {
    case ActionOutcome::TARGET_REACHED: return "Target reached";
    case ActionOutcome::IMPROVING: return "Improving";
    case ActionOutcome::WORSENING: return "Worsening";
    case ActionOutcome::NO_CHANGE: return "No change";
    case ActionOutcome::INCONCLUSIVE: return "Inconclusive";
    case ActionOutcome::CANCELLED: return "Cancelled";
    case ActionOutcome::TRACKING: return "Tracking";
    default: return "Idle";
  }
}

struct ActionReadings {
  float co2{NAN};
  float pm25{NAN};
  float pm10{NAN};
  float temp{NAN};
  float humi{NAN};
};

struct ActionSnapshot {
  bool active{false};
  bool recent_visible{false};
  std::string id{};
  ActionType type{ActionType::NONE};
  ActionOutcome outcome{ActionOutcome::IDLE};
  TrendConfidence confidence{TrendConfidence::NONE};
  uint32_t started_s{0};
  uint32_t ended_s{0};
  uint32_t elapsed_s{0};
  ActionReadings baseline{};
  ActionReadings current{};
  float primary_baseline{NAN};
  float primary_current{NAN};
  float primary_delta{NAN};      // current - baseline
  float primary_rate_per_min{NAN};
  float pct_change{NAN};         // NaN unless baseline & delta are meaningful
  bool targets_co2{true};
  bool target_reached{false};
  bool mixed_changes{false};
  uint8_t coverage_pct{0};
  std::string summary{"No tracked action"};
};

class ActionTracker {
 public:
  static constexpr uint32_t RECENT_RESULT_TTL_S = 1800u;  // 30 min recent summary window
  static constexpr uint32_t STALE_SAMPLE_GAP_S = 240u;

  // Record a recent fresh reading sample to form a robust 3-sample median pre-action baseline.
  void note_baseline_sample(uint32_t now_s, const ActionReadings &r) {
    if (std::isfinite(r.co2)) { push_ring_(this->co2_ring_, r.co2); this->co2_base_ts_s_ = now_s; }
    if (std::isfinite(r.pm25)) { push_ring_(this->pm25_ring_, r.pm25); this->pm25_base_ts_s_ = now_s; }
    if (std::isfinite(r.pm10)) push_ring_(this->pm10_ring_, r.pm10);
    if (std::isfinite(r.temp)) push_ring_(this->temp_ring_, r.temp);
    if (std::isfinite(r.humi)) push_ring_(this->humi_ring_, r.humi);
    this->baseline_ts_s_ = now_s;
  }

  ActionReadings robust_baseline() const {
    return {
        median_ring_(this->co2_ring_),
        median_ring_(this->pm25_ring_),
        median_ring_(this->pm10_ring_),
        median_ring_(this->temp_ring_),
        median_ring_(this->humi_ring_),
    };
  }

  void start(const std::string &id, ActionType type, uint32_t now_s, const ActionReadings &explicit_base = {}) {
    if (type == ActionType::NONE)
      return;
    ActionSnapshot next{};
    next.active = true;
    next.recent_visible = true;
    next.id = id;
    next.type = type;
    next.outcome = ActionOutcome::INCONCLUSIVE;
    next.started_s = now_s;
    next.targets_co2 = (type != ActionType::PURIFIER_START && type != ActionType::PURIFIER_END &&
                        type != ActionType::SOURCE_REDUCED);

    const auto rb = this->robust_baseline();
    auto fresh_ts = [now_s](uint32_t ts) { return ts != 0 && now_s >= ts && now_s - ts <= 300u; };
    const bool ring_fresh = fresh_ts(this->baseline_ts_s_);
    next.baseline.co2 = std::isfinite(explicit_base.co2) ? explicit_base.co2 : (fresh_ts(this->co2_base_ts_s_) ? rb.co2 : NAN);
    next.baseline.pm25 = std::isfinite(explicit_base.pm25) ? explicit_base.pm25 : (fresh_ts(this->pm25_base_ts_s_) ? rb.pm25 : NAN);
    next.baseline.pm10 = std::isfinite(explicit_base.pm10) ? explicit_base.pm10 : (ring_fresh ? rb.pm10 : NAN);
    next.baseline.temp = std::isfinite(explicit_base.temp) ? explicit_base.temp : (ring_fresh ? rb.temp : NAN);
    next.baseline.humi = std::isfinite(explicit_base.humi) ? explicit_base.humi : (ring_fresh ? rb.humi : NAN);
    next.current = next.baseline;
    next.primary_baseline = next.targets_co2 ? next.baseline.co2 : next.baseline.pm25;
    next.summary = std::string(action_type_label(type)) + " (baseline captured)";

    this->snap_ = next;
    this->valid_ticks_ = 0;
    this->total_ticks_ = 0;
    this->last_sample_s_ = now_s;
    this->last_fresh_s_ = std::isfinite(next.primary_baseline) ? now_s : 0u;
  }

  void update(uint32_t now_s, const ActionReadings &cur, bool co2_fresh, bool pm25_fresh,
              float co2_clear_target = 900.0f, float pm25_clear_target = 20.0f) {
    if (!this->snap_.active) {
      if (this->snap_.recent_visible && this->snap_.ended_s > 0 && now_s >= this->snap_.ended_s &&
          now_s - this->snap_.ended_s >= RECENT_RESULT_TTL_S) {
        this->snap_.recent_visible = false;
      }
      return;
    }
    this->snap_.elapsed_s = now_s >= this->snap_.started_s ? (now_s - this->snap_.started_s) : 0u;
    this->snap_.current = cur;
    if (now_s >= this->last_sample_s_ + 45u) {
      this->last_sample_s_ = now_s;
      ++this->total_ticks_;
      const bool ok = this->snap_.targets_co2 ? (co2_fresh && std::isfinite(cur.co2))
                                              : (pm25_fresh && std::isfinite(cur.pm25));
      if (ok) {
        ++this->valid_ticks_;
        this->last_fresh_s_ = now_s;
      }
    } else if ((this->snap_.targets_co2 ? co2_fresh : pm25_fresh) && this->total_ticks_ == 0) {
      this->total_ticks_ = 1;
      this->valid_ticks_ = 1;
      this->last_fresh_s_ = now_s;
    }

    this->snap_.coverage_pct =
        this->total_ticks_ == 0
            ? 0
            : static_cast<uint8_t>(std::min<uint32_t>(100u, (100u * this->valid_ticks_) / this->total_ticks_));

    const float base = this->snap_.targets_co2 ? this->snap_.baseline.co2 : this->snap_.baseline.pm25;
    const float now_v = this->snap_.targets_co2 ? cur.co2 : cur.pm25;
    const bool primary_ok = (this->snap_.targets_co2 ? co2_fresh : pm25_fresh) &&
                            std::isfinite(base) && std::isfinite(now_v);
    this->snap_.primary_baseline = base;
    this->snap_.primary_current = now_v;

    if (!primary_ok || (this->last_fresh_s_ > 0 && now_s - this->last_fresh_s_ > STALE_SAMPLE_GAP_S)) {
      this->snap_.outcome = ActionOutcome::INCONCLUSIVE;
      this->snap_.confidence = TrendConfidence::LOW;
      this->snap_.pct_change = NAN;
      this->snap_.summary = "Baseline or live readings unavailable";
      return;
    }

    const float delta = now_v - base;
    this->snap_.primary_delta = delta;
    const float mins = std::max(1.0f, static_cast<float>(this->snap_.elapsed_s) / 60.0f);
    this->snap_.primary_rate_per_min = this->snap_.elapsed_s >= 60 ? (delta / mins) : NAN;

    // Detect opposing indoor movements (e.g. CO2 improved >= 50 ppm while PM2.5 rose >= 5 ug/m3)
    const bool co2_ok_both = std::isfinite(this->snap_.baseline.co2) && std::isfinite(cur.co2) && co2_fresh;
    const bool pm_ok_both = std::isfinite(this->snap_.baseline.pm25) && std::isfinite(cur.pm25) && pm25_fresh;
    this->snap_.mixed_changes = false;
    if (co2_ok_both && pm_ok_both) {
      const float d_co2 = cur.co2 - this->snap_.baseline.co2;
      const float d_pm = cur.pm25 - this->snap_.baseline.pm25;
      if ((d_co2 <= -50.0f && d_pm >= 5.0f) || (d_pm <= -5.0f && d_co2 >= 50.0f))
        this->snap_.mixed_changes = true;
    }

    const float improve_step = this->snap_.targets_co2 ? 50.0f : std::max(5.0f, base * 0.15f);
    const float worsen_step = this->snap_.targets_co2 ? 50.0f : 5.0f;
    const float clear_tgt = this->snap_.targets_co2 ? co2_clear_target : pm25_clear_target;
    const bool min_base_for_pct = this->snap_.targets_co2 ? (base >= 450.0f) : (base >= 10.0f);

    if (this->snap_.elapsed_s < 120u || this->snap_.coverage_pct < 50) {
      this->snap_.outcome = ActionOutcome::INCONCLUSIVE;
    } else if (now_v <= clear_tgt && delta < 0.0f && (base > clear_tgt || -delta >= improve_step * 0.5f)) {
      this->snap_.target_reached = true;
      this->snap_.outcome = ActionOutcome::TARGET_REACHED;
    } else if (delta <= -improve_step) {
      this->snap_.outcome = ActionOutcome::IMPROVING;
    } else if (delta >= worsen_step) {
      this->snap_.outcome = ActionOutcome::WORSENING;
    } else if (this->snap_.elapsed_s >= 300u) {
      this->snap_.outcome = ActionOutcome::NO_CHANGE;
    } else {
      this->snap_.outcome = ActionOutcome::INCONCLUSIVE;
    }

    this->snap_.confidence =
        (this->snap_.coverage_pct >= 75 && this->snap_.elapsed_s >= 300u)
            ? TrendConfidence::HIGH
            : (this->snap_.coverage_pct >= 50 && this->snap_.elapsed_s >= 120u)
                  ? TrendConfidence::MEDIUM
                  : TrendConfidence::LOW;

    if (min_base_for_pct && (this->snap_.outcome == ActionOutcome::IMPROVING ||
                             this->snap_.outcome == ActionOutcome::TARGET_REACHED ||
                             this->snap_.outcome == ActionOutcome::WORSENING)) {
      this->snap_.pct_change = (delta / base) * 100.0f;
    } else {
      this->snap_.pct_change = NAN;
    }

    char buf[88];
    const char *mname = this->snap_.targets_co2 ? "CO2" : "PM2.5";
    const char *unit = this->snap_.targets_co2 ? "ppm" : "ug/m3";
    std::snprintf(buf, sizeof(buf), "%s %.0f->%.0f %s (%s)", mname, base, now_v, unit,
                  action_outcome_label(this->snap_.outcome));
    this->snap_.summary = buf;
  }

  void finish(uint32_t now_s) {
    if (!this->snap_.active)
      return;
    this->snap_.active = false;
    this->snap_.recent_visible = true;
    this->snap_.ended_s = now_s;
    this->snap_.elapsed_s = now_s >= this->snap_.started_s ? (now_s - this->snap_.started_s) : this->snap_.elapsed_s;
  }

  void cancel(uint32_t now_s) {
    if (!this->snap_.active)
      return;
    this->snap_.active = false;
    this->snap_.recent_visible = true;
    this->snap_.ended_s = now_s;
    this->snap_.outcome = ActionOutcome::CANCELLED;
    this->snap_.summary = std::string(action_type_label(this->snap_.type)) + " cancelled";
  }

  const ActionSnapshot &snapshot() const { return this->snap_; }

 private:
  struct Ring3 {
    float v[3]{NAN, NAN, NAN};
    uint8_t n{0};
    uint8_t idx{0};
  };

  static void push_ring_(Ring3 &r, float val) {
    r.v[r.idx] = val;
    r.idx = (r.idx + 1) % 3;
    if (r.n < 3) ++r.n;
  }

  static float median_ring_(const Ring3 &r) {
    if (r.n == 0) return NAN;
    if (r.n == 1) return r.v[0];
    if (r.n == 2) return 0.5f * (r.v[0] + r.v[1]);
    float a = r.v[0], b = r.v[1], c = r.v[2];
    if (a > b) std::swap(a, b);
    if (b > c) std::swap(b, c);
    if (a > b) std::swap(a, b);
    return b;
  }

  ActionSnapshot snap_{};
  Ring3 co2_ring_{}, pm25_ring_{}, pm10_ring_{}, temp_ring_{}, humi_ring_{};
  uint32_t baseline_ts_s_{0};
  uint32_t co2_base_ts_s_{0};
  uint32_t pm25_base_ts_s_{0};
  uint32_t last_sample_s_{0};
  uint32_t last_fresh_s_{0};
  uint16_t valid_ticks_{0};
  uint16_t total_ticks_{0};
};

}  // namespace cgdn1_advisor
