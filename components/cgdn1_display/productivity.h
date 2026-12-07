#pragma once

#include <algorithm>
#include <array>
#include <cstdint>
#include <string_view>

namespace esphome::cgdn1_productivity {

constexpr uint32_t MAX_DURATION = 24u * 60 * 60 * 1000;
constexpr uint32_t EVENT_GRACE = 300;
constexpr size_t COUNTDOWNS = 3;
constexpr size_t UPCOMING = 4;

enum class State : uint8_t { Idle, Running, Paused, Complete, Cancelled, Waiting };
enum class Action : uint8_t { Pause, Resume, Cancel, Restart, Reset, Extend, Skip };
enum class Phase : uint8_t { Focus, ShortBreak, LongBreak };
enum class Category : uint8_t { Timer, Focus, Alarm, Reminder, Environmental, Infrastructure, General };
constexpr size_t CATEGORY_COUNT = 7;
enum class Disposition : uint8_t { Upcoming, Active, Snoozed, Dismissed, Expired };
enum class Environment : uint8_t { Normal, Context, BreakOnly, UrgentOnly };
enum class View : uint8_t { Automatic, Timer, Stopwatch, Focus, Agenda };

template<size_t N> using Text = std::array<char, N + 1>;
using Label = Text<24>;
using Body = Text<48>;
using EventId = Text<24>;

template<size_t N> bool copy_text(std::array<char, N> &out, std::string_view in) {
  if (in.size() >= N) return false;
  for (unsigned char c : in)
    if (c < 32 || c > 126) return false;
  out.fill(0);
  std::copy(in.begin(), in.end(), out.begin());
  return true;
}

inline bool valid_id(std::string_view id) {
  if (id.empty() || id.size() > 24) return false;
  for (char c : id)
    if (!(c >= '0' && c <= '9') && !(c >= 'a' && c <= 'z') && c != '-') return false;
  return true;
}

struct Session {
  State state{State::Idle};
  uint32_t total{0};  // Zero identifies a stopwatch.
  uint32_t elapsed{0}, sampled{0};
  uint16_t start_seq{0};  // Monotonic non-zero sequence bumped on start/restart/phase start.
  Label label{};

  bool active() const { return state == State::Running || state == State::Paused || state == State::Waiting; }
  uint32_t remaining() const { return total - std::min(total, elapsed); }

  void start(uint32_t now, uint32_t duration) {
    state = State::Running;
    elapsed = 0;
    total = duration;
    sampled = now;
    if (++start_seq == 0) ++start_seq;
  }

  bool tick(uint32_t now) {
    if (state != State::Running) return false;
    const auto limit = total ? total : MAX_DURATION;
    elapsed += std::min(now - sampled, limit - elapsed);
    sampled = now;
    if (elapsed < limit) return false;
    state = State::Complete;
    return true;
  }

  bool apply(Action action, uint32_t now, uint32_t extra = 0) {
    switch (action) {
      case Action::Pause:
        if (state != State::Running) return false;
        state = State::Paused;
        return true;
      case Action::Resume:
        if (state != State::Paused && state != State::Waiting) return false;
        state = State::Running;
        sampled = now;
        return true;
      case Action::Cancel:
        if (!active()) return false;
        state = State::Cancelled;
        return true;
      case Action::Restart:
        if (state == State::Idle) return false;
        start(now, total);
        return true;
      case Action::Reset: {
        const auto seq = start_seq;
        *this = {};
        start_seq = seq;
        return true;
      }
      case Action::Extend:
        if (!total || !extra || extra > MAX_DURATION - total || !active()) return false;
        total += extra;
        return true;
      default: return false;
    }
  }
};

struct FocusSettings {
  uint32_t work{1500000}, rest{300000}, long_rest{900000};
  uint8_t cycles{4};
  bool automatic{false}, notify{true};
  Environment environment{Environment::Normal};
  Label label{};

  bool valid() const {
    constexpr uint32_t limit = 3u * 60 * 60 * 1000;
    return work >= 60000 && work <= limit && rest >= 60000 && rest <= limit &&
           long_rest >= 60000 && long_rest <= limit && cycles >= 1 && cycles <= 12 &&
           environment <= Environment::UrgentOnly;
  }
};

struct Occurrence {
  EventId id{};
  Label label{};
  Body body{};
  uint8_t profile_slot{0};
  uint32_t due{0}, expires{0}, snoozed_until{0};
  Category category{Category::Reminder};
  Disposition disposition{Disposition::Upcoming};
};

struct Policy {
  bool enabled{true}, oled{true}, led{true}, wake{false};
};

class Engine {
 public:
  std::array<Session, COUNTDOWNS> timers{};
  Session stopwatch{}, focus{};
  std::array<uint32_t, 4> lap_totals{};
  uint8_t lap_count{0};

  bool record_lap(uint32_t now) {
    if (stopwatch.state != State::Running || lap_count == lap_totals.size()) return false;
    stopwatch.tick(now);
    if (stopwatch.elapsed == (lap_count ? lap_totals[lap_count - 1] : 0)) return false;
    lap_totals[lap_count++] = stopwatch.elapsed;
    ++revision;
    return true;
  }

  bool clear_laps() {
    if (!lap_count) return false;
    lap_count = 0;
    ++revision;
    return true;
  }
  FocusSettings settings{};
  Phase phase{Phase::Focus};
  uint8_t cycle{1};
  std::array<Occurrence, UPCOMING * 2> agenda{};  // Upcoming and recent actionable occurrences.
  std::array<Policy, CATEGORY_COUNT> policy{{{}, {}, {}, {}, {true, true, true, true},
                                            {true, true, true, true}, {true, true, true, true}}};
  View view{View::Automatic};
  uint8_t timer_view{0};
  uint32_t revision{0};

  bool attention(uint32_t now) const {
    for (const auto &item : agenda)
      if (item.disposition == Disposition::Active) return true;
    if (focus.state == State::Waiting) return true;
    for (const auto &timer : timers)
      if (timer.state == State::Complete && now - timer.sampled < EVENT_GRACE * 1000) return true;
    return false;
  }

  // Counting right now. A paused session does not keep its page on screen.
  bool running() const {
    if (focus.state == State::Running || stopwatch.state == State::Running) return true;
    for (const auto &timer : timers)
      if (timer.state == State::Running) return true;
    return false;
  }

  bool active() const {
    if (focus.active() || stopwatch.active()) return true;
    for (const auto &timer : timers)
      if (timer.active()) return true;
    return false;
  }

  View selected_view() const {
    if (view != View::Automatic) return view;
    if (focus.active()) return View::Focus;
    for (const auto &timer : timers) if (timer.active() || timer.state == State::Complete) return View::Timer;
    if (stopwatch.active()) return View::Stopwatch;
    return View::Agenda;
  }

  uint8_t selected_timer() const {
    if (view != View::Automatic) return timer_view;
    for (uint8_t slot = 0; slot < COUNTDOWNS; ++slot) if (timers[slot].active()) return slot;
    for (uint8_t slot = 0; slot < COUNTDOWNS; ++slot) if (timers[slot].state == State::Complete) return slot;
    return 0;
  }

  Session *selected_session() {
    const auto selected = selected_view();
    if (selected == View::Timer) return &timers[selected_timer()];
    if (selected == View::Stopwatch) return &stopwatch;
    if (selected == View::Focus) return &focus;
    return nullptr;
  }

  bool holding() const {
    if (!hold_active_) return false;
    const auto *focused = session_at_(focused_slot_);
    return focused && focused->state == State::Running;
  }

  int8_t focused_slot() const { return focused_slot_; }

  bool take_focus_request() {
    const bool pending = focus_request_;
    focus_request_ = false;
    return pending;
  }

  void release_hold() {
    hold_active_ = false;
    focus_request_ = false;
  }

  void select_view(View next_view, uint8_t next_timer) {
    view = next_view;
    timer_view = next_timer;
    if (hold_active_ && !view_matches_slot_(focused_slot_)) hold_active_ = false;
    ++revision;
  }

  bool start_timer(size_t slot, uint32_t now, uint32_t duration, std::string_view label) {
    if (slot >= timers.size() || timers[slot].active() || duration < 1000 || duration > MAX_DURATION ||
        !copy_text(timers[slot].label, label)) return false;
    timers[slot].start(now, duration);
    focus_slot_(static_cast<int8_t>(slot));
    ++revision;
    return true;
  }

  bool start_stopwatch(uint32_t now) {
    if (stopwatch.active()) return false;
    stopwatch.start(now, 0);
    lap_count = 0;
    focus_slot_(3);
    ++revision;
    return true;
  }

  bool start_focus(uint32_t now, const FocusSettings &value) {
    if (!value.valid() || focus.active()) return false;
    settings = value;
    focus.label = value.label;
    restart_focus_(now);
    focus_slot_(4);
    ++revision;
    return true;
  }

  bool command(Session &session, Action action, uint32_t now, uint32_t extra = 0) {
    if (&session == &focus && action == Action::Restart && session.state != State::Idle) {
      restart_focus_(now);
    } else if (&session == &focus && action == Action::Skip && session.active()) {
      advance_(now);
    } else if (!session.apply(action, now, extra)) {
      return false;
    }
    if (&session == &stopwatch && (action == Action::Reset || action == Action::Restart)) lap_count = 0;
    const int8_t slot = slot_of_(session);
    if (action == Action::Restart || action == Action::Resume) {
      focus_slot_(slot);
    } else if ((action == Action::Pause || action == Action::Cancel || action == Action::Reset) &&
               slot == focused_slot_) {
      hold_active_ = false;
      focus_request_ = false;
    } else if (action == Action::Skip && slot == 4 && focused_slot_ == 4 && focus.state != State::Running) {
      hold_active_ = false;
      focus_request_ = false;
    }
    ++revision;
    return true;
  }

  bool allow_advisory(bool urgent) const {
    if (urgent || !focus.active() || settings.environment == Environment::Normal) return true;
    return settings.environment == Environment::BreakOnly && phase != Phase::Focus;
  }

  Policy alert_policy(Category category, bool urgent = false) const {
    if (category == Category::Environmental && urgent) return {true, true, true, true};
    return policy[static_cast<size_t>(category)];
  }

  // The router supplies an occurrence ID, rather than the ID of a recurring definition.
  bool schedule(const Occurrence &item, uint32_t wall) {
    if (!wall || !valid_id(item.id.data()) || item.due > wall + 172800u || item.expires <= wall ||
        item.expires <= item.due || item.expires - item.due > EVENT_GRACE ||
        (item.category != Category::Alarm && item.category != Category::Reminder)) return false;
    for (const auto &slot : agenda)
      if (slot.id[0] && std::string_view(slot.id.data()) == item.id.data()) return true;
    for (auto &slot : agenda) {
      if (slot.id[0] && wall < slot.expires) continue;
      slot = item;
      slot.disposition = Disposition::Upcoming;
      ++revision;
      return true;
    }
    return false;
  }

  void reconcile(const std::array<Occurrence, UPCOMING> &upcoming, uint32_t wall) {
    for (auto &existing : agenda) {
      if (!existing.id[0] || existing.disposition != Disposition::Upcoming || existing.due <= wall) continue;
      if (std::string_view(existing.id.data()).rfind("cal-", 0) == 0) continue;
      const auto match = std::find_if(upcoming.begin(), upcoming.end(), [&](const auto &item) { return item.id == existing.id; });
      if (match == upcoming.end()) {
        existing = {};
        ++revision;
      } else if (existing.label != match->label || existing.body != match->body || existing.category != match->category) {
        existing = *match;
        ++revision;
      }
    }
    for (const auto &item : upcoming)
      if (item.id[0] && item.due > wall) schedule(item, wall);
  }

  bool acknowledge(std::string_view id, uint32_t now, bool snooze, uint32_t wall) {
    for (auto &item : agenda) {
      if (std::string_view(item.id.data()) != id || item.disposition != Disposition::Active) continue;
      item.disposition = snooze ? Disposition::Snoozed : Disposition::Dismissed;
      item.snoozed_until = now + EVENT_GRACE * 1000;
      if (snooze && wall) item.expires = wall + EVENT_GRACE * 2;
      ++revision;
      return true;
    }
    return false;
  }

  template<typename Notify> void tick(uint32_t now, uint32_t wall, Notify notify) {
    for (size_t slot = 0; slot < timers.size(); ++slot) {
      if (!timers[slot].tick(now)) continue;
      ++revision;
      notify(Category::Timer, slot, timers[slot].label.data(), "Timer complete", "");
    }
    if (stopwatch.tick(now)) ++revision;
    if (focus.tick(now)) {
      const auto ended = phase;
      advance_(now);
      ++revision;
      if (settings.notify)
        notify(Category::Focus, cycle, focus.label.data(), ended == Phase::Focus ? "Focus complete" : "Break complete", "");
    }
    if (hold_active_) {
      const auto *focused = session_at_(focused_slot_);
      if (!focused || focused->state != State::Running) hold_active_ = false;
    }
    for (size_t index = 0; index < agenda.size(); ++index) {
      auto &item = agenda[index];
      if (!item.id[0] || item.disposition >= Disposition::Dismissed) continue;
      if (wall && wall >= item.expires) {
        item.disposition = Disposition::Expired;
        ++revision;
        continue;
      }
      const bool due = item.disposition == Disposition::Upcoming && wall && wall >= item.due;
      const bool snooze_over = item.disposition == Disposition::Snoozed && int32_t(now - item.snoozed_until) >= 0;
      if (!due && !snooze_over) continue;
      item.disposition = Disposition::Active;
      ++revision;
      notify(item.category, index, item.label.data(), item.body.data(), item.id.data());
    }
  }

 private:
  int8_t slot_of_(const Session &session) const {
    for (size_t i = 0; i < timers.size(); ++i)
      if (&session == &timers[i]) return static_cast<int8_t>(i);
    if (&session == &stopwatch) return 3;
    if (&session == &focus) return 4;
    return -1;
  }

  const Session *session_at_(int8_t slot) const {
    if (slot >= 0 && slot < static_cast<int8_t>(COUNTDOWNS)) return &timers[static_cast<size_t>(slot)];
    if (slot == 3) return &stopwatch;
    if (slot == 4) return &focus;
    return nullptr;
  }

  bool view_matches_slot_(int8_t slot) const {
    const auto sv = selected_view();
    if (slot >= 0 && slot < static_cast<int8_t>(COUNTDOWNS))
      return sv == View::Timer && selected_timer() == static_cast<uint8_t>(slot);
    if (slot == 3) return sv == View::Stopwatch;
    if (slot == 4) return sv == View::Focus;
    return false;
  }

  void focus_slot_(int8_t slot) {
    if (slot < 0 || slot > 4) return;
    focused_slot_ = slot;
    hold_active_ = true;
    focus_request_ = true;
    if (slot < static_cast<int8_t>(COUNTDOWNS)) {
      view = View::Timer;
      timer_view = static_cast<uint8_t>(slot);
    } else if (slot == 3) {
      view = View::Stopwatch;
    } else {
      view = View::Focus;
    }
  }

  void restart_focus_(uint32_t now) {
    cycle = 1;
    phase = Phase::Focus;
    focus.start(now, settings.work);
  }

  void advance_(uint32_t now) {
    if (phase == Phase::LongBreak) {
      focus.state = State::Complete;
      return;
    }
    if (phase == Phase::Focus) {
      phase = cycle == settings.cycles ? Phase::LongBreak : Phase::ShortBreak;
    } else {
      ++cycle;
      phase = Phase::Focus;
    }
    focus.start(now, phase == Phase::Focus ? settings.work : phase == Phase::ShortBreak ? settings.rest : settings.long_rest);
    if (!settings.automatic) focus.state = State::Waiting;
  }

  int8_t focused_slot_{-1};  // 0..2 = timers[0..2], 3 = stopwatch, 4 = focus, -1 = none
  bool hold_active_{false};
  bool focus_request_{false};
};

inline std::string_view take_word(std::string_view &line) {
  const auto end = line.find(' ');
  const auto word = line.substr(0, end);
  line = end == std::string_view::npos ? std::string_view{} : line.substr(end + 1);
  return word;
}

inline uint32_t take_number(std::string_view &line, uint32_t max) {
  const auto word = take_word(line);
  if (word.empty() || word.size() > 8) return UINT32_MAX;
  uint32_t number = 0;
  for (char c : word) {
    if (c < '0' || c > '9') return UINT32_MAX;
    number = number * 10 + (c - '0');
  }
  return number <= max ? number : UINT32_MAX;
}

// The same small, allowlisted command grammar backs the Digest Web UI and MQTT.
inline bool apply_command(Engine &engine, std::string_view text, uint32_t now, uint32_t wall) {
  if (text.empty() || text.size() > 96) return false;
  const auto target = take_word(text);
  const auto verb = take_word(text);
  if (target == "view") {
    const auto selection = take_number(text, static_cast<unsigned>(View::Agenda));
    const auto slot = take_number(text, COUNTDOWNS - 1);
    if (verb != "select" || selection == UINT32_MAX || slot == UINT32_MAX || !text.empty()) return false;
    engine.select_view(static_cast<View>(selection), static_cast<uint8_t>(slot));
    return true;
  }
  if (target == "event") {
    return valid_id(text) && (verb == "dismiss" || verb == "snooze") &&
           engine.acknowledge(text, now, verb == "snooze", wall);
  }
  if (target == "policy") {
    const auto category = take_number(text, engine.policy.size() - 1);
    const auto bits = take_number(text, 15);
    if (verb != "set" || category == UINT32_MAX || bits == UINT32_MAX || !text.empty()) return false;
    engine.policy[category] = {bool(bits & 1), bool(bits & 2), bool(bits & 4), bool(bits & 8)};
    ++engine.revision;
    return true;
  }
  Session *session = nullptr;
  if (target == "timer") {
    const auto slot = take_number(text, COUNTDOWNS - 1);
    if (slot == UINT32_MAX) return false;
    if (verb == "start") {
      const auto seconds = take_number(text, MAX_DURATION / 1000);
      return seconds != UINT32_MAX && engine.start_timer(slot, now, seconds * 1000, text);
    }
    session = &engine.timers[slot];
  } else if (target == "stopwatch") {
    if (verb == "start") return text.empty() && engine.start_stopwatch(now);
    if (verb == "lap") return text.empty() && engine.record_lap(now);
    if (verb == "clear-laps") return text.empty() && engine.clear_laps();
    session = &engine.stopwatch;
  } else if (target == "focus") {
    if (verb == "start") {
      FocusSettings settings;
      const auto work = take_number(text, 180), rest = take_number(text, 180), long_rest = take_number(text, 180);
      const auto cycles = take_number(text, 12), automatic = take_number(text, 1), notify = take_number(text, 1);
      const auto environment = take_number(text, static_cast<uint8_t>(Environment::UrgentOnly));
      if (work == UINT32_MAX || rest == UINT32_MAX || long_rest == UINT32_MAX || cycles == UINT32_MAX ||
          automatic == UINT32_MAX || notify == UINT32_MAX || environment == UINT32_MAX ||
          !copy_text(settings.label, text)) return false;
      settings.work = work * 60000;
      settings.rest = rest * 60000;
      settings.long_rest = long_rest * 60000;
      settings.cycles = cycles;
      settings.automatic = automatic;
      settings.notify = notify;
      settings.environment = static_cast<Environment>(environment);
      return engine.start_focus(now, settings);
    }
    session = &engine.focus;
  }
  if (!session) return false;
  if (verb == "extend" && target == "timer") {
    const auto seconds = take_number(text, MAX_DURATION / 1000);
    return seconds != UINT32_MAX && text.empty() && engine.command(*session, Action::Extend, now, seconds * 1000);
  }
  if (!text.empty()) return false;
  if (verb == "pause") return engine.command(*session, Action::Pause, now);
  if (verb == "resume") return engine.command(*session, Action::Resume, now);
  if (verb == "cancel") return engine.command(*session, Action::Cancel, now);
  if (verb == "restart") return engine.command(*session, Action::Restart, now);
  if (verb == "reset" && target != "focus") return engine.command(*session, Action::Reset, now);
  return verb == "skip" && target == "focus" && engine.command(*session, Action::Skip, now);
}

inline const char *state_name(State value) {
  constexpr const char *names[]{"Idle", "Running", "Paused", "Complete", "Cancelled", "Ready"};
  return names[static_cast<uint8_t>(value)];
}

inline const char *phase_name(Phase value) {
  constexpr const char *names[]{"Focus", "Short break", "Long break"};
  return names[static_cast<uint8_t>(value)];
}

inline Category external_category(std::string_view id) {
  for (const auto prefix : {"tx-", "nas-", "bkp-", "net-"})
    if (id.rfind(prefix, 0) == 0) return Category::Infrastructure;
  return Category::General;
}

}  // namespace esphome::cgdn1_productivity
