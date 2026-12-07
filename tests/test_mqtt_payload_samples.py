"""Regenerates tests/fixtures/mqtt-worst-case-payloads.txt from the real builders
and asserts the committed fixture file matches byte-for-byte."""
import json
import shutil
import subprocess

import pytest

from test_v030 import ROOT, compile_cpp

FIXTURES = ROOT / "tests" / "fixtures"
SAMPLE_FILE = FIXTURES / "mqtt-worst-case-payloads.txt"
BROKER_SCRIPT = FIXTURES / "v100-broker-limit-router.sh"

TS = 1796572862
TS_MAX = 4294967295
CID = "0123456789abcdef0123456789abcdef"


def _build_cpp_samples(tmp_path):
    cpp = r'''
#include <iostream>
#include "pages_result.h"
#include "history_log.h"

using namespace cgdn1_mqtt;

int main() {
  PagesResultFields smart;
  smart.ts = 4294967295u;
  smart.id = "0123456789abcdef0123456789abcdef";
  smart.op = "smart_pages"; smart.status = "blocked";
  smart.page = 19; smart.home = 17; smart.visible = 262143u; smart.rotate = 262143u;
  smart.return_minutes = 15; smart.order = "019234567abcdefgh8";
  smart.style = 3; smart.fields = 31; smart.row = 3; smart.battery = 2;
  smart.format24 = false; smart.rotation_on = false;
  smart.seconds = 300; smart.shift = 120; smart.dim = 60;
  smart.sensors = "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff";
  smart.effective = 262143u; smart.p_mode = 4; smart.storage = "defaults";
  smart.night = false; smart.reason = "ddddddddddddd";
  smart.dismissed = 1048575u; smart.snoozed_pages = 1048575u;
  std::cout << "cgdn1/control/result\t" << format_pages_result(smart) << '\n';

  PagesResultFields read_max = smart;
  read_max.ts = 1796572862u;
  read_max.op = "read_pages"; read_max.status = "applied";
  read_max.storage = "stored";
  std::cout << "cgdn1/control/result\t" << format_pages_result(read_max) << '\n';

  PagesResultFields typ = read_max;
  typ.page = 7; typ.home = 0; typ.visible = 131067u; typ.rotate = 130811u;
  typ.return_minutes = 2; typ.style = 0; typ.row = 0; typ.battery = 0;
  typ.rotation_on = true; typ.seconds = 60; typ.shift = 20; typ.dim = 35;
  typ.effective = 34715u; typ.p_mode = 1; typ.dismissed = 0; typ.snoozed_pages = 0;
  std::cout << "cgdn1/control/result\t" << format_pages_result(typ) << '\n';

  cgdn1_advisor::HistoryLog log;
  for (int i = 0; i < 1000; ++i) log.push(255, 255, 255, 255, 0);
  std::cout << "cgdn1/telemetry/history\t"
            << log.payload(1796572862u, 82800000u, 1439, 1439, 4294967295u, 512) << '\n';
  return 0;
}
'''
    out = compile_cpp(
        tmp_path, cpp,
        ROOT / "components/cgdn1_mqtt",
        ROOT / "components/cgdn1_advisor",
    )
    return out.splitlines()


def _build_ucode_samples():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required to run ucode builders")
    script = r'''
const [shim, calUc, aqiUc, txUc] = process.argv.slice(1);
const load = require(shim).load;
const cal = load(calUc);
const aqi = load(aqiUc);
const tx = load(txUc);
const now = 1796572862;
const events = Array.from({ length: 5 }, (_, i) => ({
  id: String(i + 1).padStart(8, '0'),
  start: now + 3600 * (i + 1),
  end: now + 3600 * (i + 2),
  all_day: i === 4,
  title: '"'.repeat(24),
}));
const calPayload = cal.build_payload(events, now, '0123456789abcdef01234567');
const doc = {
  current: { time: now },
  hourly: {
    time: Array.from({ length: 24 }, (_, i) => now + 1800 + i * 3600),
    pm2_5: Array(24).fill(999),
    pm10: Array(24).fill(999),
    us_aqi: Array(24).fill(500),
  },
};
const aqiPayload = JSON.stringify(aqi.normalize_aqi_forecast(doc, now));
const txState = tx.default_state();
txState.last_event = 'completed';
txState.last_event_ts = now;
const txRpc = {
  result: 'success',
  arguments: {
    torrents: [
      { id: 1, hashString: 'a'.repeat(40), name: '"'.repeat(48), status: 4, percentDone: 0.99,
        rateDownload: 1000000000, rateUpload: 1000000000, error: 2, errorString: 'Tracker timeout',
        leftUntilDone: 1, sizeWhenDone: 100, doneDate: 0, activityDate: now, isFinished: false },
      { id: 2, hashString: 'b'.repeat(40), name: 'Acked', status: 0, percentDone: 0.1,
        rateDownload: 0, rateUpload: 0, error: 3, errorString: 'Disk full',
        leftUntilDone: 90, sizeWhenDone: 100, doneDate: 0, activityDate: now, isFinished: false },
    ],
  },
};
const ackKey = tx.torrent_key(txRpc.arguments.torrents[1]) + ':3';
const txStatus = tx.process_rpc(txState, txRpc, now, 60, { [ackKey]: now }, 9091).status;
const txPayload = JSON.stringify(txStatus).replace(/\//g, '\\/');
console.log('home/calendar/events\t' + calPayload);
console.log('home/outdoor/aqi_forecast\t' + aqiPayload);
console.log('home/infra/transmission/status\t' + txPayload);
'''
    run = subprocess.run(
        [node, "-e", script, str(FIXTURES / "ucode-shim.cjs"),
         str(ROOT / "integrations/calendar/cgdn1-calendar.uc"),
         str(ROOT / "integrations/weather/cgdn1-aqi-forecast.uc"),
         str(ROOT / "integrations/transmission/cgdn1-transmission.uc")],
        text=True,
        capture_output=True,
        check=True,
    )
    return run.stdout.splitlines()


def _build_remaining_samples():
    u48 = "\u00e9" * 24
    u180 = "\u00e9" * 90
    items = [
        ("cgdn1/control/result", {
            "v": 1, "ts": TS_MAX, "id": CID, "op": "read_settings", "status": "applied",
            "protect_mode": 2, "dim_after": 30, "sleep_after": 60, "touch_wake": False,
            "night_start": 23, "night_start_m": 59, "night_end": 23, "night_end_m": 59,
            "pm25_thresh": 50, "co2_thresh": 1400, "notify_on": False, "notify_adv": False,
            "notify_wake": False, "notify_quiet": False, "notify_led": False, "notify_ttl": 120,
            "pred_on": False, "pred_h": 30, "n_pred": False, "n_vent": False, "n_act": False, "vent_on": False,
        }),
        ("cgdn1/control/set", {
            "v": 1, "ts": TS_MAX, "ttl": 15, "id": CID, "op": "settings",
            "protect_mode": 2, "dim_after": 30, "sleep_after": 60, "touch_wake": False,
            "night_start": 23, "night_start_m": 59, "night_end": 23, "night_end_m": 59,
            "pm25_thresh": 50, "co2_thresh": 1400, "notify_on": False, "notify_adv": False,
            "notify_wake": False, "notify_quiet": False, "notify_led": False, "notify_ttl": 120,
            "pred_on": False, "pred_h": 30, "n_pred": False, "n_vent": False, "n_act": False, "vent_on": False,
        }),
        ("cgdn1/control/result", {
            "v": 1, "ts": TS_MAX, "id": CID, "op": "profile_apply", "status": "blocked", "reason": "unavailable",
            "schema": 1, "kind": "profile", "key": 8, "boot": TS_MAX, "revision": TS_MAX,
            "name": '"' * 20,
            "values": "1400,50,6,17,1,3,16777215,1,1439,1439,1,1,4,1",
            "current": "1400,50,6,17,1,3,16777215,1,1439,1439,1,1,4,1",
            "active": 8, "failed": 16383, "sequence": TS_MAX, "cause": "manual-" + CID, "storage": "ram",
        }),
        ("cgdn1/productivity/sessions", {
            "v": 1, "ts": TS_MAX, "rev": TS_MAX,
            "sessions": [
                [5, 86400, 86400, '"' * 24], [5, 86400, 86400, '"' * 24],
                [5, 86400, 86400, '"' * 24], [5, 86400, 0, ""], [5, 86400, 86400, '"' * 24],
            ],
            "phase": 2, "cycle": 12,
            "laps_ms": [86399996, 86399997, 86399998, 86399999],
            "policy": [15, 15, 15, 15, 15, 15, 15],
        }),
        ("cgdn1/productivity/events", {
            "v": 1, "ts": TS_MAX, "rev": TS_MAX,
            "events": [[f"{i}" + "a" * 23, TS_MAX, 4, 6] for i in range(8)],
        }),
        ("cgdn1/control/set", {
            "v": 1, "ts": TS_MAX, "ttl": 15, "id": CID, "op": "notify",
            "title": u48, "body": u180, "duration": 120, "wake": False, "urgent": False,
        }),
        ("cgdn1/notify/push", {
            "v": 1, "ts": TS_MAX, "id": CID, "title": u48, "text": u180, "ttl": 120, "urgent": False,
        }),
        ("home/infra/network/status", {
            "v": 1, "ts": TS_MAX, "ttl": 600, "src": "net",
            "gw": "unknown", "inet": "unknown", "dns": "unknown", "ts_state": "unavailable",
            "ts_online": False, "mqtt": "degraded", "up_s": TS_MAX, "load": 256.99,
            "ram_pct": 100, "ram_mb": 32767, "temp_c": 150, "rx_kbs": 10000000.9, "tx_kbs": 10000000.9,
            "iface": "0123456789abcdef", "maint": False, "restarted": False, "svc_down": 32, "err": "unavailable",
        }),
    ]
    return [f"{topic}\t{json.dumps(obj, ensure_ascii=False, separators=(',', ':'))}" for topic, obj in items]


def generate_samples(tmp_path):
    lines = _build_cpp_samples(tmp_path) + _build_ucode_samples() + _build_remaining_samples()
    return ("\n".join(lines) + "\n").encode("utf-8")


def test_committed_mqtt_worst_case_payloads_match_builders_byte_for_byte(tmp_path):
    expected = generate_samples(tmp_path)
    actual = SAMPLE_FILE.read_bytes()
    assert b"\r" not in actual, "CRLF found in mqtt-worst-case-payloads.txt"
    assert actual == expected, (
        "tests/fixtures/mqtt-worst-case-payloads.txt is out of date; regenerate from builders"
    )
    for idx, line in enumerate(actual.decode("utf-8").splitlines(), start=1):
        topic, payload = line.split("\t", 1)
        assert topic and payload
        size = len(payload.encode("utf-8"))
        assert size <= 512, f"line {idx} ({topic}) is {size} bytes (> 512)"
        json.loads(payload)


def test_broker_limit_router_script_has_unix_newlines_and_safety_guards():
    raw = BROKER_SCRIPT.read_bytes()
    assert b"\r" not in raw, "CRLF found in v100-broker-limit-router.sh"
    text = raw.decode("utf-8")
    assert "/tmp/cgdn1-broker.*" in text
    assert "message_size_limit 512" in text
    assert "max_packet_size 1024" in text
    assert "1883" not in text
    assert "trap " in text
