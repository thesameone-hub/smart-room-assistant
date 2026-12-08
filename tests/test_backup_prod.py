"""Production ucode tests for V0.4.3 backup execution evidence monitoring."""
from __future__ import annotations

import json
from pathlib import Path
import re
import secrets
import shutil
import subprocess

import paho.mqtt.client as mqtt
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.reasoncodes import ReasonCodes
import pytest

from integrations.dashboard import backend

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
SHIM = ROOT / "tests" / "fixtures" / "ucode-shim.cjs"
UC_PATH = ROOT / "integrations" / "backup" / "cgdn1-backup.uc"
BKP_FIXTURE = ROOT / "tests" / "fixtures" / "backup-status.json"
STATUS_TOPIC = backend.BACKUP_TOPIC
NOW = 1796016600
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


def _valid_bkp_status(obj: dict, now: int) -> bool:
    ov = backend.Overview(lambda: now)
    ov.connected(True)
    return ov.ingest(STATUS_TOPIC, json.dumps(obj, separators=(",", ":")).encode("utf-8"), expiry=7200)


def _valid_bkp_event(obj: dict, now: int) -> bool:
    if set(obj.keys()) != {"v", "ts", "id", "src", "event", "count", "reason"}:
        return False
    if obj["v"] != 1 or obj["src"] != "backup" or not (1704067200 <= obj["ts"] <= now and now - obj["ts"] < 300):
        return False
    if not isinstance(obj["id"], str) or not ID_RE.fullmatch(obj["id"]):
        return False
    if obj["event"] not in ("completed", "failed", "overdue", "recovered") or not (type(obj["count"]) is int and 1 <= obj["count"] <= 16):
        return False
    if obj["reason"] not in ("ok", "router_failed", "mount_unavailable", "schedule_missed"):
        return False
    return len(json.dumps(obj, separators=(",", ":")).encode("utf-8")) <= 512


def _valid_notification(obj: dict, now: int) -> bool:
    if set(obj.keys()) != {"v", "ts", "id", "title", "text", "ttl", "urgent"}:
        return False
    if obj["v"] != 1 or type(obj["urgent"]) is not bool or not (type(obj["ttl"]) is int and 5 <= obj["ttl"] <= 120):
        return False
    if not (1704067200 <= obj["ts"] <= now and now - obj["ts"] < obj["ttl"]):
        return False
    if not isinstance(obj["id"], str) or not ID_RE.fullmatch(obj["id"]):
        return False
    for key, lim, empty_ok in (("title", 48, True), ("text", 180, False)):
        t = obj[key]
        if not isinstance(t, str) or len(t.encode("utf-8")) > lim or (not empty_ok and not t.strip(" ")):
            return False
        if any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in t):
            return False
    return len(json.dumps(obj, separators=(",", ":")).encode("utf-8")) <= 512


def _run_uc(script: str, payload: dict | None = None):
    if not NODE:
        pytest.skip("node is required for ucode shim tests")
    run = subprocess.run(
        [NODE, "-e", script, str(SHIM), str(UC_PATH)],
        input=json.dumps(payload or {}),
        capture_output=True,
        text=True,
    )
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


@pytest.fixture
def fx():
    return json.loads(BKP_FIXTURE.read_text(encoding="utf-8"))


def test_schedule_calculation_sunday_0330_ist():
    res = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const m = require(shim).load(uc);
const { now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const [p1, n1] = m.prev_next_schedule(now, 0, 3, 30, 19800);
const [p2, n2] = m.prev_next_schedule(p1, 0, 3, 30, 19800);
console.log(JSON.stringify({ p1, n1, p2, n2 }));
""",
        {"now": NOW},
    )
    assert res["p1"] <= NOW < res["n1"]
    assert res["n1"] - res["p1"] == 604800
    assert res["p2"] == res["p1"] and res["n2"] == res["n1"]


def test_unknown_state_never_fabricates_success():
    res = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const m = require(shim).load(uc);
const { now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const cfg = { schedule_dow: 0, schedule_hour: 3, schedule_minute: 30, tz_offset_s: 19800,
              grace_seconds: 7200, notify_on_success: false, notify_cooldown_seconds: 3600 };
const out = m.evaluate(m.default_state(), null, null, now, cfg);
console.log(JSON.stringify({ max: m.MAX_PAYLOAD, out }));
""",
        {"now": NOW},
    )
    status = res["out"]["status"]
    assert status["state"] == "unknown"
    assert status["last_attempt_ts"] is None and status["last_success_ts"] is None
    assert status["duration_s"] is None and status["routers"] is None
    assert res["out"]["events"] == [] and res["out"]["notifications"] == []
    wire = json.dumps(status, separators=(",", ":")).encode("utf-8")
    assert len(wire) <= res["max"]
    ov = backend.Overview(lambda: NOW)
    ov.connected(True)
    assert ov.ingest(STATUS_TOPIC, wire, expiry=7200)


def test_running_and_stale_running_marker(fx):
    run_now = fx["running_fresh"]["started_ts"] + 120
    stale_now = fx["running_stale"]["started_ts"] + 5000
    recent_ok = dict(fx["completed_ok"], started_ts=stale_now - 200, finished_ts=stale_now - 176, last_success_ts=stale_now - 176)
    res = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const m = require(shim).load(uc);
const d = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const cfg = { schedule_dow: 0, schedule_hour: 3, schedule_minute: 30, tz_offset_s: 19800,
              grace_seconds: 7200, notify_on_success: false, notify_cooldown_seconds: 3600 };
const r1 = m.evaluate(m.default_state(), d.running_fresh, d.completed_ok, d.run_now, cfg);
const r2 = m.evaluate(m.default_state(), d.running_stale, d.recent_ok, d.stale_now, cfg);
console.log(JSON.stringify({ r1, r2 }));
""",
        {
            "running_fresh": fx["running_fresh"],
            "completed_ok": fx["completed_ok"],
            "run_now": run_now,
            "running_stale": fx["running_stale"],
            "recent_ok": recent_ok,
            "stale_now": stale_now,
        },
    )
    st1 = res["r1"]["status"]
    assert st1["state"] == "running"
    assert st1["duration_s"] is None
    assert st1["last_attempt_ts"] == fx["running_fresh"]["started_ts"]
    assert res["r1"]["events"] == [] and res["r1"]["notifications"] == []
    assert _valid_bkp_status(st1, run_now)
    assert res["r2"]["status"]["state"] == "completed"


def test_completed_failed_overdue_and_recovery(fx):
    res = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const m = require(shim).load(uc);
const { fx, now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const cfg = { schedule_dow: 0, schedule_hour: 3, schedule_minute: 30, tz_offset_s: 19800,
              grace_seconds: 7200, notify_on_success: false, notify_cooldown_seconds: 0 };
const st = m.default_state();
const [prev_slot] = m.prev_next_schedule(now, 0, 3, 30, 19800);
const next_slot = prev_slot + 604800;
const ok_run = { ...fx.completed_ok, started_ts: prev_slot + 5, finished_ts: prev_slot + 29, last_success_ts: prev_slot + 29 };
const r_ok = m.evaluate(st, null, ok_run, prev_slot + 60, cfg);
const fail_run = { ...fx.failed_partial, started_ts: prev_slot + 100, finished_ts: prev_slot + 130, last_success_ts: prev_slot + 29 };
const r_fail = m.evaluate(st, null, fail_run, prev_slot + 180, cfg);
const r_over = m.evaluate(st, null, ok_run, next_slot + 7201, cfg);
const r_over_dup = m.evaluate(st, null, ok_run, next_slot + 7201 + 3600, cfg);
const rec_run = { ...fx.completed_ok, started_ts: next_slot + 8000, finished_ts: next_slot + 8024, last_success_ts: next_slot + 8024 };
const r_rec = m.evaluate(st, null, rec_run, next_slot + 8100, cfg);
console.log(JSON.stringify({ prev_slot, r_ok, r_fail, r_over, r_over_dup, r_rec }));
""",
        {"fx": fx, "now": NOW},
    )
    prev_slot = res["prev_slot"]
    assert res["r_ok"]["status"]["state"] == "completed" and res["r_ok"]["status"]["r_ok"] == 4 and res["r_ok"]["status"]["r_total"] == 4
    assert len(res["r_ok"]["events"]) == 1 and res["r_ok"]["events"][0]["event"] == "completed" and res["r_ok"]["notifications"] == []
    assert _valid_bkp_status(res["r_ok"]["status"], prev_slot + 60)
    assert _valid_bkp_event(res["r_ok"]["events"][0], prev_slot + 60)

    st_fail = res["r_fail"]["status"]
    assert st_fail["state"] == "failed" and st_fail["last_success_ts"] == prev_slot + 29
    assert st_fail["r_ok"] == 3 and st_fail["routers"] == "r1:ok,r2:fail,r3:ok,r4:ok"
    assert res["r_fail"]["events"][0]["event"] == "failed" and res["r_fail"]["events"][0]["count"] == 1 and res["r_fail"]["events"][0]["reason"] == "router_failed"
    assert len(res["r_fail"]["notifications"]) == 1 and res["r_fail"]["notifications"][0]["urgent"] is False and "3/4" in res["r_fail"]["notifications"][0]["text"]
    assert _valid_notification(res["r_fail"]["notifications"][0], prev_slot + 180)

    assert res["r_over"]["status"]["state"] == "overdue"
    assert res["r_over"]["events"][0]["event"] == "overdue" and res["r_over"]["events"][0]["reason"] == "schedule_missed"
    assert len(res["r_over"]["notifications"]) == 1 and res["r_over"]["notifications"][0]["urgent"] is False and res["r_over"]["notifications"][0]["title"] == "Router backup overdue"
    assert res["r_over_dup"]["events"] == [] and res["r_over_dup"]["notifications"] == []

    assert res["r_rec"]["status"]["state"] == "completed" and res["r_rec"]["status"]["last_event"] == "recovered"
    assert res["r_rec"]["events"][0]["event"] == "recovered"
    assert len(res["r_rec"]["notifications"]) == 1 and res["r_rec"]["notifications"][0]["urgent"] is False and res["r_rec"]["notifications"][0]["title"] == "Router backup ok"


def test_dashboard_backend_backup_validation_staleness_and_subscription(monkeypatch):
    now = [NOW]
    overview = backend.Overview(lambda: now[0])
    overview.connected(True)
    valid = {
        "v": 1, "ts": now[0] - 60, "src": "backup", "state": "completed",
        "last_attempt_ts": now[0] - 3600, "last_success_ts": now[0] - 3576,
        "duration_s": 24, "next_ts": now[0] + 500000,
        "r_ok": 4, "r_total": 4, "routers": "r1:ok,r2:ok,r3:ok,r4:ok",
        "last_event": "completed", "last_event_ts": now[0] - 3576,
    }
    assert overview.ingest(STATUS_TOPIC, json.dumps(valid).encode("utf-8"), expiry=7200)
    assert overview.read()["backup"]["state"] == "fresh"
    for bad in (
        b" " * 513,
        json.dumps(dict(valid, ts=now[0] + 5)).encode(),
        json.dumps(dict(valid, ts=now[0] - 7200)).encode(),
        json.dumps(dict(valid, src="other")).encode(),
        json.dumps(dict(valid, state="skipped")).encode(),
        json.dumps(dict(valid, state="unknown")).encode(),
        json.dumps(dict(valid, r_ok=5)).encode(),
        json.dumps(dict(valid, routers="192.0.2.1:ok")).encode(),
        json.dumps(dict(valid, next_ts=now[0] - 100)).encode(),
        json.dumps(dict(valid, last_event="recovered", last_event_ts=None)).encode(),
    ):
        assert not overview.ingest(STATUS_TOPIC, bad)
    assert overview.read()["backup"]["data"]["r_ok"] == 4
    now[0] += 7200
    assert overview.read()["backup"]["state"] == "stale"

    subscribed = []

    class FixtureClient:
        def __init__(self, **_): pass
        def username_pw_set(self, *_): pass
        def reconnect_delay_set(self, **_): pass
        def connect_async(self, *_):
            self.on_connect(self, None, None, ReasonCodes(PacketTypes.CONNACK), None)
        def subscribe(self, topics):
            subscribed.clear()
            subscribed.extend(t for t, q in topics if q == 1)
        def loop_start(self): pass

    monkeypatch.setattr(mqtt, "Client", FixtureClient)
    backend.mqtt_start(overview, {"broker": "broker.invalid", "username": "u", "password": secrets.token_hex(8), "infra": True})
    assert STATUS_TOPIC in subscribed


def test_v037_firmware_contracts_accept_backup_notifications(tmp_path, fx):
    json_dirs = list((ROOT / ".esphome/build").glob("*/managed_components/bblanchon__arduinojson/src"))
    if not json_dirs:
        pytest.skip("build the opt-in profile to materialize pinned ArduinoJson headers")
    cxx = shutil.which("g++") or shutil.which("clang++")
    if not cxx:
        pytest.skip("no host C++ compiler")

    notes = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const m = require(shim).load(uc);
const { fx, now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const cfg = { schedule_dow: 0, schedule_hour: 3, schedule_minute: 30, tz_offset_s: 19800,
              grace_seconds: 7200, notify_on_success: false, notify_cooldown_seconds: 0 };
const st = m.default_state();
const [prev_slot] = m.prev_next_schedule(now, 0, 3, 30, 19800);
const next_slot = prev_slot + 604800;
const fail_run = { ...fx.failed_partial, started_ts: prev_slot + 100, finished_ts: prev_slot + 130, last_success_ts: prev_slot };
const n1 = m.evaluate(st, null, fail_run, prev_slot + 180, cfg).notifications[0];
const n2 = m.evaluate(st, null, fail_run, next_slot + 7201, cfg).notifications[0];
const ok_run = { ...fx.completed_ok, started_ts: next_slot + 8000, finished_ts: next_slot + 8024, last_success_ts: next_slot + 8024 };
const n3 = m.evaluate(st, null, ok_run, next_slot + 8100, cfg).notifications[0];
console.log(JSON.stringify([n1, n2, n3]));
""",
        {"fx": fx, "now": NOW},
    )
    assert all(n["urgent"] is False for n in notes)
    cpp = tmp_path / "check_bkp_notify.cpp"
    exe = tmp_path / "check_bkp_notify.exe"
    checks = "\n".join(
        f'  {{ JsonDocument d; Notification n; auto r = object(R"({json.dumps(note, separators=(",", ":"))})", d); '
        f'assert(r && notification(r, {note["ts"] + 2}, n) && recent_ids().admit(n, {note["ts"] + 2})); }}'
        for note in notes
    )
    cpp.write_text(f'#include <cassert>\n#include "contracts.h"\nusing namespace cgdn1_mqtt;\nint main() {{\n{checks}\n  return 0;\n}}\n', encoding="utf-8")
    subprocess.run([cxx, "-std=c++17", "-O2", "-o", str(exe), str(cpp), f"-I{ROOT / 'components/cgdn1_mqtt'}", f"-I{json_dirs[0]}"], check=True)
    subprocess.run([str(exe)], check=True)


def test_openwrt_backup_scripts_privacy_and_dashboard_limits():
    uc = UC_PATH.read_text(encoding="utf-8")
    sh = (ROOT / "integrations/backup/cgdn1-backup.sh").read_text(encoding="utf-8")
    init = (ROOT / "integrations/backup/cgdn1-backup.init").read_text(encoding="utf-8")
    hook_path = ROOT / "integrations/backup/backup-routers-hook.sh"
    collect_uc = (ROOT / "integrations/dashboard/router/collect.uc").read_text(encoding="utf-8")
    http_uc = (ROOT / "integrations/dashboard/router/http.uc").read_text(encoding="utf-8")

    assert "/mnt/media" not in uc and "/mnt/media" not in sh and "/mnt/media" not in init
    assert "/root/.ssh" not in uc and "/root/.ssh" not in sh and "/root/.ssh" not in init
    assert "user cgdn1-backup" in init
    if hook_path.is_file():
        hook = hook_path.read_text(encoding="utf-8")
        assert "targets.conf" in hook and "-mtime +60" in hook
    assert "'home/infra/backup/status'" in collect_uc
    assert "readfile(root + '/' + file, 131072)" in http_uc
    assert (ROOT / "integrations/dashboard/preview.js").stat().st_size < 131072
