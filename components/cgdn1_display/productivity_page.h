#pragma once

#include <cstdio>
#include "productivity.h"
#include "text_layout.h"

namespace esphome::cgdn1_display {

inline void duration_text(char (&out)[12], uint32_t seconds, bool hours) {
  if (hours)
    std::snprintf(out, sizeof(out), "%02u:%02u:%02u", unsigned(seconds / 3600), unsigned(seconds / 60 % 60), unsigned(seconds % 60));
  else
    std::snprintf(out, sizeof(out), "%02u:%02u", unsigned(seconds / 60), unsigned(seconds % 60));
}

template<typename Measure, typename Print, typename Hero, typename Line, typename FormatTime>
void draw_productivity(const cgdn1_productivity::Engine &engine, uint32_t wall, const char *advice,
                       Measure measure, Print print, Hero hero, Line line, FormatTime local_time,
                       bool simplified = false) {
  using namespace cgdn1_productivity;
  const auto value = engine.selected_view();
  const auto centre = [&](int y, const char *text) {
    print(80, y, true, fit_text_width(text, 144, measure).c_str());
  };
  if (value == View::Agenda) {
    centre(8, "AGENDA");
    if (!wall) {
      centre(50, "Waiting for local time");
      return;
    }
    std::array<const Occurrence *, UPCOMING> items{};
    size_t count = 0;
    for (const auto &event : engine.agenda) {
      if (!event.id[0] || event.disposition >= Disposition::Dismissed) continue;
      if (count < items.size()) items[count++] = &event;
    }
    std::sort(items.begin(), items.begin() + count, [](const auto *a, const auto *b) { return a->due < b->due; });
    if (!count) {
      centre(50, "No cached events");
      return;
    }
    for (size_t i = 0; i < std::min(count, size_t{3}); ++i) {
      const auto &event = *items[i];
      char when[12];
      if (event.disposition == Disposition::Active) std::snprintf(when, sizeof(when), "Due");
      else if (event.disposition == Disposition::Snoozed) std::snprintf(when, sizeof(when), "Snoozed");
      else local_time(event.due, when, sizeof(when));
      const int y = 31 + 23 * i;
      print(8, y, false, when);
      const int left = 14 + measure(when);
      print(left, y, false, fit_text_width(event.label.data(), 152 - left, measure).c_str());
    }
    if (items[0]->due > wall) {
      const auto minutes = (items[0]->due - wall + 59) / 60;
      char next[24];
      std::snprintf(next, sizeof(next), "Next in %u min", unsigned(minutes));
      centre(104, next);
    }
    return;
  }

  const uint8_t slot = engine.selected_timer();
  const bool stopwatch = value == View::Stopwatch;
  const bool focus = value == View::Focus;
  const auto &session = focus ? engine.focus : stopwatch ? engine.stopwatch : engine.timers[slot];
  char duration[12];
  const uint32_t seconds = stopwatch ? session.elapsed / 1000 : (session.remaining() + 999) / 1000;
  const bool hours = (stopwatch ? session.elapsed : session.total) >= 3600000;
  duration_text(duration, seconds, hours);

  // Tier 3 (>30 min panel-on dwell): low-density layout strips static chrome, progress bar, and
  // permanent hints to reduce lit-pixel load and allow +-6 px phased shift without clipping.
  if (simplified) {
    hero(80, 40, duration, hours ? "88:88:88" : "88:88");
    const char *tag = session.state == State::Paused ? "Paused"
                    : session.state == State::Waiting ? "Ready"
                    : session.state == State::Complete ? "Complete"
                    : focus ? phase_name(engine.phase)
                    : stopwatch ? "Stopwatch" : "Timer";
    print(80, 86, true, fit_text_width(tag, 136, measure).c_str());
    return;
  }

  char heading[24];
  if (focus) std::snprintf(heading, sizeof(heading), "%s %u/%u", phase_name(engine.phase), unsigned(engine.cycle), unsigned(engine.settings.cycles));
  else if (stopwatch) std::snprintf(heading, sizeof(heading), "Stopwatch");
  else std::snprintf(heading, sizeof(heading), "Timer %u", unsigned(slot + 1));
  centre(8, heading);
  if (stopwatch && engine.lap_count) {
    char lap[24];
    std::snprintf(lap, sizeof(lap), "Lap %u of 4", unsigned(engine.lap_count));
    centre(23, lap);
  } else centre(23, session.label.data());
  hero(80, 36, duration, hours ? "88:88:88" : "88:88");
  if (session.total && session.state != State::Idle) {
    const int length = uint64_t(session.elapsed) * 112 / session.total;
    if (length) line(24, 83, length);
  }
  centre(88, state_name(session.state));
  if (focus && *advice && engine.settings.environment == Environment::Context) centre(105, advice);
  else if (session.state == State::Running) centre(105, "Centre: Pause");
  else if (session.state == State::Paused || session.state == State::Waiting) centre(105, "Centre: Resume");
}

}  // namespace esphome::cgdn1_display
