#pragma once
// Constrained trigger-condition-action engine (V0.7 module A).
// Header-only, no ESPHome includes. Rules are plain data: there is no scripting, no shell and no
// network action. Actions come from a fixed allowlist, never feed back into the sensor inputs and
// never trigger another rule. Execution is bounded by a small queue and a rolling-hour budget.
// Rule definitions are shared with room profiles (module B) and outcomes feed V0.8 history.
#include <array>
#include <cmath>
#include <cstdint>

namespace cgdn1_advisor {
namespace automation {

constexpr uint8_t MAX_RULES = 8;
constexpr uint8_t QUEUE_SIZE = 4;
constexpr uint8_t HOURLY_BUDGET = 12;              // total executions per rolling hour across rules
constexpr uint32_t MAX_SAMPLE_AGE_MS = 180000;     // stale inputs never fire a rule
constexpr uint16_t MAX_DURATION_S = 3600;
constexpr uint32_t MIN_COOLDOWN_S = 60;
constexpr uint32_t MAX_COOLDOWN_S = 86400;
constexpr uint8_t TEMPLATE_COUNT = 5;

enum class Metric : uint8_t { CO2 = 0, PM1, PM25, PM10, TEMP, RH, FOCUS_ACTIVE, TIMER_DONE, COUNT };
enum class Compare : uint8_t { ABOVE = 0, BELOW };
// Allowlisted actions. param meaning: NOTIFY template 0-7, LED_FLASH palette key 0-9,
// WAKE_OLED unused, SHOW_PAGE built-in page id (0-17). All are transient and reversible.
enum class Action : uint8_t { NOTIFY = 0, LED_FLASH, WAKE_OLED, SHOW_PAGE, PROFILE, COUNT };
enum class Outcome : uint8_t {
  NONE = 0, FIRED, WAITING_DURATION, COOLDOWN, STALE, OUTSIDE_WINDOW, DUPLICATE, RATE_LIMITED,
  QUEUE_FULL, DISABLED, DRY_RUN_WOULD_FIRE, COUNT
};

struct Rule {
  uint8_t id{0};            // stable, 1..MAX_RULES; 0 means empty slot
  bool enabled{false};
  Metric metric{Metric::CO2};
  Compare compare{Compare::ABOVE};
  float threshold{1000};
  float hysteresis{50};     // clears only after crossing back by this margin (>= 0)
  uint16_t duration_s{60};  // condition must hold continuously this long
  uint16_t window_start{0}; // minutes since local midnight; equal start/end means always
  uint16_t window_end{0};
  uint32_t cooldown_s{1800};
  Action action{Action::NOTIFY};
  uint8_t param{0};
};

inline bool metric_range(Metric m, float v) {
  switch (m) {
    case Metric::CO2: return v >= 400 && v <= 5000;
    case Metric::PM1: case Metric::PM25: case Metric::PM10: return v >= 1 && v <= 1000;
    case Metric::TEMP: return v >= -10 && v <= 50;
    case Metric::RH: return v >= 5 && v <= 95;
    default: return v == 1;  // boolean triggers use the fixed value 1
  }
}

inline bool boolean_metric(Metric m) { return m == Metric::FOCUS_ACTIVE || m == Metric::TIMER_DONE; }

inline bool valid_rule(const Rule &r) {
  if (r.id < 1 || r.id > MAX_RULES) return false;
  if (r.metric >= Metric::COUNT || r.compare > Compare::BELOW || r.action >= Action::COUNT) return false;
  if (!std::isfinite(r.threshold) || !std::isfinite(r.hysteresis) || r.hysteresis < 0) return false;
  if (!metric_range(r.metric, r.threshold)) return false;
  if (!boolean_metric(r.metric) && r.hysteresis > std::fabs(r.threshold) * 0.5f + 1) return false;
  if (r.duration_s > MAX_DURATION_S || r.window_start > 1439 || r.window_end > 1439) return false;
  if (r.cooldown_s < MIN_COOLDOWN_S || r.cooldown_s > MAX_COOLDOWN_S) return false;
  switch (r.action) {
    case Action::NOTIFY: return r.param <= 7;
    case Action::LED_FLASH: return r.param <= 9;
    case Action::SHOW_PAGE: return r.param <= 17;
    case Action::PROFILE: return r.param >= 1 && r.param <= 8;
    default: return r.param == 0;
  }
}

// Editable starting points. The dashboard stages one as a draft; nothing applies until saved.
inline Rule template_rule(uint8_t index, uint8_t id) {
  Rule r;
  r.id = id; r.enabled = true;
  switch (index) {
    case 0: r.metric = Metric::CO2; r.threshold = 1200; r.hysteresis = 100; r.duration_s = 300; break;
    case 1: r.metric = Metric::PM25; r.threshold = 35; r.hysteresis = 5; r.duration_s = 120;
            r.action = Action::LED_FLASH; r.param = 3; r.cooldown_s = 3600; break;
    case 2: r.metric = Metric::RH; r.compare = Compare::BELOW; r.threshold = 30; r.hysteresis = 3;
            r.duration_s = 900; r.cooldown_s = 7200; break;
    case 3: r.metric = Metric::TEMP; r.threshold = 28; r.hysteresis = 1; r.duration_s = 600;
            r.action = Action::SHOW_PAGE; r.param = 4; r.cooldown_s = 3600; break;
    default: r.metric = Metric::TIMER_DONE; r.threshold = 1; r.hysteresis = 0; r.duration_s = 0;
             r.action = Action::WAKE_OLED; r.cooldown_s = 60; break;
  }
  return r;
}

struct Inputs {
  float value[size_t(Metric::COUNT)]{};
  uint32_t age_ms[size_t(Metric::COUNT)]{};  // time since the sample was received; UINT32_MAX = never
  bool known[size_t(Metric::COUNT)]{};
  uint32_t now_s{0};        // monotonic seconds
  uint16_t minute_of_day{0};
  bool time_valid{false};   // SNTP synchronised; windows never match without it
};

struct Pending { uint8_t rule{0}; Action action{Action::NOTIFY}; uint8_t param{0}; };

struct Status {
  Outcome last{Outcome::NONE};
  uint32_t last_s{0};
  uint16_t fired{0};
};

// Execution record for V0.8 history: one entry per outcome transition, newest overwrites oldest.
struct Record {
  uint32_t seq{0};      // monotonically increasing; 0 = empty
  uint32_t at_s{0};
  uint8_t rule{0};
  Outcome outcome{Outcome::NONE};
  Action action{Action::NOTIFY};
  uint8_t param{0};
};
constexpr uint8_t RECORD_RING = 16;

class Engine {
 public:
  const Record &record(uint8_t i) const { return records_[i % RECORD_RING]; }
  uint32_t record_seq() const { return seq_; }
  // Replaces a slot; invalid definitions are rejected and leave the engine unchanged.
  bool set_rule(const Rule &r) {
    if (!valid_rule(r)) return false;
    const auto i = r.id - 1;
    rules_[i] = r;
    state_[i] = RuleState{};
    status_[i] = Status{};
    return true;
  }
  bool clear_rule(uint8_t id) {
    if (id < 1 || id > MAX_RULES) return false;
    rules_[id - 1] = Rule{};
    state_[id - 1] = RuleState{};
    status_[id - 1] = Status{};
    return true;
  }
  const Rule &rule(uint8_t id) const { return rules_[id - 1]; }
  const Status &status(uint8_t id) const { return status_[id - 1]; }
  uint8_t queued() const { return count_; }

  // One evaluation pass. Queued actions are executed by the caller via pop(); this function only
  // decides. In dry-run mode the caller passes a copy of the engine so live state never changes.
  void evaluate(const Inputs &in, bool dry_run = false) {
    roll_budget(in.now_s);
    for (uint8_t i = 0; i < MAX_RULES; i++) {
      const Rule &r = rules_[i];
      if (r.id == 0) continue;
      note(i, in, evaluate_one(i, r, in, dry_run));
    }
  }

  bool pop(Pending &out) {
    if (!count_) return false;
    out = queue_[0];
    for (uint8_t i = 1; i < count_; i++) queue_[i - 1] = queue_[i];
    count_--;
    return true;
  }

 private:
  struct RuleState {
    bool latched{false};      // condition tripped and not yet cleared past hysteresis
    bool holding{false};
    uint32_t hold_since_s{0};
    bool fired_once{false};
    uint32_t last_fire_s{0};
    bool queued{false};
  };

  Outcome evaluate_one(uint8_t i, const Rule &r, const Inputs &in, bool dry_run) {
    auto &st = state_[i];
    if (!r.enabled) { st = RuleState{}; return Outcome::DISABLED; }
    const auto m = size_t(r.metric);
    if (!in.known[m] || in.age_ms[m] > MAX_SAMPLE_AGE_MS || !std::isfinite(in.value[m])) {
      st.holding = false;  // unknown data never counts towards a duration
      return Outcome::STALE;
    }
    const float v = in.value[m];
    bool tripped = r.compare == Compare::ABOVE ? v >= r.threshold : v <= r.threshold;
    const bool clear = r.compare == Compare::ABOVE ? v < r.threshold - r.hysteresis
                                                    : v > r.threshold + r.hysteresis;
    if (st.latched && !clear) tripped = true;  // hysteresis band keeps the condition latched
    if (!tripped) {
      st.holding = false;
      st.latched = false;
      return Outcome::NONE;
    }
    if (!in_window(r, in)) { st.holding = false; return Outcome::OUTSIDE_WINDOW; }
    if (!st.holding) { st.holding = true; st.hold_since_s = in.now_s; }
    if (in.now_s - st.hold_since_s < r.duration_s) return Outcome::WAITING_DURATION;
    if (st.latched) return Outcome::DUPLICATE;  // already acted for this episode
    if (st.fired_once && in.now_s - st.last_fire_s < r.cooldown_s) return Outcome::COOLDOWN;
    if (st.queued) return Outcome::DUPLICATE;
    if (budget_used_ >= HOURLY_BUDGET) return Outcome::RATE_LIMITED;
    if (count_ >= QUEUE_SIZE) return Outcome::QUEUE_FULL;
    if (dry_run) return Outcome::DRY_RUN_WOULD_FIRE;
    queue_[count_++] = {r.id, r.action, r.param};
    st.latched = true;
    st.fired_once = true;
    st.last_fire_s = in.now_s;
    budget_used_++;
    return Outcome::FIRED;
  }

  static bool in_window(const Rule &r, const Inputs &in) {
    if (r.window_start == r.window_end) return true;
    if (!in.time_valid) return false;
    const auto t = in.minute_of_day;
    return r.window_start < r.window_end ? (t >= r.window_start && t < r.window_end)
                                         : (t >= r.window_start || t < r.window_end);
  }

  void note(uint8_t i, const Inputs &in, Outcome o) {
    if (o == Outcome::NONE && status_[i].last == Outcome::NONE) return;
    if (o != status_[i].last && o != Outcome::DISABLED) {
      auto &rec = records_[seq_ % RECORD_RING];
      rec = {++seq_, in.now_s, rules_[i].id, o, rules_[i].action, rules_[i].param};
    }
    status_[i].last = o;
    status_[i].last_s = in.now_s;
    if (o == Outcome::FIRED) status_[i].fired++;
  }

  void roll_budget(uint32_t now_s) {
    if (now_s - budget_start_s_ >= 3600) { budget_start_s_ = now_s; budget_used_ = 0; }
  }

  std::array<Rule, MAX_RULES> rules_{};
  std::array<RuleState, MAX_RULES> state_{};
  std::array<Status, MAX_RULES> status_{};
  std::array<Pending, QUEUE_SIZE> queue_{};
  std::array<Record, RECORD_RING> records_{};
  uint32_t seq_{0};
  uint8_t count_{0};
  uint8_t budget_used_{0};
  uint32_t budget_start_s_{0};
};

}  // namespace automation
}  // namespace cgdn1_advisor
