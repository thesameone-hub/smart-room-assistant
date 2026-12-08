"""Every MQTT payload must fit the production broker's 512-byte message_size_limit
and the Router's reverted 513/514-byte receipt limits (while cached state stays 1025).

Covers:
- All pages control results built by components/cgdn1_mqtt/pages_result.h (D-1 regression)
  and their expansion in integrations/dashboard/router/control.uc.
- Reverted Router caps (control_events.uc: 513; control.uc receipt: 514/513; state: 1025; command: 512).
- Worst-case payload sizes for every other MQTT message type approaching 512 bytes
  (history_log.h, calendar, read_settings, settings command, profile_apply, productivity
  sessions/events, UTF-8 notify/push, and escaped-quote rejection guard).
"""
import json
import re
import shutil
import subprocess

import pytest

from test_v030 import ROOT, compile_cpp

ROUTER = ROOT / "integrations" / "dashboard" / "router"
FIRMWARE = (ROOT / "packages" / "prod_mqtt.yaml").read_text(encoding="utf-8")

BASE_KEYS = {"v", "ts", "id", "op", "status"}
PAGES_KEYS = {
    "page", "home", "visible", "rotate", "return_minutes", "order",
    "style", "fields", "row", "battery", "format24", "rotation_on",
    "seconds", "shift", "dim", "sensors", "effective", "p_mode",
    "storage", "night", "reason", "dismissed", "snoozed_pages",
}
PAGES_OPS = (
    "read_pages", "pages", "smart_pages", "show_page",
    "rotation", "protection", "clock", "reset_pages",
)


def _firmware_pages_assignments():
    start = FIRMWARE.index("PagesResultFields pr;")
    end = FIRMWARE.index("format_pages_result(pr);", start)
    return set(re.findall(r"pr\.(\w+)\s*=", FIRMWARE[start:end]))


def _build_all_pages_ops(tmp_path):
    cpp = r'''
#include <iostream>
#include "pages_result.h"
using namespace cgdn1_mqtt;
int main() {
  const char *ops[] = {"read_pages","pages","smart_pages","show_page",
                       "rotation","protection","clock","reset_pages"};
  for (const char *op : ops) {
    PagesResultFields f;
    f.ts = 4294967295u;
    f.id = "0123456789abcdef0123456789abcdef";
    f.op = op;
    f.status = "blocked";
    f.page = 19; f.home = 17; f.visible = 262143u; f.rotate = 262143u;
    f.return_minutes = 15; f.order = "019234567abcdefgh8";
    f.style = 3; f.fields = 31; f.row = 3; f.battery = 2;
    f.format24 = false; f.rotation_on = false;
    f.seconds = 300; f.shift = 120; f.dim = 60;
    f.sensors = "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff";
    f.effective = 262143u; f.p_mode = 4; f.storage = "defaults";
    f.night = false; f.reason = "ddddddddddddd";
    f.dismissed = 1048575u; f.snoozed_pages = 1048575u;
    std::cout << op << '\t' << format_pages_result(f) << '\n';
  }
  PagesResultFields typ;
  typ.ts = 1796572862u;
  typ.id = "0123456789abcdef0123456789abcdef";
  typ.op = "read_pages"; typ.status = "applied";
  typ.page = 7; typ.home = 0; typ.visible = 131067u; typ.rotate = 130811u;
  typ.return_minutes = 2; typ.order = "019234567abcdefgh8";
  typ.style = 0; typ.fields = 31; typ.row = 0; typ.battery = 0;
  typ.format24 = false; typ.rotation_on = true;
  typ.seconds = 60; typ.shift = 20; typ.dim = 35;
  typ.sensors = "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff";
  typ.effective = 34715u; typ.p_mode = 1; typ.storage = "stored";
  typ.night = false; typ.reason = "ddddddddddddd";
  typ.dismissed = 0; typ.snoozed_pages = 0;
  std::cout << "typical\t" << format_pages_result(typ) << '\n';
  return 0;
}
'''
    out = compile_cpp(tmp_path, cpp, ROOT / "components/cgdn1_mqtt")
    return dict(line.split("\t", 1) for line in out.splitlines() if line)


def _limit(path, pattern):
    match = re.search(pattern, (ROUTER / path).read_text(encoding="utf-8"))
    assert match, f"{path}: {pattern}"
    return int(match.group(1))


def test_firmware_populates_every_pages_result_field():
    expected = (BASE_KEYS - {"v"}) | PAGES_KEYS
    assert _firmware_pages_assignments() == expected


def test_result_fits_the_broker_message_limit_and_expands_in_router(tmp_path):
    """Every pages op stays <= 512 B worst-case (<= 470 B typical) and expands to the full field set."""
    built = _build_all_pages_ops(tmp_path)
    for op in PAGES_OPS:
        raw = built[op]
        size = len(raw.encode("utf-8"))
        assert size <= 512, f"worst-case {op} result is {size} bytes (> 512)"
    typ_size = len(built["typical"].encode("utf-8"))
    assert typ_size <= 470, f"typical read_pages result is {typ_size} bytes (> 470)"

    node = shutil.which("node")
    if not node:
        pytest.skip("node is required to verify Router expansion")
    ctl_src = (ROUTER / "control.uc").read_text(encoding="utf-8")
    match = re.search(
        r"(const PAGES_COMPACT_MAP\s*=\s*\{.*?\};\s*export function expand_pages_result\(ack\)\s*\{.*?\r?\n\})",
        ctl_src,
        re.DOTALL,
    )
    assert match, "PAGES_COMPACT_MAP / expand_pages_result not found in control.uc"
    snippet = tmp_path / "expand_pages.uc"
    snippet.write_text(match.group(1) + "\n", encoding="utf-8")
    script = (
        "const [shim, ctl] = process.argv.slice(1);"
        "const mod = require(shim).load(ctl);"
        "const obj = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));"
        "console.log(JSON.stringify(mod.expand_pages_result(obj)));"
    )
    run = subprocess.run(
        [node, "-e", script, str(ROOT / "tests/fixtures/ucode-shim.cjs"), str(snippet)],
        input=built["smart_pages"],
        text=True,
        capture_output=True,
        check=True,
    )
    decoded = json.loads(run.stdout)
    assert set(decoded) == BASE_KEYS | PAGES_KEYS
    assert decoded["op"] == "smart_pages"
    assert decoded["dismissed"] == 1048575 and decoded["snoozed_pages"] == 1048575
    assert decoded["sensors"] == "f" * 84 and decoded["order"] == "019234567abcdefgh8"


def test_reverted_router_limits_match_broker_contract(tmp_path):
    built = _build_all_pages_ops(tmp_path)
    worst_compact = max(len(built[op].encode("utf-8")) for op in PAGES_OPS)
    assert worst_compact <= 512

    # Reverted listener line cap (512 B payload + trailing newline = 513).
    assert _limit("control_events.uc", r"length\(line\) > (\d+)") == 513
    # Reverted gateway receipt cap (513 accepted, 514 read).
    assert _limit("control.uc", r"/receipt', (\d+)\)") == 514
    assert _limit("control.uc", r"length\(result\) <= (\d+)") == 513
    # Cached state stays 1025 so expanded one-line pretty JSON (~600-630 B) is readable.
    expanded_worst = {
        "v": 1, "ts": 4294967295, "id": "0" * 32, "op": "smart_pages", "status": "blocked",
        "page": 19, "home": 17, "visible": 262143, "rotate": 262143, "return_minutes": 15,
        "order": "019234567abcdefgh8", "style": 3, "fields": 31, "row": 3, "battery": 2,
        "format24": False, "rotation_on": False, "seconds": 300, "shift": 120, "dim": 60,
        "sensors": "f" * 84, "effective": 262143, "p_mode": 4, "storage": "defaults",
        "night": False, "reason": "ddddddddddddd", "dismissed": 1048575, "snoozed_pages": 1048575,
    }
    pretty = len(json.dumps(expanded_worst)) + 4
    state_cap = _limit("control.uc", r"/state', (\d+)\)")
    assert state_cap == 1025 and state_cap > pretty


def test_commands_keep_the_512_byte_limit():
    assert _limit("control.uc", r"length\(body\) > (\d+)\) return reply\('413") == 512


def test_history_log_worst_case_fits_512(tmp_path):
    cpp = r'''
#include <cassert>
#include <iostream>
#include "history_log.h"
int main() {
  cgdn1_advisor::HistoryLog log;
  for (int i = 0; i < 1000; ++i) log.push(255, 255, 255, 255, 0);
  const std::string p = log.payload(4294967295u, 82800000u, 1439, 1439, 4294967295u, 512);
  assert(p.size() <= 512 && p.back() == '}');
  std::cout << p << '\n';
  return 0;
}
'''
    out = compile_cpp(tmp_path, cpp, ROOT / "components/cgdn1_advisor").strip()
    assert len(out.encode("utf-8")) <= 512
    assert json.loads(out)["v"] == 1


def test_calendar_worst_case_fits_512():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required to test cgdn1-calendar.uc")
    script = r'''
const [shim, uc] = process.argv.slice(1);
const mod = require(shim).load(uc);
const now = 1796572862;
const quoted = Array.from({ length: 5 }, (_, i) => ({
  id: String(i + 1).padStart(8, '0'),
  start: now + 3600 * (i + 1),
  end: now + 3600 * (i + 2),
  all_day: i === 4,
  title: '"'.repeat(24),
}));
const p1 = mod.build_payload(quoted, now, '0123456789abcdef01234567');
// Also verify multi-byte UTF-8 ICS summary is sanitized to printable ASCII <= 24 chars.
const ics = [
  'BEGIN:VCALENDAR', 'VERSION:2.0',
  ...Array.from({ length: 5 }, (_, i) => [
    'BEGIN:VEVENT',
    `UID:utf8-${i}@example.invalid`,
    `DTSTART:20261207T1${i}0000Z`,
    `DTEND:20261207T1${i}3000Z`,
    `SUMMARY:Café µg/m³ 日本語 Event ${i} ` + 'Z'.repeat(30),
    'END:VEVENT',
  ].join('\r\n')),
  'END:VCALENDAR',
].join('\r\n');
const parsed = mod.parse_ics(ics, now, 0);
const p2 = mod.build_payload(parsed, now, '0123456789abcdef01234567');
console.log(JSON.stringify({ p1, p2 }));
'''
    run = subprocess.run(
        [node, "-e", script, str(ROOT / "tests/fixtures/ucode-shim.cjs"),
         str(ROOT / "integrations/calendar/cgdn1-calendar.uc")],
        text=True,
        capture_output=True,
        check=True,
    )
    res = json.loads(run.stdout)
    for key in ("p1", "p2"):
        raw = res[key]
        assert raw is not None
        assert len(raw.encode("utf-8")) <= 512, f"{key} is {len(raw.encode('utf-8'))} B"
        assert json.loads(raw)["v"] == 1


def test_other_approaching_512_mqtt_payloads():
    """Worst-case sizes for every other MQTT payload type approaching 512 bytes."""
    cid = "0123456789abcdef0123456789abcdef"
    ts = 4294967295
    u48 = "\u00e9" * 24        # 48 UTF-8 bytes (2-byte scalar)
    u180 = "\u00e9" * 90       # 180 UTF-8 bytes
    u48_3b = "\u4e2d" * 16     # 48 UTF-8 bytes (3-byte CJK scalar)
    u180_4b = "\U0001f321" * 45  # 180 UTF-8 bytes (4-byte emoji scalar)
    assert len(u48.encode()) == len(u48_3b.encode()) == 48
    assert len(u180.encode()) == len(u180_4b.encode()) == 180

    cases = {
        "read_settings_result": {
            "v": 1, "ts": ts, "id": cid, "op": "read_settings", "status": "applied",
            "protect_mode": 2, "dim_after": 30, "sleep_after": 60, "touch_wake": False,
            "night_start": 23, "night_start_m": 59, "night_end": 23, "night_end_m": 59,
            "pm25_thresh": 50, "co2_thresh": 1400, "notify_on": False, "notify_adv": False,
            "notify_wake": False, "notify_quiet": False, "notify_led": False, "notify_ttl": 120,
            "pred_on": False, "pred_h": 30, "n_pred": False, "n_vent": False, "n_act": False, "vent_on": False,
        },
        "settings_command": {
            "v": 1, "ts": ts, "ttl": 15, "id": cid, "op": "settings",
            "protect_mode": 2, "dim_after": 30, "sleep_after": 60, "touch_wake": False,
            "night_start": 23, "night_start_m": 59, "night_end": 23, "night_end_m": 59,
            "pm25_thresh": 50, "co2_thresh": 1400, "notify_on": False, "notify_adv": False,
            "notify_wake": False, "notify_quiet": False, "notify_led": False, "notify_ttl": 120,
            "pred_on": False, "pred_h": 30, "n_pred": False, "n_vent": False, "n_act": False, "vent_on": False,
        },
        "profile_apply_result": {
            "v": 1, "ts": ts, "id": cid, "op": "profile_apply", "status": "blocked", "reason": "unavailable",
            "schema": 1, "kind": "profile", "key": 8, "boot": ts, "revision": ts,
            "name": '"' * 20,
            "values": "1400,50,6,17,1,3,16777215,1,1439,1439,1,1,4,1",
            "current": "1400,50,6,17,1,3,16777215,1,1439,1439,1,1,4,1",
            "active": 8, "failed": 16383, "sequence": ts, "cause": "manual-" + cid, "storage": "ram",
        },
        "productivity_sessions": {
            "v": 1, "ts": ts, "rev": ts,
            "sessions": [
                [5, 86400, 86400, '"' * 24], [5, 86400, 86400, '"' * 24],
                [5, 86400, 86400, '"' * 24], [5, 86400, 0, ""], [5, 86400, 86400, '"' * 24],
            ],
            "phase": 2, "cycle": 12,
            "laps_ms": [86399996, 86399997, 86399998, 86399999],
            "policy": [15, 15, 15, 15, 15, 15, 15],
        },
        "productivity_events": {
            "v": 1, "ts": ts, "rev": ts,
            "events": [[f"{i}" + "a" * 23, ts, 4, 6] for i in range(8)],
        },
        "notify_command_utf8_2b": {
            "v": 1, "ts": ts, "ttl": 15, "id": cid, "op": "notify",
            "title": u48, "body": u180, "duration": 120, "wake": False, "urgent": False,
        },
        "notify_command_utf8_3b4b": {
            "v": 1, "ts": ts, "ttl": 15, "id": cid, "op": "notify",
            "title": u48_3b, "body": u180_4b, "duration": 120, "wake": False, "urgent": False,
        },
        "notify_command_persistent_no_led": {
            "v": 1, "ts": ts, "ttl": 15, "id": cid, "op": "notify",
            "title": u48_3b, "body": u180_4b, "duration": 0, "wake": False, "urgent": False,
            "persistent": True, "led": False,
        },
        "notify_ack_command": {
            "v": 1, "ts": ts, "ttl": 15, "id": cid, "op": "notify_ack",
            "target": cid, "action": "dismiss",
        },
        "notify_ack_result": {
            "v": 1, "ts": ts, "id": cid, "op": "notify_ack", "status": "blocked",
            "reason": "none", "action": "dismiss", "active": 2,
        },
        "notify_push_utf8": {
            "v": 1, "ts": ts, "id": cid, "title": u48_3b, "text": u180_4b, "ttl": 120, "urgent": False,
        },
        "telemetry_summary": {
            "v": 1, "ts": ts, "sev": "ALERT", "heap": 4194304,
            "co2": 40000.123, "pm25": 1000.1234, "pm1": 1000.1234, "pm10": 1000.1234,
            "temp": -40.12345, "rh": 100.12345, "snoozed": False,
            "act": "A" * 40, "rsn": "B" * 60, "oled": "notify_wake", "lvl": 6,
        },
        "telemetry_intel": {
            "v": 1, "ts": ts, "tier": 6, "sev": "ALERT", "code": 23, "conf": "medium",
            "pred": "insufficient", "pm": 4, "pr": -9999.9, "plo": 255, "phi": 255, "pt": 40000,
            "vent": "conflict_thermal", "vopp": 12, "ot": 3, "act_st": "Target reached",
            "act_id": "0123456789ab", "act_b": 40000.1, "act_c": 40000.1, "act_e": ts,
            "c_r": -9999.9, "c_c": 100,
        },
        "network_status": {
            "v": 1, "ts": ts, "ttl": 600, "src": "net",
            "gw": "unknown", "inet": "unknown", "dns": "unknown", "ts_state": "unavailable",
            "ts_online": False, "mqtt": "degraded", "up_s": ts, "load": 256.99,
            "ram_pct": 100, "ram_mb": 32767, "temp_c": 150, "rx_kbs": 10000000.9, "tx_kbs": 10000000.9,
            "iface": "0123456789abcdef", "maint": False, "restarted": False, "svc_down": 32, "err": "unavailable",
        },
        "backup_status": {
            "v": 1, "ts": ts, "src": "backup", "state": "completed",
            "last_attempt_ts": ts, "last_success_ts": ts, "duration_s": 86400, "next_ts": ts,
            "r_ok": 16, "r_total": 16, "routers": "r1:ok,r2:ok,r3:ok,r4:ok," * 4,
            "last_event": "completed", "last_event_ts": ts,
        },
    }
    for name, obj in cases.items():
        wire = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        assert len(wire) <= 512, f"{name} is {len(wire)} bytes (> 512)"

    # Documented escape edge case: 48 '"' + 180 '"' exceeds 512 B when JSON-escaped,
    # so control.uc's 512 B wire-size guard (413) and contracts.h MAX_PAYLOAD=512 reject it.
    escaped_notify = json.dumps({
        "v": 1, "ts": ts, "ttl": 15, "id": cid, "op": "notify",
        "title": '"' * 48, "body": '"' * 180, "duration": 120, "wake": False, "urgent": False,
    }, separators=(",", ":")).encode("utf-8")
    assert len(escaped_notify) > 512
    assert _limit("control.uc", r"length\(body\) > (\d+)\) return reply\('413") == 512
