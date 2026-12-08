"""Host C++ tests for V0.5 MQTT contracts, KI-16C/D control parsing, and <= 512 B payload bounds."""
from __future__ import annotations

import json
import shutil
import pytest

from test_v030 import ROOT, compile_cpp


def test_mqtt_v05_contracts_and_payload_bounds(tmp_path):
    headers = list((ROOT / ".esphome/build").glob("*/managed_components/bblanchon__arduinojson/src"))
    if not headers:
        pytest.skip("pinned ArduinoJson headers unavailable")
    shutil.copytree(ROOT / "components/cgdn1_display", tmp_path / "esphome/components/cgdn1_display")
    hourly = "".join(f"{15 + i % 10:03d}{25 + i % 10:03d}{55 + i % 20:03d}" for i in range(24))
    aqi_fc = json.dumps({"v": 1, "ts": 1796016600, "src": "open-meteo", "base": 1796020200, "hourly": hourly}, separators=(",", ":"))
    assert len(aqi_fc) <= 512
    act_msg = json.dumps({
        "v": 1, "ts": 1796016600, "id": "a" * 32, "cmd": "start", "type": "vent_start",
        "origin": "manual", "start_ts": 1796016600, "base_co2": 1380, "base_pm25": 24,
        "base_pm10": 32, "base_temp": 24.5, "base_rh": 51.0,
    }, separators=(",", ":"))
    assert len(act_msg) <= 512

    compile_cpp(tmp_path, r'''
#include <cassert>
#include <string>
#include "contracts.h"
#include "control.h"
using namespace cgdn1_mqtt;
using namespace esphome::cgdn1_display;

int main() {
  const uint32_t ts = 1796016600u;
  Context ctx;
  JsonDocument doc;

  // 1. home/outdoor/aqi_forecast contract
  const std::string fc = R"(''' + aqi_fc + r''')";
  assert(fc.size() <= 512);
  auto root = object(fc, doc);
  assert(root && ctx.accept_aqi_forecast(root, ts + 10));
  assert(ctx.aqi_forecast(ts + 10) != nullptr);
  assert(ctx.aqi_forecast(ts + 10)->pm25[0] == 15 && ctx.aqi_forecast(ts + 10)->aqi[0] == 55);

  // 2. home/intel/action contract
  doc.clear();
  const std::string am = R"(''' + act_msg + r''')";
  assert(am.size() <= 512);
  root = object(am, doc);
  assert(root && ctx.accept_intel_action(root, ts + 10));
  assert(ctx.intel_action(ts + 10)->cmd == "start" && ctx.intel_action(ts + 10)->base_co2 == 1380.0f);

  // 3. Control parsing: 17-page order, KI-16C notify_ttl up to 120, KI-16D minute night schedule, V0.5 settings
  auto parse = [&](const std::string &fields) {
    doc.clear();
    const std::string raw = R"({"v":1,"ts":1796016600,"ttl":15,"id":"0123456789abcdef0123456789abcdef",)" + fields + "}";
    assert(raw.size() <= 512);
    auto r = object(raw, doc);
    Control c;
    return r && parse_control(r, ts, c);
  };
  assert(parse(R"("op":"show_page","value":17)"));
  assert(!parse(R"("op":"show_page","value":18)"));
  assert(parse(std::string(R"("op":"smart_pages","order":"019234567abcdefg8","visible":131071,"rotate":130815,"home":14,"return_minutes":15,"sensors":")") + std::string(84, '0') + '"'));
  // Backward-compatible 14-char order + 80-hex sensors still accepted
  assert(parse(std::string(R"("op":"smart_pages","order":"019234567abcd8","visible":16383,"rotate":16127,"home":13,"return_minutes":15,"sensors":")") + std::string(80, '0') + '"'));

  // KI-16C + KI-16D + V0.5 extended settings
  assert(parse(R"("op":"settings","protect_mode":2,"dim_after":30,"sleep_after":60,"touch_wake":true,"night_start":22,"night_start_m":35,"night_end":7,"night_end_m":15,"pm25_thresh":25,"co2_thresh":1000,"notify_on":true,"notify_adv":true,"notify_wake":true,"notify_quiet":true,"notify_led":true,"notify_ttl":120,"pred_on":true,"pred_h":15,"n_pred":true,"n_vent":false,"n_act":true,"vent_on":true)"));
  // Reject out-of-range notify_ttl > 120 or invalid night minute > 59 or invalid pred_h
  assert(!parse(R"("op":"settings","protect_mode":2,"dim_after":30,"sleep_after":60,"touch_wake":true,"night_start":22,"night_start_m":35,"night_end":7,"night_end_m":15,"pm25_thresh":25,"co2_thresh":1000,"notify_on":true,"notify_adv":true,"notify_wake":true,"notify_quiet":true,"notify_led":true,"notify_ttl":121)"));
  assert(!parse(R"("op":"settings","protect_mode":2,"dim_after":30,"sleep_after":60,"touch_wake":true,"night_start":22,"night_start_m":60,"night_end":7,"night_end_m":15,"pm25_thresh":25,"co2_thresh":1000,"notify_on":true,"notify_adv":true,"notify_wake":true,"notify_quiet":true,"notify_led":true,"notify_ttl":60)"));

  // Worst-case read_pages, smart_pages, read_settings, settings, display, brightness & intel payloads <= 512 B (all-false booleans)
  auto assert_max_receipt = [&](const char *op, bool status_blocked, bool smart_op) {
    JsonDocument doc;
    doc["v"] = 1; doc["ts"] = ts; doc["id"] = "0123456789abcdef0123456789abcdef";
    doc["op"] = op; doc["status"] = status_blocked ? "blocked" : "applied";
    doc["page"] = 16; doc["home"] = 16; doc["visible"] = 131071; doc["rotate"] = 131071;
    doc["return_minutes"] = 15; doc["order"] = "0123456789abcdefg";
    doc["style"] = 3; doc["fields"] = 31; doc["row"] = 3; doc["battery"] = 2;
    doc["format24"] = false; doc["rotation_on"] = false; doc["seconds"] = 300;
    doc["shift"] = 60; doc["dim"] = 60;
    if (smart_op) doc["sensors"] = std::string(84, 'f');
    doc["effective"] = 131071; doc["storage"] = "defaults"; doc["night"] = false;
    doc["reason"] = "ddddddddddddd";
    std::string out;
    serializeJson(doc, out);
    assert(out.size() <= MAX_PAYLOAD);
  };
  assert_max_receipt("read_pages", false, true);
  assert_max_receipt("smart_pages", false, true);
  assert_max_receipt("smart_pages", true, true);

  for (const char *sop : {"read_settings", "settings"}) {
    JsonDocument rs;
    rs["v"] = 1; rs["ts"] = ts; rs["id"] = "0123456789abcdef0123456789abcdef";
    rs["op"] = sop; rs["status"] = "replayed_or_busy";
    rs["protect_mode"] = 2; rs["dim_after"] = 30; rs["sleep_after"] = 60; rs["touch_wake"] = false;
    rs["night_start"] = 23; rs["night_start_m"] = 59; rs["night_end"] = 23; rs["night_end_m"] = 59;
    rs["pm25_thresh"] = 50; rs["co2_thresh"] = 1400; rs["notify_on"] = false; rs["notify_adv"] = false;
    rs["notify_wake"] = false; rs["notify_quiet"] = false; rs["notify_led"] = false; rs["notify_ttl"] = 120;
    rs["pred_on"] = false; rs["pred_h"] = 30; rs["n_pred"] = false; rs["n_vent"] = false;
    rs["n_act"] = false; rs["vent_on"] = false;
    std::string out2;
    serializeJson(rs, out2);
    assert(out2.size() <= MAX_PAYLOAD);
  }

  // Dedicated display & brightness receipts carry authoritative oled_state & display_level <= 512 B
  JsonDocument dr;
  dr["v"] = 1; dr["ts"] = ts; dr["id"] = "0123456789abcdef0123456789abcdef";
  dr["op"] = "brightness"; dr["status"] = "applied"; dr["value"] = 6;
  dr["oled_state"] = "notify_wake"; dr["display_level"] = 6;
  std::string out3;
  serializeJson(dr, out3);
  assert(out3.size() <= MAX_PAYLOAD);

  // cgdn1/telemetry/intel worst-case UTF-8 byte length <= 512 B
  JsonDocument idoc;
  idoc["v"] = 1; idoc["ts"] = ts; idoc["tier"] = 6; idoc["sev"] = "ALERT";
  idoc["conf"] = "medium"; idoc["pred"] = "insufficient"; idoc["pm"] = 5;
  idoc["pr"] = -123.4; idoc["pmin"] = 30; idoc["pmax"] = 45; idoc["pt"] = 1400;
  idoc["vent"] = "both_pm"; idoc["vopp"] = 12; idoc["ot"] = 2; idoc["act"] = "worsen";
  idoc["apct"] = -99.9; idoc["af"] = true;
  std::string out4;
  serializeJson(idoc, out4);
  assert(out4.size() <= MAX_PAYLOAD);
  return 0;
}
''', tmp_path, headers[0], ROOT / "components/cgdn1_mqtt", ROOT / "components")
