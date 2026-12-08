"""Host wiring checks for MQTT calendar subscription, daily briefing entity, and pure C++ helpers."""
import yaml

from test_prod_v01 import _Loader
from test_v030 import ROOT, compile_cpp


def test_standalone_unchanged_and_mqtt_calendar_briefing_wired():
    prod_text = (ROOT / "cgdn1_prod.yaml").read_text(encoding="utf-8")
    mqtt_text = (ROOT / "packages/prod_mqtt.yaml").read_text(encoding="utf-8")

    # Standalone profile must not gain MQTT calendar or briefing code
    for token in ("home/calendar/events", "accept_calendar", "sync_calendar_reminders",
                  "daily_briefing_hour", "briefing.h", "cgdn1_briefing"):
        assert token not in prod_text, f"standalone profile unexpectedly contains {token!r}"

    profile = yaml.load(mqtt_text, Loader=_Loader)
    assert "globals" not in profile
    assert "components/cgdn1_display/briefing.h" in profile["esphome"]["includes"]

    # Calendar topic subscription and validation
    on_msg = {entry["topic"]: entry for entry in profile["mqtt"]["on_message"]}
    assert "home/calendar/events" in on_msg
    cal_lambda = on_msg["home/calendar/events"]["then"][0]["lambda"]
    assert "cgdn1_mqtt::object(x, doc)" in cal_lambda
    assert "accept_calendar(root, wall)" in cal_lambda
    assert "sync_calendar_reminders(*cal, id(productivity), wall)" in cal_lambda

    # Daily briefing select entity: RAM-only (no NVS), default Off
    selects = {item["id"]: item for item in profile.get("select", [])}
    assert "daily_briefing_hour" in selects
    ent = selects["daily_briefing_hour"]
    assert ent["restore_value"] is False
    assert ent["initial_option"] == "Off"
    assert ent["options"][0] == "Off"
    assert len(ent["options"]) == 25  # Off + 00:00..23:00

    # Briefing interval respects quiet hours, uses notify_q + notify_sync, no blocking calls
    briefing_lambdas = [
        step["lambda"]
        for iv in profile["interval"]
        for step in iv["then"]
        if "briefing_gate" in step.get("lambda", "")
    ]
    assert len(briefing_lambdas) == 1
    bl = briefing_lambdas[0]
    assert "briefing_gate.allow_daily(local_day)" in bl
    assert "notify_quiet_night" in bl and "night_engine" in bl
    assert "notify_q" in bl and "notify_sync" in bl
    assert "message.urgent = false;" in bl
    assert "message.wake = id(notify_wake).state && !quiet;" in bl
    assert "oled_protect.record_activity" not in bl
    assert "delay(" not in bl and "vTaskDelay" not in bl
    for forbidden in ("http://", "https://", "oauth", "/mnt/media"):
        assert forbidden not in mqtt_text.lower()


def test_briefing_tracker_and_daily_gate_cpp(tmp_path):
    compile_cpp(tmp_path, r'''
#include <cassert>
#include <cmath>
#include "briefing.h"

using namespace cgdn1_briefing;

int main() {
  // Select index mapping: 0=Off, 1..24=0..23, >24=invalid
  assert(briefing_target_hour(0) == -1);
  assert(briefing_target_hour(1) == 0);
  assert(briefing_target_hour(8) == 7);
  assert(briefing_target_hour(24) == 23);
  assert(briefing_target_hour(25) == -1);
  assert(!is_overnight_hour(7) && !is_overnight_hour(17));
  assert(is_overnight_hour(18) && is_overnight_hour(22));

  // Strict once-per-day gate
  DailyBriefingGate gate;
  assert(!gate.allow_daily(0));
  assert(gate.allow_daily(2026152));
  assert(!gate.allow_daily(2026152));
  assert(gate.allow_daily(2026153));

  // NightAirTracker min/max, alert edge counting, staleness, and daily reset
  NightAirTracker tr;
  assert(!tr.summary(1000).fresh);
  tr.reset_if_new_day(2026152);
  tr.record(1000, 480.0f, 9.5f, 22.1f, false);
  tr.record(61000, 1120.0f, 28.4f, 23.0f, true);
  tr.record(121000, 1050.0f, 15.0f, 22.8f, true);   // Same alert episode -> not double-counted
  tr.record(181000, 700.0f, 10.0f, 22.5f, false);
  tr.record(241000, 1300.0f, 32.0f, 22.4f, true);   // New alert episode -> count 2

  const auto s = tr.summary(300000);
  assert(s.fresh);
  assert(s.co2_min == 480 && s.co2_max == 1300);
  assert(std::fabs(s.pm25_max - 32.0f) < 0.01f);
  assert(std::fabs(s.temp_c - 22.4f) < 0.01f);
  assert(s.alerts == 2);

  // Stale after 30 min (1800000 ms)
  assert(!tr.summary(241000 + 1800000u).fresh);

  // Daily reset clears accumulators
  tr.reset_if_new_day(2026153);
  assert(!tr.summary(300000).fresh);
  assert(tr.alerts == 0);
}
''', ROOT / "components/cgdn1_display")
