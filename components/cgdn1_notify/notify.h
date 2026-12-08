// notify.h - MQTT notifications and questions on the CGDN1 screen (ours, not stock).
//
// Pure C++ (no ESPHome includes) so the host tests (tests/test_notify.py) compile it with the
// system compiler. The ESPHome glue (MQTT topics + JSON parsing, the touch slider, the display
// lambda, display wake) is in cgdn1.yaml.
//
// A message is a text (+ optional title) shown full screen for `timeout` seconds. Without
// actions it is a notification: any gesture dismisses it. With actions (gesture -> label) it is
// a question: only a mapped gesture answers it, every other one is swallowed. A message with an
// `id` reports how it left the screen (Outcome): the gesture that answered it, "dismissed",
// "timeout", "cleared" or "dropped". The timer starts when the message is first drawn (not while
// the panel is dark or the boot screen is up). One message is shown, up to MAX_WAITING more
// wait in arrival order; a message with the id of one already queued replaces it in place.
#pragma once

#include <cstddef>
#include <cstdint>
#include <deque>
#include <functional>
#include <string>
#include <vector>

namespace cgdn1_notify {

// The gestures an action can use (cgdn1_touch names; long_touch, 7.2 s still, is left out).
enum Gesture : uint8_t { TAP_LEFT, TAP_CENTRE, TAP_RIGHT, SWIPE_LEFT, SWIPE_RIGHT, GESTURE_COUNT };
static const char *const GESTURE_NAMES[GESTURE_COUNT] = {"tap_left", "tap_centre", "tap_right", "swipe_left",
                                                         "swipe_right"};

inline int gesture_index(const std::string &name) {
  for (int g = 0; g < GESTURE_COUNT; g++)
    if (name == GESTURE_NAMES[g])
      return g;
  return -1;
}

static constexpr int32_t DEFAULT_NOTE_S = 10;      // notification on screen
static constexpr int32_t DEFAULT_QUESTION_S = 60;  // question waiting for an answer
static constexpr int32_t MAX_TIMEOUT_S = 3600;     // OLED: timed notifications stay bounded
static constexpr size_t MAX_WAITING = 4;           // behind the shown timed one
static constexpr size_t MAX_PERSISTENT = 2;        // separate bounded persistent queue (RAM only)
static constexpr uint32_t PERSISTENT_SNOOZE_MS = 300000u;    // 5 min snooze
static constexpr uint32_t PERSISTENT_LED_PULSE_MS = 30000u;  // 30 s LED pulse burst on arrival/snooze return
static constexpr size_t MAX_ID = 64, MAX_TITLE = 64, MAX_TEXT = 512, MAX_LABEL = 32;  // bytes

// Cuts s to at most n bytes without splitting a UTF-8 character.
inline void utf8_cut(std::string &s, size_t n) {
  if (s.size() <= n)
    return;
  while (n > 0 && (static_cast<uint8_t>(s[n]) & 0xC0) == 0x80)
    n--;
  s.resize(n);
}

// Drops the last UTF-8 character of s.
inline void utf8_pop(std::string &s) {
  while (!s.empty() && (static_cast<uint8_t>(s.back()) & 0xC0) == 0x80)
    s.pop_back();
  if (!s.empty())
    s.pop_back();
}

struct Message {
  std::string id, title, text;
  std::string labels[GESTURE_COUNT];  // empty = gesture not mapped
  int32_t timeout_s{0};               // <= 0: the default for the kind
  bool has_expiry{false};             // MQTT lease also runs while waiting or undrawn.
  uint32_t expires_at_ms{0};
  bool urgent{false};
  bool productivity{false};          // Low-priority alert from the productivity engine.
  bool led{true};                     // Allow the existing notification LED pulse.
  bool wake{true};                    // light a dark panel for it
  bool track_delivery{false};         // acknowledge actual first render and distinguish lease expiry
  bool persistent{false};             // stays active until acknowledged, cleared, or rebooted (RAM only)
  const char *source{nullptr};        // static provider tag for cards built from publisher data

  bool question() const {
    for (const auto &l : this->labels)
      if (!l.empty())
        return true;
    return false;
  }
};

// How a message with an id left the screen: response = the answering gesture's name, or
// dismissed / timeout / cleared / dropped; label = the answering action's label.
struct Outcome {
  std::string id, response, label;

  std::string json() const {
    std::string s = "{\"id\":";
    append_json_string(s, this->id);
    s += ",\"response\":";
    append_json_string(s, this->response);
    if (!this->label.empty()) {
      s += ",\"label\":";
      append_json_string(s, this->label);
    }
    s += '}';
    return s;
  }

  static void append_json_string(std::string &out, const std::string &v) {
    static const char HEX[] = "0123456789abcdef";
    out += '"';
    for (char c : v) {
      const uint8_t u = static_cast<uint8_t>(c);
      if (c == '"' || c == '\\') {
        out += '\\';
        out += c;
      } else if (u < 0x20) {
        out += "\\u00";
        out += HEX[u >> 4];
        out += HEX[u & 0xF];
      } else {
        out += c;
      }
    }
    out += '"';
  }
};

class Queue {
 public:
  /// Takes a parsed message: trims the fields to their limits, fills the default timeout. A
  /// message without text is refused (false). Persistent messages go into a separate bounded
  /// queue (MAX_PERSISTENT) behind timed messages so they never starve timed alerts.
  bool push(Message m) {
    utf8_cut(m.id, MAX_ID);
    utf8_cut(m.title, MAX_TITLE);
    utf8_cut(m.text, MAX_TEXT);
    for (auto &l : m.labels)
      utf8_cut(l, MAX_LABEL);
    if (m.text.empty())
      return false;
    if (m.persistent) {
      m.timeout_s = 0;
      m.has_expiry = false;
      if (!m.question()) {
        m.labels[TAP_LEFT] = "Dismiss";
        m.labels[TAP_RIGHT] = "Snooze 5m";
      }
      Entry entry{std::move(m)};
      entry.wake_pending = entry.m.wake;
      if (!entry.m.id.empty()) {
        for (size_t i = 0; i < this->persistent_.size(); i++) {
          if (this->persistent_[i].m.id != entry.m.id)
            continue;
          const Entry *before = this->active_entry_();
          this->persistent_[i] = std::move(entry);
          if (this->q_.empty() && this->active_entry_() == &this->persistent_[i]) {
            this->new_current_ = true;
            if (this->persistent_[i].wake_pending)
              this->wake_request_ = true;
          } else if (before != this->active_entry_()) {
            this->new_current_ = true;
          }
          return true;
        }
      }
      if (this->persistent_.size() >= MAX_PERSISTENT)
        return false;
      const Entry *before = this->active_entry_();
      this->persistent_.push_back(std::move(entry));
      if (this->q_.empty() && this->active_entry_() == &this->persistent_.back()) {
        this->new_current_ = true;
        if (this->persistent_.back().wake_pending)
          this->wake_request_ = true;
      } else if (before != this->active_entry_()) {
        this->new_current_ = true;
      }
      return true;
    }
    if (m.timeout_s <= 0)
      m.timeout_s = m.question() ? DEFAULT_QUESTION_S : DEFAULT_NOTE_S;
    if (m.timeout_s > MAX_TIMEOUT_S)
      m.timeout_s = MAX_TIMEOUT_S;
    Entry entry{std::move(m)};
    entry.wake_pending = entry.m.wake;
    if (entry.m.urgent && !this->q_.empty() && this->q_.front().m.productivity) {
      this->q_.push_front(std::move(entry));
      this->new_current_ = true;
      if (this->q_.front().wake_pending)
        this->wake_request_ = true;
      if (this->q_.size() > MAX_WAITING + 1) {
        this->report_(this->q_.back().m, "dropped");
        this->q_.pop_back();
      }
      return true;
    }
    if (!entry.m.id.empty()) {
      for (size_t i = 0; i < this->q_.size(); i++) {
        if (this->q_[i].m.id != entry.m.id)
          continue;
        this->q_[i] = std::move(entry);  // same id: new content, timer restarts when drawn
        if (i == 0) {
          this->new_current_ = true;
          if (this->q_[0].wake_pending)
            this->wake_request_ = true;
        }
        return true;
      }
    }
    this->q_.push_back(std::move(entry));
    if (this->q_.size() == 1) {
      this->new_current_ = true;
      if (this->q_.front().wake_pending)
        this->wake_request_ = true;
    }
    if (this->q_.size() > MAX_WAITING + 1) {
      this->report_(this->q_[1].m, "dropped");  // the oldest waiting one
      this->q_.erase(this->q_.begin() + 1);
    }
    return true;
  }

  bool active() const { return this->active_entry_() != nullptr; }
  size_t size() const { return this->q_.size() + this->persistent_.size(); }
  size_t timed_size() const { return this->q_.size(); }
  size_t persistent_size() const { return this->persistent_.size(); }
  bool persistent_full() const { return this->persistent_.size() >= MAX_PERSISTENT; }
  size_t persistent_active_count() const {
    size_t n = 0;
    for (const auto &e : this->persistent_)
      if (!e.snoozed) n++;
    return n;
  }
  /// The shown message (only while active()). Timed queue always precedes persistent entries.
  const Message &current() const { return this->active_entry_()->m; }

  /// The display drew the current message: starts its timer (timed) or marks displayed once.
  void shown(uint32_t now) {
    this->last_now_ms_ = now;
    Entry *cur = this->active_entry_();
    if (cur == nullptr)
      return;
    if (cur->m.persistent && !cur->led_started) {
      cur->led_started = true;
      cur->led_until_ms = now + PERSISTENT_LED_PULSE_MS;
    }
    if (cur->started)
      return;
    cur->started = true;
    cur->t0 = now;
    if (cur->m.track_delivery) {
      cur->m.has_expiry = false;
      this->report_(cur->m, "displayed");
    }
  }

  /// True while the currently shown message should drive the notification LED pulse.
  /// Timed notifications pulse for their display duration; persistent notifications pulse for
  /// one bounded 30 s burst on initial arrival and on snooze return.
  bool led_pulse_active(uint32_t now) {
    this->last_now_ms_ = now;
    Entry *cur = this->active_entry_();
    if (cur == nullptr || cur->m.productivity || !cur->m.led)
      return false;
    if (!cur->m.persistent)
      return true;
    if (!cur->led_started) {
      cur->led_started = true;
      cur->led_until_ms = now + PERSISTENT_LED_PULSE_MS;
    }
    return static_cast<int32_t>(cur->led_until_ms - now) > 0;
  }

  /// A gesture while active(): answers / dismisses / snoozes the current message or is swallowed.
  void gesture(const std::string &name, uint32_t now) {
    this->last_now_ms_ = now;
    if (!this->q_.empty()) {
      const Message &m = this->q_.front().m;
      if (!m.question()) {
        this->finish_("dismissed", "");
        return;
      }
      const int g = gesture_index(name);
      if (g >= 0 && !m.labels[g].empty())
        this->finish_(GESTURE_NAMES[g], m.labels[g]);
      return;
    }
    const int idx = this->active_persistent_index_();
    if (idx < 0)
      return;
    auto &entry = this->persistent_[static_cast<size_t>(idx)];
    const int g = gesture_index(name);
    if (g == TAP_LEFT && !entry.m.labels[TAP_LEFT].empty()) {
      this->report_(entry.m, "dismissed");
      this->persistent_.erase(this->persistent_.begin() + idx);
      this->sync_new_active_();
    } else if (g == TAP_RIGHT && !entry.m.labels[TAP_RIGHT].empty()) {
      entry.snoozed = true;
      entry.snooze_until_ms = now + PERSISTENT_SNOOZE_MS;
      this->report_(entry.m, "snoozed");
      this->sync_new_active_();
    }
  }

  void gesture(const std::string &name) { this->gesture(name, this->last_now_ms_); }

  /// Dashboard / remote acknowledgement for persistent notices (or specific timed ID on dismiss).
  /// Empty id targets the current persistent notice (or front snoozed persistent notice on dismiss).
  bool ack_persistent(const std::string &id, bool snooze, uint32_t now) {
    this->last_now_ms_ = now;
    if (id.empty()) {
      int idx = this->active_persistent_index_();
      if (idx < 0 && !snooze && !this->persistent_.empty())
        idx = 0;
      if (idx < 0)
        return false;
      auto &entry = this->persistent_[static_cast<size_t>(idx)];
      if (snooze) {
        entry.snoozed = true;
        entry.snooze_until_ms = now + PERSISTENT_SNOOZE_MS;
        this->report_(entry.m, "snoozed");
      } else {
        this->report_(entry.m, "dismissed");
        this->persistent_.erase(this->persistent_.begin() + idx);
      }
      this->sync_new_active_();
      return true;
    }
    for (size_t i = 0; i < this->persistent_.size(); i++) {
      if (this->persistent_[i].m.id != id)
        continue;
      auto &entry = this->persistent_[i];
      if (snooze) {
        if (entry.snoozed)
          return false;
        entry.snoozed = true;
        entry.snooze_until_ms = now + PERSISTENT_SNOOZE_MS;
        this->report_(entry.m, "snoozed");
      } else {
        this->report_(entry.m, "dismissed");
        this->persistent_.erase(this->persistent_.begin() + static_cast<ptrdiff_t>(i));
      }
      this->sync_new_active_();
      return true;
    }
    if (!snooze) {
      for (size_t i = 0; i < this->q_.size(); i++) {
        if (this->q_[i].m.id != id)
          continue;
        this->report_(this->q_[i].m, "dismissed");
        this->q_.erase(this->q_.begin() + static_cast<ptrdiff_t>(i));
        if (i == 0)
          this->sync_new_active_();
        return true;
      }
    }
    return false;
  }

  /// Advances timed expiries/timeouts and wakes snoozed persistent notices after 5 min.
  void tick(uint32_t now) {
    this->last_now_ms_ = now;
    for (size_t i = this->q_.size(); i-- > 0;) {
      const auto &message = this->q_[i].m;
      if (!message.has_expiry || static_cast<int32_t>(now - message.expires_at_ms) < 0)
        continue;
      this->report_(message, message.track_delivery ? "expired_before_display" : "timeout");
      this->q_.erase(this->q_.begin() + static_cast<ptrdiff_t>(i));
      if (i == 0)
        this->sync_new_active_();
    }
    if (!this->q_.empty() && this->q_.front().started &&
        now - this->q_.front().t0 >= static_cast<uint32_t>(this->q_.front().m.timeout_s) * 1000u) {
      this->finish_(this->q_.front().m.track_delivery ? "completed" : "timeout", "");
    }
    const Entry *before = this->active_entry_();
    for (size_t i = 0; i < this->persistent_.size(); i++) {
      auto &e = this->persistent_[i];
      if (!e.snoozed || static_cast<int32_t>(now - e.snooze_until_ms) < 0)
        continue;
      e.snoozed = false;
      e.wake_pending = e.m.wake;
      e.led_started = false;
    }
    Entry *after = this->active_entry_();
    if (after != nullptr && after != before) {
      this->new_current_ = true;
      if (after->wake_pending)
        this->wake_request_ = true;
    }
  }

  /// Removes the message with this id (shown or waiting), or every message for "".
  void clear(const std::string &id) {
    const Entry *before = this->active_entry_();
    bool active_removed = false;
    for (size_t i = this->q_.size(); i-- > 0;) {
      if (!id.empty() && this->q_[i].m.id != id)
        continue;
      if (&this->q_[i] == before)
        active_removed = true;
      this->report_(this->q_[i].m, "cleared");
      this->q_.erase(this->q_.begin() + static_cast<ptrdiff_t>(i));
    }
    for (size_t i = this->persistent_.size(); i-- > 0;) {
      if (!id.empty() && this->persistent_[i].m.id != id)
        continue;
      if (&this->persistent_[i] == before)
        active_removed = true;
      this->report_(this->persistent_[i].m, "cleared");
      this->persistent_.erase(this->persistent_.begin() + static_cast<ptrdiff_t>(i));
    }
    if (active_removed)
      this->sync_new_active_();
  }

  /// Share of the current message's time left: 1 before it is drawn, down to 0.
  /// Persistent notices have no countdown bar and return 0.
  float remaining(uint32_t now) const {
    if (this->q_.empty())
      return 0.0f;
    if (!this->q_.front().started)
      return 1.0f;
    const float total = this->q_.front().m.timeout_s * 1000.0f, gone = now - this->q_.front().t0;
    return gone >= total ? 0.0f : 1.0f - gone / total;
  }

  /// The outcomes since the last call, oldest first (to publish).
  std::vector<Outcome> take_outcomes() {
    std::vector<Outcome> out;
    out.swap(this->out_);
    return out;
  }

  /// True once each time a message became the shown one (for display redraw).
  bool take_new_current() {
    const bool n = this->new_current_;
    this->new_current_ = false;
    return n && this->active();
  }

  /// True once when the current message should request a temporary OLED wake (initial arrival
  /// or snooze return). Never fires when an already-shown persistent notice returns after a
  /// timed/urgent interruption.
  bool take_wake_request() {
    const bool w = this->wake_request_;
    this->wake_request_ = false;
    Entry *cur = this->active_entry_();
    if (!w || cur == nullptr || !cur->wake_pending)
      return false;
    cur->wake_pending = false;
    return true;
  }

 protected:
  struct Entry {
    Message m;
    uint32_t t0{0};
    bool started{false};
    bool snoozed{false};
    uint32_t snooze_until_ms{0};
    bool wake_pending{false};
    bool led_started{false};
    uint32_t led_until_ms{0};
  };

  int active_persistent_index_() const {
    for (size_t i = 0; i < this->persistent_.size(); i++)
      if (!this->persistent_[i].snoozed)
        return static_cast<int>(i);
    return -1;
  }

  Entry *active_entry_() {
    if (!this->q_.empty())
      return &this->q_.front();
    const int idx = this->active_persistent_index_();
    return idx >= 0 ? &this->persistent_[static_cast<size_t>(idx)] : nullptr;
  }

  const Entry *active_entry_() const {
    if (!this->q_.empty())
      return &this->q_.front();
    const int idx = this->active_persistent_index_();
    return idx >= 0 ? &this->persistent_[static_cast<size_t>(idx)] : nullptr;
  }

  void sync_new_active_() {
    Entry *cur = this->active_entry_();
    if (cur != nullptr) {
      this->new_current_ = true;
      if (cur->wake_pending)
        this->wake_request_ = true;
    } else {
      this->new_current_ = false;
      this->wake_request_ = false;
    }
  }

  void report_(const Message &m, const char *response, const std::string &label = "") {
    if (!m.id.empty())
      this->out_.push_back(Outcome{m.id, response, label});
  }

  void finish_(const char *response, const std::string &label) {
    this->report_(this->q_.front().m, response, label);
    this->q_.pop_front();
    this->sync_new_active_();
  }

  std::deque<Entry> q_;
  std::deque<Entry> persistent_;
  std::vector<Outcome> out_;
  uint32_t last_now_ms_{0};
  bool new_current_{false};
  bool wake_request_{false};
};

using Measure = std::function<int(const std::string &)>;

// Cuts s (dropping whole UTF-8 characters) until s + ".." fits in width, then appends "..".
inline std::string ellipsize(std::string s, int width, const Measure &measure) {
  while (!s.empty() && measure(s + "..") > width)
    utf8_pop(s);
  return s + "..";
}

// The text as at most max_lines lines no wider than width (measure = pixel width of a string).
// Breaks at spaces, '\n' starts a new line, a word wider than a line is split between UTF-8
// characters. Text that needs more lines ends the last one with ".." (and sets *truncated).
inline std::vector<std::string> wrap(std::string text, int width, int max_lines, const Measure &measure,
                                     bool *truncated = nullptr) {
  std::vector<std::string> lines;
  if (truncated != nullptr)
    *truncated = max_lines <= 0;
  if (max_lines <= 0)
    return lines;
  while (!text.empty() && (text.back() == '\n' || text.back() == ' '))
    text.pop_back();  // no blank lines at the end
  bool cut = false;
  auto emit = [&](const std::string &l) {
    if (static_cast<int>(lines.size()) == max_lines) {
      cut = true;
      return false;
    }
    lines.push_back(l);
    return true;
  };
  size_t p = 0;
  while (p <= text.size() && !cut) {
    size_t e = text.find('\n', p);
    if (e == std::string::npos)
      e = text.size();
    const std::string para = text.substr(p, e - p);
    p = e + 1;
    std::string cur;
    size_t w = 0;
    bool full = false;
    while (w < para.size() && !full) {
      if (para[w] == ' ') {
        w++;
        continue;
      }
      size_t we = para.find(' ', w);
      if (we == std::string::npos)
        we = para.size();
      std::string word = para.substr(w, we - w);
      w = we;
      const std::string cand = cur.empty() ? word : cur + " " + word;
      if (measure(cand) <= width) {
        cur = cand;
        continue;
      }
      if (!cur.empty() && !emit(cur)) {
        full = true;
        break;
      }
      cur.clear();
      while (measure(word) > width) {  // a word longer than a line: split it
        size_t n = 0;
        for (size_t k = 1; k <= word.size(); k++) {
          if (k < word.size() && (static_cast<uint8_t>(word[k]) & 0xC0) == 0x80)
            continue;  // inside a character
          if (measure(word.substr(0, k)) > width)
            break;
          n = k;
        }
        if (n == 0) {  // not even one character fits
          n = 1;
          while (n < word.size() && (static_cast<uint8_t>(word[n]) & 0xC0) == 0x80)
            n++;
        }
        if (!emit(word.substr(0, n))) {
          full = true;
          break;
        }
        word.erase(0, n);
      }
      cur = word;
    }
    if (!full)
      emit(cur);
    if (e == text.size())
      break;
  }
  if (cut && !lines.empty())
    lines.back() = ellipsize(lines.back(), width, measure);
  if (truncated != nullptr)
    *truncated = cut;
  return lines;
}

// The hint row of a question: what each part of the slider does. Left = tap_left and/or
// "<< " swipe_left, centre = tap_centre, right = tap_right and/or swipe_right " >>" (a swipe
// toward the left end is swipe_left).
struct Hints {
  std::string left, centre, right;
  bool empty() const { return this->left.empty() && this->centre.empty() && this->right.empty(); }
};

inline Hints hints(const Message &m) {
  Hints h;
  auto join = [](const std::string &a, const std::string &b) { return a.empty() ? b : b.empty() ? a : a + " " + b; };
  const std::string &sl = m.labels[SWIPE_LEFT], &sr = m.labels[SWIPE_RIGHT];
  h.left = join(m.labels[TAP_LEFT], sl.empty() ? "" : "<< " + sl);
  h.centre = m.labels[TAP_CENTRE];
  h.right = join(sr.empty() ? "" : sr + " >>", m.labels[TAP_RIGHT]);
  return h;
}

}  // namespace cgdn1_notify
