"""Host tests for pure daily morning and overnight briefings."""
import os

from test_v030 import ROOT, compile_cpp


def test_briefings_bounds_determinism_and_queue(tmp_path):
    compile_cpp(tmp_path, r'''
#include <cassert>
#include <cstring>
#include "briefing.h"
#include "notify.h"

using namespace cgdn1_briefing;

static void check_bounds(const Briefing &b) {
  assert(b.line_count >= 1 && b.line_count <= MAX_LINES);
  for (uint8_t i = 0; i < b.line_count; ++i) {
    const size_t len = std::strlen(b.lines[i].data());
    assert(len > 0 && len <= MAX_LINE_LEN);
    for (size_t j = 0; j < len; ++j) {
      const unsigned char c = static_cast<unsigned char>(b.lines[i][j]);
      assert(c >= 0x20 && c <= 0x7e);
    }
  }
}

int main() {
  // 1. All stale inputs -> explicit "unknown"
  BriefingInput stale;
  const auto m_stale = morning_briefing(stale);
  const auto n_stale = overnight_briefing(stale);
  check_bounds(m_stale);
  check_bounds(n_stale);
  assert(std::string(m_stale.lines[0].data()).find("unknown") != std::string::npos);
  assert(std::string(m_stale.lines[1].data()).find("unknown") != std::string::npos);
  assert(std::string(m_stale.lines[2].data()).find("unknown") != std::string::npos);
  assert(std::string(n_stale.lines[0].data()).find("unknown") != std::string::npos);
  assert(std::string(n_stale.lines[1].data()).find("unknown") != std::string::npos);
  assert(std::string(n_stale.lines[2].data()).find("unknown") != std::string::npos);

  // 2. Fresh full inputs + determinism
  BriefingInput full;
  full.air = {true, 450, 920, 14.2f, 23.4f, 0};
  full.forecast = {true, 18, 28, 35};
  full.calendar_fresh = true;
  full.next_event.present = true;
  full.next_event.hour = 9;
  full.next_event.minute = 30;
  std::snprintf(full.next_event.title.data(), full.next_event.title.size(), "Design Review Meeting");
  full.pending_reminders = 2;

  const auto m1 = morning_briefing(full);
  const auto m2 = morning_briefing(full);
  assert(m1.body() == m2.body());
  check_bounds(m1);
  assert(std::string(m1.lines[2].data()).find("09:30") == 0);
  assert(std::string(m1.lines[2].data()).find("+2") != std::string::npos);

  const auto n1 = overnight_briefing(full);
  check_bounds(n1);
  assert(std::string(n1.lines[1].data()).find("Tmrw") == 0);

  // 3. Worst-case widths (alerts, negative temps, 100% rain, 99 reminders, all-day long title)
  BriefingInput worst = full;
  worst.air = {true, 1200, 2450, 185.0f, -12.0f, 12};
  worst.forecast = {true, -15, 42, 100};
  worst.next_event.all_day = true;
  worst.pending_reminders = 99;
  check_bounds(morning_briefing(worst));
  check_bounds(overnight_briefing(worst));

  // 4. Once-per-day gate + existing cgdn1_notify::Queue (no new engine, no NVS)
  DailyBriefingGate gate;
  cgdn1_notify::Queue queue;
  assert(gate.allow_morning(20605));
  assert(!gate.allow_morning(20605));
  assert(gate.allow_morning(20606));
  assert(gate.allow_overnight(20605));
  assert(!gate.allow_overnight(20605));

  cgdn1_notify::Message msg;
  msg.id = "brief-m-20605";
  msg.title = "Morning";
  msg.text = m1.body();
  msg.wake = false;
  msg.timeout_s = 15;
  assert(queue.push(msg));
  assert(queue.active() && queue.current().text == m1.body());
}
''', ROOT / "components/cgdn1_display", ROOT / "components/cgdn1_notify")


def test_two_copies_of_the_header_compile_together(tmp_path):
    """The MQTT firmware build includes briefing.h from two different directories."""
    source = (ROOT / "components/cgdn1_display/briefing.h").read_text(encoding="utf-8")
    for name, stamp in (("first", 1_000_000_000), ("second", 1_100_000_000)):
        copy = tmp_path / name / "briefing.h"
        copy.parent.mkdir()
        copy.write_text(source, encoding="utf-8")
        os.utime(copy, (stamp, stamp))
    compile_cpp(tmp_path, r'''
#include "first/briefing.h"
#include "second/briefing.h"
int main() { return cgdn1_briefing::MAX_LINES == 3 ? 0 : 1; }
''', tmp_path)
