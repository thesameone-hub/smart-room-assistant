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
  const auto profile = R"("op":"custom_set","schema":1,"kind":"profile","key":1,"revision":0,"boot":7,)";
  const std::string prefix(profile);
  assert(input(prefix + R"("name":"Work","values":"-,-,4,-,1,-,-,-,-,-,-,-,-,-")"));
  assert(!input(prefix + R"("name":"","values":"-,-,4,-,1,-,-,-,-,-,-,-,-,-")"));
  assert(!input(prefix + R"("name":"Work","values":"825,-,4,-,1,-,-,-,-,-,-,-,-,-")"));
  assert(input(R"("op":"profile_apply","key":1,"revision":1,"boot":7,"expected":"-,-,4,-,1,-,-,-,-,-,-,-,-,-")"));
  assert(input(R"("op":"custom_set","schema":1,"kind":"touch","key":0,"revision":1,"boot":7,"left":0,"centre":1,"right":2)"));
  assert(!input(R"("op":"custom_set","schema":1,"kind":"touch","key":0,"revision":1,"boot":7,"left":5,"centre":1,"right":2)"));
  room_profiles::Values desired, live;
  assert(desired.decode("-,-,4,-,1,-,-,-,-,-,-,-,-,-"));
  live[room_profiles::CO2] = 1200;
  assert(desired.mismatch(live) == ((1u << room_profiles::BRIGHTNESS) | (1u << room_profiles::ROTATE)));
  live[room_profiles::BRIGHTNESS] = 4;
  assert(desired.mismatch(live) == 1u << room_profiles::ROTATE);
  SmartNavigation nav;
  assert(nav.tap(0) == SmartNavigation::Tap::Dismiss && nav.tap(2) == SmartNavigation::Tap::Snooze);
  assert(!nav.configure_taps(3,1,5) && nav.tap(0) == SmartNavigation::Tap::Dismiss);
  assert(nav.configure_taps(3,1,4) && nav.tap(2) == SmartNavigation::Tap::Previous);
  assert(nav.hold_page(17,17) && !nav.hold_page(0,17));
  assert(input(R"("op":"brightness","value":6)"));
  assert(!input(R"("op":"brightness","value":7)"));
  assert(!input(R"("op":"brightness","value":true)"));
  assert(!input(R"("op":"display","on":true,"extra":1)"));
  assert(!input(R"("op":"ota")"));
  assert(!input(R"("op":"snooze")", ts + 20));
  assert(!input(R"("op":"snooze")", ts - 1));
  assert(input(R"("op":"restore_dismissed")"));
  assert(!input(R"("op":"restore_dismissed","extra":1)"));
  assert(input(R"("op":"rotation","on":true,"seconds":300)"));
  assert(input(R"("op":"rotation","on":true,"seconds":60,"smart":true)"));
  assert(input(R"("op":"custom_read","schema":1,"kind":"dwell","key":17)"));
  assert(input(R"("op":"custom_set","schema":1,"kind":"led_effect","key":0,"boot":1,"revision":0,"source":1,"effect":2,"period":3,"quiet_pct":25)"));
  assert(!input(R"("op":"custom_set","schema":1,"kind":"led_effect","key":0,"boot":1,"revision":0,"source":1,"effect":2,"period":1,"quiet_pct":25)"));
  assert(input(R"("op":"custom_set","schema":1,"kind":"rule","key":1,"boot":1,"revision":0,"enabled":true,"metric":0,"compare":0,"threshold":1200,"hysteresis":100,"duration":300,"wstart":0,"wend":0,"cooldown":1800,"action":0,"param":1)"));
  assert(!input(R"("op":"custom_set","schema":1,"kind":"rule","key":0,"boot":1,"revision":0,"enabled":true,"metric":0,"compare":0,"threshold":1200,"hysteresis":100,"duration":300,"wstart":0,"wend":0,"cooldown":1800,"action":0,"param":1)"));
  assert(!input(R"("op":"custom_set","schema":1,"kind":"rule","key":1,"boot":1,"revision":0,"enabled":true,"metric":0,"compare":0,"threshold":1200,"hysteresis":100,"duration":300,"wstart":0,"wend":0,"cooldown":10,"action":0,"param":1)"));
  assert(input(R"("op":"custom_set","schema":1,"kind":"palette","key":9,"boot":1,"revision":0,"rgb":16777215,"enabled":true)"));
  assert(!input(R"("op":"custom_set","schema":1,"kind":"palette","key":0,"boot":1,"revision":0,"rgb":16777216,"enabled":true)"));
  assert(input(R"("op":"custom_set","schema":1,"kind":"layout","key":18,"revision":0,"boot":1,"name":"Desk","layout":4,"widgets":"acdf","before":0,"visible":true,"rotate":true,"home":true)"));
  assert(!input(R"("op":"custom_set","schema":1,"kind":"layout","key":18,"revision":0,"boot":1,"name":"Desk","layout":0,"widgets":"acdf","before":0,"visible":true,"rotate":true,"home":true)"));
  assert(input(R"("op":"custom_set","schema":1,"kind":"clock","key":0,"boot":1,"revision":0,"show_time":false,"footer":8)"));
  assert(!input(R"("op":"custom_set","schema":1,"kind":"clock","key":0,"boot":1,"revision":0,"show_time":false,"footer":9)"));
  assert(!input(R"("op":"custom_read","schema":1,"kind":"clock","key":1)"));
  assert(input(R"("op":"custom_set","schema":1,"kind":"dwell","key":0,"boot":4294967295,"revision":0,"seconds":300,"pinned":true)"));
  assert(!input(R"("op":"custom_set","schema":1,"kind":"dwell","key":0,"boot":0,"revision":0,"seconds":1,"pinned":true)"));
  assert(!input(R"("op":"custom_read","schema":2,"kind":"dwell","key":0)"));
  assert(input(R"("op":"read_lighting")"));
  assert(input(R"("op":"lighting","mode":1,"scale":3,"brightness":85,"manual_brightness":55,"color":"205080")"));
  assert(input(R"("op":"lighting","mode":0,"scale":2,"brightness":100,"manual_brightness":100,"color":"ffffff","regional":7)"));
  assert(!input(R"("op":"lighting","mode":0,"scale":2,"brightness":100,"manual_brightness":100,"color":"ffffff","regional":8)"));
  assert(input(R"("op":"oled_timers","protect_mode":2,"dim_after":5,"sleep_after":0,"touch_wake":false)"));
  assert(!input(R"("op":"oled_timers","protect_mode":2,"dim_after":5,"sleep_after":0,"touch_wake":false,"notify_wake":true)"));
  const std::string utf8 = u8"µg/m³";
  JsonDocument receipt;
  receipt["op"] = "read_lighting";
  receipt["id"] = std::string(32, 'f');
  receipt["ts"] = UINT32_MAX;
  receipt["status"] = "applied";
  receipt["storage"] = "pending";
  receipt["regional"] = 7;
  receipt["mode"] = 2;
  receipt["scale"] = 3;
  receipt["brightness"] = 100;
  receipt["manual_brightness"] = 100;
  receipt["color"] = "ffffff";
  receipt["pm25_buffer"] = 5;
  receipt["pm10_buffer"] = 10;
  auto targets = receipt["pm_targets"].to<JsonArray>();
  for (int value : {35, 50, 15, 54, 15, 45, 30, 50}) targets.add(value);
  std::string bytes;
  serializeJson(receipt, bytes);
  assert(bytes.size() == measureJson(receipt) && bytes.size() <= 512);
  receipt.clear();
  receipt["v"] = 1;
  receipt["id"] = std::string(32, 'f');
  receipt["op"] = "notify";
  receipt["ts"] = UINT32_MAX;
  receipt["ttl"] = 20;
  receipt["wake"] = false;
  receipt["urgent"] = false;
  receipt["duration"] = 120;
  std::string title, body;
  while (title.size() + utf8.size() <= 48) title += utf8;
  while (body.size() + utf8.size() <= 180) body += utf8;
  receipt["title"] = title + std::string(48 - title.size(), 'x');
  receipt["body"] = body + std::string(180 - body.size(), 'x');
  bytes.clear();
  serializeJson(receipt, bytes);
  assert(bytes.size() == measureJson(receipt) && bytes.size() <= 512);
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
  assert(input(R"("op":"notify","title":"Hold","body":"Until ack","duration":0,"wake":true,"urgent":false,"persistent":true)"));
  assert(input(R"("op":"notify","title":"Quiet","body":"No LED","duration":20,"wake":true,"urgent":false,"led":false)"));
  assert(input(R"("op":"notify","title":"Both","body":"Quiet hold","duration":0,"wake":false,"urgent":true,"persistent":true,"led":false)"));
  assert(!input(R"("op":"notify","title":"Bad","body":"Persistent dur","duration":10,"wake":true,"urgent":false,"persistent":true)"));
  assert(!input(R"("op":"notify","title":"Bad","body":"Timed zero","duration":0,"wake":true,"urgent":false)"));
  assert(!input(R"("op":"notify","title":"Bad","body":"Timed zero false","duration":0,"wake":true,"urgent":false,"persistent":false)"));
  assert(input(R"("op":"notify_ack","target":"","action":"dismiss")"));
  assert(input(R"("op":"notify_ack","target":"0123456789abcdef0123456789abcdef","action":"snooze")"));
  assert(!input(R"("op":"notify_ack","target":"short","action":"dismiss")"));
  assert(!input(R"("op":"notify_ack","target":"","action":"clear")"));
  // Serialized UTF-8 512 B validation (606 B dashboard notify & 565 B notify/push rejected directly).
  {
    JsonDocument big;
    big["v"] = 1; big["ts"] = ts; big["ttl"] = 15; big["id"] = "0123456789abcdef0123456789abcdef";
    big["op"] = "notify"; big["title"] = std::string(48, '"'); big["body"] = std::string(180, '"');
    big["duration"] = 120; big["wake"] = false; big["urgent"] = false;
    Control rejected;
    assert(measureJson(big) == 606);
    assert(notify_control_wire_bytes("0123456789abcdef0123456789abcdef", std::string(48, '"'), std::string(180, '"'), ts, 15, 120, false, false) == 606);
    assert(!parse_control(big.as<JsonObjectConst>(), ts, rejected));
  }
  {
    JsonDocument push;
    push["v"] = 1; push["ts"] = ts; push["id"] = "0123456789abcdef0123456789abcdef";
    push["title"] = std::string(48, '"'); push["text"] = std::string(180, '"');
    push["ttl"] = 120; push["urgent"] = false;
    Notification rejected;
    assert(measureJson(push) == 565);
    assert(notify_push_wire_bytes("0123456789abcdef0123456789abcdef", std::string(48, '"'), std::string(180, '"'), ts, 120, false) == 565);
    assert(!notification(push.as<JsonObjectConst>(), ts, rejected));
  }
  Control c;
  const auto clock = object(start + R"("op":"clock","style":3,"fields":30,"row":2,"battery":1,"format24":true})", doc);
  assert(parse_control(clock, ts, c));
  PageSettings p;
  apply_preferences(c, p);
  assert(p.clock_24h && p.style == AIR_CLOCK && p.clock_fields == 30 && p.bottom_row == AQI_ROW && p.battery_icon == BATTERY_ALWAYS);
  c.op = Operation::RESET_PAGES;
  p.page_mask = 1;
  apply_preferences(c, p);
  assert(p.page_mask == ALL_PAGES_V5 && !(p.rotation_mask & INFO_MASK));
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
