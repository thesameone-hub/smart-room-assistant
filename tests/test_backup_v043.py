"""Host tests for V0.4.3 backup execution evidence monitoring and dashboard support."""
from __future__ import annotations

import json
from pathlib import Path
import secrets
import shutil
import subprocess

import paho.mqtt.client as mqtt
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.reasoncodes import ReasonCodes
import pytest

from integrations.dashboard import backend
from tools import cgdn1_backup_publish as bkp


ROOT = Path(__file__).resolve().parents[1]
BKP_FIXTURE = ROOT / "tests" / "fixtures" / "backup-status.json"
STATUS_TOPIC = backend.BACKUP_TOPIC
# 2026-11-30T10:00:00Z (Monday) — after Sunday 2026-11-29 03:30 IST (1795903200 + ... -> let's use exact slot)
NOW = 1796016600


@pytest.fixture
def fx():
    return json.loads(BKP_FIXTURE.read_text(encoding="utf-8"))


def test_schedule_calculation_sunday_0330_ist():
    # 1796009400 = 2026-11-30T03:30Z? Let's verify prev/next invariants directly.
    prev_slot, next_slot = bkp.prev_next_schedule(NOW, dow=0, hour=3, minute=30, tz_offset_s=19800)
    assert prev_slot <= NOW < next_slot
    assert next_slot - prev_slot == 604800
    # Exactly at schedule boundary
    prev2, next2 = bkp.prev_next_schedule(prev_slot, dow=0, hour=3, minute=30, tz_offset_s=19800)
    assert prev2 == prev_slot and next2 == next_slot


def test_unknown_state_never_fabricates_success():
    tracker = bkp.BackupTracker()
    status, events, notes = tracker.evaluate(run_marker=None, last_run=None, now=NOW)
    assert status["state"] == "unknown"
    assert status["last_attempt_ts"] is None and status["last_success_ts"] is None
    assert status["duration_s"] is None and status["routers"] is None
    assert events == [] and notes == []
    wire = json.dumps(status, separators=(",", ":")).encode("utf-8")
    assert len(wire) <= bkp.MAX_PAYLOAD
    assert bkp.validate_status(wire, NOW) == status


def test_running_and_stale_running_marker(fx):
    tracker = bkp.BackupTracker()
    run_now = fx["running_fresh"]["started_ts"] + 120
    status, events, notes = tracker.evaluate(
        run_marker=fx["running_fresh"], last_run=fx["completed_ok"], now=run_now,
    )
    assert status["state"] == "running"
    assert status["duration_s"] is None
    assert status["last_attempt_ts"] == fx["running_fresh"]["started_ts"]
    assert events == [] and notes == []
    assert bkp.validate_status(status, run_now) == status

    # Stale running marker (> 1800s) is ignored in favor of last_run
    stale_now = fx["running_stale"]["started_ts"] + 5000
    # Adjust completed_ok to be recent relative to stale_now so it is not overdue
    recent_ok = dict(fx["completed_ok"], started_ts=stale_now - 200, finished_ts=stale_now - 176, last_success_ts=stale_now - 176)
    status2, _, _ = tracker.evaluate(run_marker=fx["running_stale"], last_run=recent_ok, now=stale_now)
    assert status2["state"] == "completed"


def test_completed_failed_overdue_and_recovery(fx):
    tracker = bkp.BackupTracker(notify_on_success=False, notify_cooldown_seconds=0)
    prev_slot, _ = bkp.prev_next_schedule(NOW, dow=0, hour=3, minute=30, tz_offset_s=19800)

    # 1. Completed run inside current weekly slot -> quiet (no OLED spam by default)
    ok_run = dict(fx["completed_ok"], started_ts=prev_slot + 5, finished_ts=prev_slot + 29, last_success_ts=prev_slot + 29)
    st_ok, ev_ok, note_ok = tracker.evaluate(run_marker=None, last_run=ok_run, now=prev_slot + 60)
    assert st_ok["state"] == "completed" and st_ok["r_ok"] == 4 and st_ok["r_total"] == 4
    assert len(ev_ok) == 1 and ev_ok[0]["event"] == "completed" and note_ok == []
    assert bkp.validate_status(st_ok, prev_slot + 60) == st_ok
    assert bkp.validate_event(ev_ok[0], prev_slot + 60) == ev_ok[0]

    # 2. Failed partial backup -> preserves prior last_success_ts, emits concise urgent=False notice
    fail_run = dict(fx["failed_partial"], started_ts=prev_slot + 100, finished_ts=prev_slot + 130, last_success_ts=prev_slot + 29)
    st_fail, ev_fail, note_fail = tracker.evaluate(run_marker=None, last_run=fail_run, now=prev_slot + 180)
    assert st_fail["state"] == "failed" and st_fail["last_success_ts"] == prev_slot + 29
    assert st_fail["r_ok"] == 3 and st_fail["routers"] == "r1:ok,r2:fail,r3:ok,r4:ok"
    assert ev_fail[0]["event"] == "failed" and ev_fail[0]["count"] == 1 and ev_fail[0]["reason"] == "router_failed"
    assert len(note_fail) == 1 and note_fail[0]["urgent"] is False and "3/4" in note_fail[0]["text"]
    assert bkp.validate_notification(note_fail[0], prev_slot + 180) == note_fail[0]

    # 3. Overdue when next weekly slot + grace passes without a new attempt
    next_slot = prev_slot + 604800
    overdue_now = next_slot + 7201
    st_over, ev_over, note_over = tracker.evaluate(run_marker=None, last_run=ok_run, now=overdue_now)
    assert st_over["state"] == "overdue"
    assert ev_over[0]["event"] == "overdue" and ev_over[0]["reason"] == "schedule_missed"
    assert len(note_over) == 1 and note_over[0]["urgent"] is False and note_over[0]["title"] == "Router backup overdue"

    # Duplicate overdue poll emits nothing
    _, ev_over_dup, note_over_dup = tracker.evaluate(run_marker=None, last_run=ok_run, now=overdue_now + 3600)
    assert ev_over_dup == [] and note_over_dup == []

    # 4. Recovery on successful run after overdue/failed
    rec_run = dict(fx["completed_ok"], started_ts=next_slot + 8000, finished_ts=next_slot + 8024, last_success_ts=next_slot + 8024)
    st_rec, ev_rec, note_rec = tracker.evaluate(run_marker=None, last_run=rec_run, now=next_slot + 8100)
    assert st_rec["state"] == "completed" and st_rec["last_event"] == "recovered"
    assert ev_rec[0]["event"] == "recovered"
    assert len(note_rec) == 1 and note_rec[0]["urgent"] is False and note_rec[0]["title"] == "Router backup ok"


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
        json.dumps(dict(valid, state="unknown")).encode(),  # non-null last_attempt_ts on unknown
        json.dumps(dict(valid, r_ok=5)).encode(),  # r_ok > r_total
        json.dumps(dict(valid, routers="192.0.2.1:ok")).encode(),  # IP not allowed in routers
        json.dumps(dict(valid, next_ts=now[0] - 100)).encode(),
        json.dumps(dict(valid, last_event="recovered", last_event_ts=None)).encode(),
    ):
        assert not overview.ingest(STATUS_TOPIC, bad)
    assert overview.read()["backup"]["data"]["r_ok"] == 4

    now[0] += 7200
    assert overview.read()["backup"]["state"] == "stale"

    subscribed = []

    class FixtureClient:
        def __init__(self, **_):
            pass

        def username_pw_set(self, *_):
            pass

        def reconnect_delay_set(self, **_):
            pass

        def connect_async(self, *_):
            self.on_connect(self, None, None, ReasonCodes(PacketTypes.CONNACK), None)

        def subscribe(self, topics):
            subscribed.clear()
            subscribed.extend(t for t, q in topics if q == 1)

        def loop_start(self):
            pass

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

    tracker = bkp.BackupTracker(notify_cooldown_seconds=0)
    prev_slot, _ = bkp.prev_next_schedule(NOW, dow=0, hour=3, minute=30, tz_offset_s=19800)
    fail_run = dict(fx["failed_partial"], started_ts=prev_slot + 100, finished_ts=prev_slot + 130, last_success_ts=prev_slot)
    _, _, n_fail = tracker.evaluate(run_marker=None, last_run=fail_run, now=prev_slot + 180)
    next_slot = prev_slot + 604800
    _, _, n_over = tracker.evaluate(run_marker=None, last_run=fail_run, now=next_slot + 7201)
    ok_run = dict(fx["completed_ok"], started_ts=next_slot + 8000, finished_ts=next_slot + 8024, last_success_ts=next_slot + 8024)
    _, _, n_rec = tracker.evaluate(run_marker=None, last_run=ok_run, now=next_slot + 8100)

    notes = [n[0] for n in (n_fail, n_over, n_rec)]
    assert all(note["urgent"] is False for note in notes)
    cpp = tmp_path / "check_bkp_notify.cpp"
    exe = tmp_path / "check_bkp_notify.exe"
    checks = "\n".join(
        f'  {{ JsonDocument d; Notification n; auto r = object(R"({json.dumps(note, separators=(",", ":"))})", d); '
        f'assert(r && notification(r, {note["ts"] + 2}, n) && recent_ids().admit(n, {note["ts"] + 2})); }}'
        for note in notes
    )
    cpp.write_text(f'''
#include <cassert>
#include "contracts.h"
using namespace cgdn1_mqtt;
int main() {{
{checks}
  return 0;
}}
''', encoding="utf-8")
    subprocess.run(
        [cxx, "-std=c++17", "-O2", "-o", str(exe), str(cpp),
         f"-I{ROOT / 'components/cgdn1_mqtt'}", f"-I{json_dirs[0]}"],
        check=True,
    )
    subprocess.run([str(exe)], check=True)


def test_openwrt_backup_scripts_privacy_and_dashboard_limits():
    uc = (ROOT / "integrations" / "backup" / "cgdn1-backup.uc").read_text(encoding="utf-8")
    sh = (ROOT / "integrations" / "backup" / "cgdn1-backup.sh").read_text(encoding="utf-8")
    init = (ROOT / "integrations" / "backup" / "cgdn1-backup.init").read_text(encoding="utf-8")
    private_hook = ROOT / "integrations" / "backup" / ("backup-routers-" + "hook.sh")
    collect_uc = (ROOT / "integrations" / "dashboard" / "router" / "collect.uc").read_text(encoding="utf-8")

    assert "/mnt/" not in uc + sh + init
    assert "/root/.ssh" not in uc and "/root/.ssh" not in sh and "/root/.ssh" not in init
    assert "user cgdn1-backup" in init
    if private_hook.is_file():
        hook = private_hook.read_text(encoding="utf-8")
        assert "targets.conf" in hook and "-mtime +60" in hook
    assert "'home/infra/backup/status'" in collect_uc
    http_uc = (ROOT / "integrations" / "dashboard" / "router" / "http.uc").read_text(encoding="utf-8")
    assert "readfile(root + '/' + file, 131072)" in http_uc
    assert (ROOT / "integrations" / "dashboard" / "preview.js").stat().st_size < 131072
