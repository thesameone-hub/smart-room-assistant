"""Host tests for V0.4.2 standby-preserving NAS & storage monitoring and dashboard support."""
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
from tools import cgdn1_nas_publish as nas


ROOT = Path(__file__).resolve().parents[1]
NAS_FIXTURE = ROOT / "tests" / "fixtures" / "nas-storage.json"
STATUS_TOPIC = backend.NAS_TOPIC
NOW = 1796123000


@pytest.fixture
def fx():
    return json.loads(NAS_FIXTURE.read_text(encoding="utf-8"))


def _sysfs(tmp_path, dev="sda", vendor="WD      \n", model="Elements 2620   \n"):
    root = tmp_path / "sys_block"
    d = root / dev / "device"
    d.mkdir(parents=True, exist_ok=True)
    (d / "vendor").write_text(vendor, encoding="utf-8")
    (d / "model").write_text(model, encoding="utf-8")
    return root


def _cfg():
    return nas.Config(
        broker="127.0.0.1",
        mqtt_username="nas-publisher",
        mqtt_password="nas-secret-value-1234",
        mount_point="/mnt/fixture-nas",
        expected_vendor="WD",
        expected_model="Elements 2620",
        smart_type="sat",
        mount_poll_seconds=60,
        cap_poll_seconds=900,
        smart_poll_seconds=1800,
        warn_pct=85,
        crit_pct=95,
        clear_pct=80,
        notify_cooldown_seconds=3600,
    )


def test_smartctl_exit_code_disambiguation(fx):
    assert nas.parse_smartctl(0, fx["smart_passed"]) == ("active", "passed", "ok")
    assert nas.parse_smartctl(3, fx["smart_standby"]) == ("standby", "unknown", "standby")
    assert nas.parse_smartctl(5, fx["smart_unsupported_power"]) == ("unknown", "unavailable", "power_mode_unsupported")
    assert nas.parse_smartctl(2, fx["smart_perm_denied"]) == ("unknown", "unavailable", "permission_denied")
    assert nas.parse_smartctl(2, fx["smart_disconnected"]) == ("unavailable", "unavailable", "disconnected")
    assert nas.parse_smartctl(1, fx["smart_unknown_bridge"]) == ("unknown", "unavailable", "unsupported_bridge")
    assert nas.parse_smartctl(4, "Some random ATA command error") == ("unknown", "unavailable", "probe_error")
    assert nas.parse_smartctl(8, fx["smart_failed"]) == ("active", "failed", "smart_error")


def test_active_healthy_disk_identity_and_payload_budget(tmp_path, fx):
    cfg = _cfg()
    sysfs = _sysfs(tmp_path, dev="sdb")
    calls = []

    def runner(cmd, **_):
        calls.append(cmd)
        if cmd[0] == "smartctl":
            assert "-n" in cmd and "standby,3,5" in cmd and "/dev/sdb" in cmd
            return type("R", (), {"returncode": 0, "stdout": fx["smart_passed"], "stderr": ""})()
        return type("R", (), {"returncode": 0, "stdout": fx["df_healthy"], "stderr": ""})()

    mounted, disk_ok, power, smart_res, smart_ts, cap, cap_ts = nas.probe_system(
        cfg, runner=runner, mounts_reader=lambda: fx["proc_mounts_sdb1"], sysfs_root=sysfs, now=NOW,
    )
    assert [c[0] for c in calls] == ["smartctl", "df"]
    assert mounted is True and disk_ok is True and power == "active" and smart_res == "passed"
    assert smart_ts == NOW and cap_ts == NOW and cap == (42, 1063, 1832)

    tracker = nas.NasTracker()
    status, events, notes = tracker.process_sample(
        mounted=mounted, disk_ok=disk_ok, power=power, smart_result=smart_res,
        smart_ts=smart_ts, capacity=cap, cap_ts=cap_ts, now=NOW,
    )
    assert events == [] and notes == []
    assert status["disk_ok"] is True and status["last_smart_ts"] == NOW and status["last_cap_ts"] == NOW
    wire = json.dumps(status, separators=(",", ":")).encode("utf-8")
    assert len(wire) <= nas.MAX_PAYLOAD
    assert nas.validate_status(wire, NOW) == status


def test_disk_identity_mismatch_skips_smartctl_and_df(tmp_path, fx):
    cfg = _cfg()
    sysfs = _sysfs(tmp_path, dev="sda", vendor="OTHER", model="Wrong Drive")
    calls = []

    def runner(cmd, **_):
        calls.append(cmd[0])
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    mounted, disk_ok, power, smart_res, smart_ts, cap, cap_ts = nas.probe_system(
        cfg, runner=runner, mounts_reader=lambda: fx["proc_mounts_mounted"], sysfs_root=sysfs, now=NOW,
    )
    assert calls == []
    assert mounted is True and disk_ok is False and cap is None

    tracker = nas.NasTracker()
    status, events, notes = tracker.process_sample(
        mounted=mounted, disk_ok=disk_ok, power=power, smart_result=smart_res,
        smart_ts=smart_ts, capacity=cap, cap_ts=cap_ts, now=NOW,
    )
    assert status["disk_ok"] is False
    assert len(events) == 1 and events[0]["event"] == "disk_mismatch"
    assert len(notes) == 1 and notes[0]["urgent"] is False and notes[0]["title"] == "NAS disk mismatch"


def test_standby_preserves_cached_timestamps_and_never_runs_df(tmp_path, fx):
    cfg = _cfg()
    sysfs = _sysfs(tmp_path, dev="sda")
    tracker = nas.NasTracker()
    tracker.process_sample(
        mounted=True, disk_ok=True, power="active", smart_result="passed",
        smart_ts=NOW, capacity=(42, 1063, 1832), cap_ts=NOW, now=NOW,
    )

    calls = []

    def standby_runner(cmd, **_):
        calls.append(cmd[0])
        return type("R", (), {"returncode": 3, "stdout": fx["smart_standby"], "stderr": ""})()

    mounted, disk_ok, power, smart_res, smart_ts, cap, cap_ts = nas.probe_system(
        cfg, runner=standby_runner, mounts_reader=lambda: fx["proc_mounts_mounted"], sysfs_root=sysfs, now=NOW + 1800,
    )
    assert calls == ["smartctl"]  # df MUST NOT be called when disk is in standby
    assert mounted is True and disk_ok is True and power == "standby" and cap is None

    status, events, notes = tracker.process_sample(
        mounted=mounted, disk_ok=disk_ok, power=power, smart_result=smart_res,
        smart_ts=smart_ts, capacity=cap, cap_ts=cap_ts, now=NOW + 1800,
    )
    assert events == [] and notes == []
    assert status["power"] == "standby" and status["smart"] == "passed"
    assert status["last_smart_ts"] == NOW and status["last_cap_ts"] == NOW  # Cached timestamps NOT faked as fresh
    assert status["used_pct"] == 42 and status["avail_gb"] == 1063 and status["total_gb"] == 1832
    assert nas.validate_status(status, NOW + 1800) == status


def test_unmounted_and_recovery_events(fx):
    tracker = nas.NasTracker(notify_cooldown_seconds=0)
    assert nas.parse_proc_mounts_device(fx["proc_mounts_unmounted"], "/mnt/fixture-nas") is None

    status, events, notes = tracker.process_sample(
        mounted=False, disk_ok=False, power="unavailable", smart_result="unavailable", now=NOW,
    )
    assert status["mounted"] is False and status["used_pct"] is None and status["last_cap_ts"] is None
    assert len(events) == 1 and events[0]["event"] == "unmounted" and events[0]["reason"] == "mount_missing"
    assert len(notes) == 1 and notes[0]["urgent"] is False and notes[0]["title"] == "NAS unmounted"
    assert nas.validate_event(events[0], NOW) == events[0]
    assert nas.validate_notification(notes[0], NOW) == notes[0]

    # Duplicate unmounted poll within dedup TTL emits nothing
    _, events_dup, notes_dup = tracker.process_sample(
        mounted=False, disk_ok=False, power="unavailable", smart_result="unavailable", now=NOW + 60,
    )
    assert events_dup == [] and notes_dup == []

    # Recovery
    status_rec, events_rec, notes_rec = tracker.process_sample(
        mounted=True, disk_ok=True, power="active", smart_result="passed",
        smart_ts=NOW + 120, capacity=(42, 1063, 1832), cap_ts=NOW + 120, now=NOW + 120,
    )
    assert status_rec["last_event"] == "recovered"
    assert len(events_rec) == 1 and events_rec[0]["event"] == "recovered"
    assert len(notes_rec) == 1 and notes_rec[0]["urgent"] is False


def test_smart_failure_and_warn_crit_capacity_hysteresis(fx):
    power, smart_res, _ = nas.parse_smartctl(8, fx["smart_failed"])
    assert power == "active" and smart_res == "failed"

    tracker = nas.NasTracker(warn_pct=85, crit_pct=95, clear_pct=80, notify_cooldown_seconds=3600)
    status_f, ev_f, note_f = tracker.process_sample(
        mounted=True, disk_ok=True, power=power, smart_result=smart_res,
        smart_ts=NOW, capacity=(42, 1063, 1832), cap_ts=NOW, now=NOW,
    )
    assert status_f["smart"] == "failed"
    assert ev_f[0]["event"] == "smart_failed" and ev_f[0]["reason"] == "smart_error"
    assert note_f[0]["urgent"] is False and note_f[0]["title"] == "NAS disk fault"

    # Recover first, then test 85% warn -> 95% crit -> 83% hold -> 78% clear
    tracker.process_sample(
        mounted=True, disk_ok=True, power="active", smart_result="passed",
        smart_ts=NOW + 100, capacity=(42, 1063, 1832), cap_ts=NOW + 100, now=NOW + 100,
    )
    cap_warn = nas.parse_df_pk(fx["df_warn"], "/mnt/fixture-nas")
    cap_crit = nas.parse_df_pk(fx["df_crit"], "/mnt/fixture-nas")
    cap_hold = nas.parse_df_pk(fx["df_hysteresis_hold"], "/mnt/fixture-nas")
    cap_clear = nas.parse_df_pk(fx["df_hysteresis_clear"], "/mnt/fixture-nas")
    assert cap_warn[0] == 87 and cap_crit[0] == 96

    _, ev_w, note_w = tracker.process_sample(
        mounted=True, disk_ok=True, power="active", smart_result="passed",
        smart_ts=NOW + 200, capacity=cap_warn, cap_ts=NOW + 200, now=NOW + 200,
    )
    assert len(ev_w) == 1 and ev_w[0]["event"] == "capacity_warn"
    assert len(note_w) == 1 and note_w[0]["urgent"] is False and "87%" in note_w[0]["text"]

    # Escalate >= 95% emits capacity_crit
    _, ev_c, note_c = tracker.process_sample(
        mounted=True, disk_ok=True, power="active", smart_result="passed",
        smart_ts=NOW + 3900, capacity=cap_crit, cap_ts=NOW + 3900, now=NOW + 3900,
    )
    assert len(ev_c) == 1 and ev_c[0]["event"] == "capacity_crit"
    assert len(note_c) == 1 and note_c[0]["title"] == "NAS storage critical"

    # 83% holds hysteresis without clearing
    _, ev_h, _ = tracker.process_sample(
        mounted=True, disk_ok=True, power="active", smart_result="passed",
        smart_ts=NOW + 7500, capacity=cap_hold, cap_ts=NOW + 7500, now=NOW + 7500,
    )
    assert ev_h == [] and tracker.cap_level == 2

    # 78% (< 80%) clears hysteresis
    tracker.process_sample(
        mounted=True, disk_ok=True, power="active", smart_result="passed",
        smart_ts=NOW + 11100, capacity=cap_clear, cap_ts=NOW + 11100, now=NOW + 11100,
    )
    assert tracker.cap_level == 0


def test_dashboard_backend_nas_validation_staleness_and_subscription(monkeypatch):
    now = [1796123000]
    overview = backend.Overview(lambda: now[0])
    overview.connected(True)

    valid = {
        "v": 1, "ts": now[0] - 30, "src": "nas", "mounted": True, "disk_ok": True,
        "power": "standby", "smart": "passed", "used_pct": 42, "avail_gb": 1063, "total_gb": 1832,
        "last_smart_ts": now[0] - 1800, "last_cap_ts": now[0] - 900,
        "last_event": None, "last_event_ts": None,
    }
    assert overview.ingest(STATUS_TOPIC, json.dumps(valid).encode("utf-8"), expiry=180)
    assert overview.read()["nas"]["state"] == "fresh"

    for bad in (
        b" " * 513,
        json.dumps(dict(valid, ts=now[0] + 5)).encode(),
        json.dumps(dict(valid, ts=now[0] - 180)).encode(),
        json.dumps(dict(valid, src="other")).encode(),
        json.dumps(dict(valid, power="sleeping")).encode(),
        json.dumps(dict(valid, smart="ok")).encode(),
        json.dumps(dict(valid, mounted=False, disk_ok=True)).encode(),
        json.dumps(dict(valid, mounted=False, disk_ok=False)).encode(),  # non-null cap/ts when unmounted
        json.dumps(dict(valid, last_cap_ts=None)).encode(),  # cap values without last_cap_ts
        json.dumps(dict(valid, avail_gb=2000)).encode(),
        json.dumps(dict(valid, used_pct=101)).encode(),
        json.dumps(dict(valid, last_event="recovered", last_event_ts=None)).encode(),
    ):
        assert not overview.ingest(STATUS_TOPIC, bad)
    assert overview.read()["nas"]["data"]["used_pct"] == 42

    now[0] += 180
    assert overview.read()["nas"]["state"] == "stale"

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


def test_v037_firmware_contracts_accept_all_nas_notifications(tmp_path):
    json_dirs = list((ROOT / ".esphome/build").glob("*/managed_components/bblanchon__arduinojson/src"))
    if not json_dirs:
        pytest.skip("build the opt-in profile to materialize pinned ArduinoJson headers")
    cxx = shutil.which("g++") or shutil.which("clang++")
    if not cxx:
        pytest.skip("no host C++ compiler")

    tracker = nas.NasTracker(warn_pct=85, crit_pct=95, clear_pct=80, notify_cooldown_seconds=0)
    _, _, n_unmount = tracker.process_sample(
        mounted=False, disk_ok=False, power="unavailable", smart_result="unavailable", now=NOW,
    )
    _, _, n_mismatch = tracker.process_sample(
        mounted=True, disk_ok=False, power="unknown", smart_result="unavailable", now=NOW + 5,
    )
    _, _, n_rec = tracker.process_sample(
        mounted=True, disk_ok=True, power="active", smart_result="passed",
        smart_ts=NOW + 10, capacity=(42, 1063, 1832), cap_ts=NOW + 10, now=NOW + 10,
    )
    _, _, n_smart = tracker.process_sample(
        mounted=True, disk_ok=True, power="active", smart_result="failed",
        smart_ts=NOW + 20, capacity=(42, 1063, 1832), cap_ts=NOW + 20, now=NOW + 20,
    )
    tracker.process_sample(
        mounted=True, disk_ok=True, power="active", smart_result="passed",
        smart_ts=NOW + 30, capacity=(42, 1063, 1832), cap_ts=NOW + 30, now=NOW + 30,
    )
    _, _, n_warn = tracker.process_sample(
        mounted=True, disk_ok=True, power="active", smart_result="passed",
        smart_ts=NOW + 40, capacity=(87, 238, 1832), cap_ts=NOW + 40, now=NOW + 40,
    )
    _, _, n_crit = tracker.process_sample(
        mounted=True, disk_ok=True, power="active", smart_result="passed",
        smart_ts=NOW + 50, capacity=(96, 73, 1832), cap_ts=NOW + 50, now=NOW + 50,
    )

    notes = [n[0] for n in (n_unmount, n_mismatch, n_rec, n_smart, n_warn, n_crit)]
    assert all(note["urgent"] is False for note in notes)
    cpp = tmp_path / "check_nas_notify.cpp"
    exe = tmp_path / "check_nas_notify.exe"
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


def test_openwrt_nas_scripts_privilege_separation_and_limits():
    uc = (ROOT / "integrations" / "nas" / "cgdn1-nas.uc").read_text(encoding="utf-8")
    sh = (ROOT / "integrations" / "nas" / "cgdn1-nas.sh").read_text(encoding="utf-8")
    smart_sh = (ROOT / "integrations" / "nas" / "cgdn1-nas-smart.sh").read_text(encoding="utf-8")
    init = (ROOT / "integrations" / "nas" / "cgdn1-nas.init").read_text(encoding="utf-8")
    collect_uc = (ROOT / "integrations" / "dashboard" / "router" / "collect.uc").read_text(encoding="utf-8")

    assert "-n standby,3,5" in smart_sh
    assert "mosquitto_pub" not in smart_sh and "df " not in smart_sh
    assert "smartctl" not in uc
    assert "probe.power == 'active'" in uc
    assert "user cgdn1-nas" in init and "smart_probe" in init
    assert "/proc/mounts" in sh and "/proc/mounts" in init and "/proc/mounts" in smart_sh
    assert "'home/infra/nas/status'" in collect_uc
    assert (ROOT / "integrations" / "dashboard" / "preview.js").stat().st_size < 65536
