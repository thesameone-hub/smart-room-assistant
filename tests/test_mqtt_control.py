import shutil

import pytest

from test_v030 import ROOT, compile_cpp


def test_mqtt_control_and_delivery(tmp_path):
    headers = list((ROOT / ".esphome/build").glob("*/managed_components/bblanchon__arduinojson/src"))
    if not headers:
        pytest.skip("pinned ArduinoJson headers unavailable")
    shutil.copytree(ROOT / "components/cgdn1_display", tmp_path / "esphome/components/cgdn1_display")
    compile_cpp(tmp_path, r'''
#include <cassert>
#include "control.h"
#include "notify.h"
using namespace cgdn1_mqtt;
using namespace esphome::cgdn1_display;

int main() {
  JsonDocument doc;
  const uint32_t ts = 1750000000;
  const std::string start = R"({"v":1,"ts":1750000000,"ttl":20,"id":"0123456789abcdef0123456789abcdef",)";
  const auto input = [&](const std::string &body, unsigned now = 1750000000) {
    Control control;
    const auto root = object(start + body + "}", doc);
    return root && parse_control(root, now, control);
  };
  assert(input(R"("op":"brightness","value":6)"));
  assert(!input(R"("op":"brightness","value":7)"));
  assert(!input(R"("op":"brightness","value":true)"));
  assert(!input(R"("op":"display","on":true,"extra":1)"));
  assert(!input(R"("op":"ota")"));
  assert(!input(R"("op":"snooze")", ts + 20));
  assert(!input(R"("op":"snooze")", ts - 1));
  assert(input(R"("op":"rotation","on":true,"seconds":300)"));
  assert(input(R"("op":"rotation","on":true,"seconds":60,"smart":true)"));
  assert(input(R"("op":"read_lighting")"));
  assert(input(R"("op":"lighting","mode":1,"scale":3,"brightness":85,"manual_brightness":55,"color":"205080")"));
  assert(!input(R"("op":"lighting","mode":1,"scale":4,"brightness":85,"manual_brightness":55,"color":"205080")"));
  assert(!input(R"("op":"lighting","mode":1,"scale":3,"brightness":86,"manual_brightness":55,"color":"205080")"));
  assert(!input(R"("op":"lighting","mode":1,"scale":3,"brightness":85,"manual_brightness":55,"color":"#205080")"));
  assert(!input(R"("op":"protection","shift":9,"dim":60)"));
  assert(input(R"("op":"pages","order":"9012345678","visible":769,"rotate":1,"home":9,"return_minutes":2)"));
  assert(input(R"("op":"read_pages")"));
  assert(!input(R"("op":"read_pages","visible":1023)"));
  const std::string smart = R"("op":"smart_pages","order":"9012345678","visible":769,"rotate":1,"home":9,"return_minutes":2,"sensors":")";
  assert(input(smart + std::string(80, '0') + '"'));
  assert(!input(smart + std::string(79, '0') + '"'));
  assert(!input(smart + "01" + std::string(78, '0') + '"'));  // Conditional without a target.
  assert(!input(R"("op":"pages","order":"9012345678","visible":513,"rotate":1,"home":9,"return_minutes":2)"));
  assert(!input(R"("op":"pages","order":"9876543210","visible":769,"rotate":1,"home":9,"return_minutes":2)"));
  assert(!input(R"("op":"pages","order":"9876543210","visible":513,"rotate":1,"home":2,"return_minutes":2)"));
  assert(!input(R"("op":"pages","order":"9876543211","visible":513,"rotate":1,"home":9,"return_minutes":2)"));
  assert(!input(R"("op":"pages","order":"9876543210","visible":0,"rotate":0,"home":0,"return_minutes":2)"));
  assert(!input(R"("op":"notify","title":"","body":" ","duration":5,"wake":false,"urgent":false)"));
  assert(input(R"("op":"notify","title":"","body":"Air","duration":120,"wake":true,"urgent":false)"));
  Control c;
  const auto clock = object(start + R"("op":"clock","style":3,"fields":30,"row":2,"battery":1,"format24":true})", doc);
  assert(parse_control(clock, ts, c));
  PageSettings p;
  apply_preferences(c, p);
  assert(p.clock_24h && p.style == AIR_CLOCK && p.clock_fields == 30 && p.bottom_row == AQI_ROW && p.battery_icon == BATTERY_ALWAYS);
  c.op = Operation::RESET_PAGES;
  p.page_mask = 1;
  apply_preferences(c, p);
  assert(p.page_mask == ALL_PAGES_V4 && !(p.rotation_mask & INFO_MASK));
  assert(p.order == DEFAULT_ORDER && p.style == AIR_CLOCK);
  RecentIds ids;
  assert(ids.admit(c.id, c.expires, ts));
  assert(!ids.admit(c.id, c.expires, ts + 1));
  assert(ids.admit(c.id, c.expires + 25, ts + 20));

  cgdn1_notify::Queue queue;
  cgdn1_notify::Message m;
  m.id = "ctl:fixture";
  m.text = "Displayed";
  m.has_expiry = m.track_delivery = true;
  m.expires_at_ms = 30000;
  m.timeout_s = 5;
  assert(queue.push(m));
  queue.shown(29000);
  queue.shown(29001);
  auto events = queue.take_outcomes();
  assert(events.size() == 1 && events[0].response == "displayed");
  queue.tick(30000);
  assert(queue.active());
  queue.tick(34000);
  events = queue.take_outcomes();
  assert(events.size() == 1 && events[0].response == "completed");
  assert(queue.push(m));
  queue.tick(30000);
  events = queue.take_outcomes();
  assert(events.size() == 1 && events[0].response == "expired_before_display");
}
''', tmp_path, headers[0], ROOT / "components/cgdn1_mqtt", ROOT / "components/cgdn1_notify")
