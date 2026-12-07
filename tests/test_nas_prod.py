"""Production ucode and shell tests for V0.4.2 standby-preserving NAS monitoring."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess

import paho.mqtt.client as mqtt
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.reasoncodes import ReasonCodes
import pytest

from integrations.dashboard import backend

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
SH = shutil.which("sh")
SHIM = ROOT / "tests" / "fixtures" / "ucode-shim.cjs"
UC_PATH = ROOT / "integrations" / "nas" / "cgdn1-nas.uc"
SMART_SH = ROOT / "integrations" / "nas" / "cgdn1-nas-smart.sh"
NAS_FIXTURE = ROOT / "tests" / "fixtures" / "nas-storage.json"
STATUS_TOPIC = backend.NAS_TOPIC
NOW = 1796123000
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
NAS_REASONS = {
    "unmounted": "mount_missing", "disk_mismatch": "identity_mismatch", "smart_failed": "smart_error",
    "capacity_warn": "above_warn_threshold", "capacity_crit": "above_crit_threshold", "recovered": "ok",
}


def _valid_nas_event(obj: dict, now: int) -> bool:
    if set(obj.keys()) != {"v", "ts", "id", "src", "event", "count", "reason"}:
        return False
    if obj["v"] != 1 or obj["src"] != "nas" or not (1704067200 <= obj["ts"] <= now and now - obj["ts"] < 300):
        return False
    if not isinstance(obj["id"], str) or not ID_RE.fullmatch(obj["id"]):
        return False
    ev = obj["event"]
    if ev not in NAS_REASONS or not (type(obj["count"]) is int and 1 <= obj["count"] <= 999) or obj["reason"] != NAS_REASONS[ev]:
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
    return json.loads(NAS_FIXTURE.read_text(encoding="utf-8"))


def _run_smart_sh(tmp_path: Path, mounts_text: str, *, vendor="ACME    \n", model="Fixture Disk   \n",
                  dev="sda", smart_rc=0, smart_out=""):
    if not SH or not NODE:
        pytest.skip("sh and node are required for cgdn1-nas-smart.sh tests")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    sys_block = tmp_path / "sys_block"
    dev_dir = sys_block / dev / "device"
    dev_dir.mkdir(parents=True, exist_ok=True)
    (dev_dir / "vendor").write_text(vendor, encoding="utf-8")
    (dev_dir / "model").write_text(model, encoding="utf-8")

    mounts = tmp_path / "mounts"
    mounts.write_text("tmpfs /tmp tmpfs rw 0 0\n" + mounts_text, encoding="utf-8", newline="\n")
    cfg = tmp_path / "nas.json"
    cfg.write_text(json.dumps({
        "enabled": True,
        "mount_point": "/mnt/fixture-nas", "expected_vendor": "ACME",
        "expected_model": "Fixture Disk", "smart_type": "sat", "smart_poll_seconds": 1800,
    }), encoding="utf-8", newline="\n")
    out_dir = tmp_path / "out"
    calls_log = tmp_path / "smartctl.calls"
    node_posix = Path(NODE).as_posix()

    jf = bin_dir / "jsonfilter"
    jf.write_text(
        f'#!/bin/sh\n"{node_posix}" -e \'const fs=require("fs");const a=process.argv.slice(1);'
        'const f=a[a.indexOf("-i")+1],e=a[a.indexOf("-e")+1].replace(/^@\\./,"");'
        'const v=JSON.parse(fs.readFileSync(f,"utf8"))[e];if(v===undefined)process.exit(1);process.stdout.write(String(v));\' -- "$@"\n',
        encoding="utf-8",
        newline="\n",
    )
    sc_out = tmp_path / "smart_out.txt"
    sc_out.write_text(smart_out, encoding="utf-8", newline="\n")
    sc = bin_dir / "smartctl"
    sc.write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{calls_log.as_posix()}"\ncat "{sc_out.as_posix()}"\nexit {smart_rc}\n',
        encoding="utf-8",
        newline="\n",
    )
    for p in (jf, sc):
        p.chmod(p.stat().st_mode | stat.S_IXUSR)

    env = os.environ.copy()
    env.update({
        "CFG": cfg.as_posix(),
        "OUT_DIR": out_dir.as_posix(),
        "PROC_MOUNTS": mounts.as_posix(),
        "SYS_BLOCK": sys_block.as_posix(),
        "CGDN1_SKIP_CHOWN": "1",
        "MSYS2_ARG_CONV_EXCL": "*",
    })
    src = SMART_SH.read_bytes().replace(b"\r\n", b"\n")
    script_copy = tmp_path / "cgdn1-nas-smart.sh"
    script_copy.write_bytes(src)
    runner_cmd = (
        f'BIN_DIR="{bin_dir.as_posix()}"; '
        'if command -v cygpath >/dev/null 2>&1; then BIN_DIR=$(cygpath -u "$BIN_DIR"); fi; '
        f'PATH="$BIN_DIR:$PATH" sh "{script_copy.as_posix()}" --once'
    )
    res = subprocess.run([SH, "-c", runner_cmd], env=env, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    probe = json.loads((out_dir / "probe.json").read_text(encoding="utf-8"))
    calls = calls_log.read_text(encoding="utf-8").splitlines() if calls_log.exists() else []
    return probe, calls


@pytest.mark.parametrize("rc,key,expected", [
    (0, "smart_passed", ("active", "passed", "ok")),
    (3, "smart_standby", ("standby", "unknown", "standby")),
    (5, "smart_unsupported_power", ("unknown", "unavailable", "power_mode_unsupported")),
    (2, "smart_perm_denied", ("unknown", "unavailable", "permission_denied")),
    (2, "smart_disconnected", ("unavailable", "unavailable", "disconnected")),
    (1, "smart_unknown_bridge", ("unknown", "unavailable", "unsupported_bridge")),
    (4, None, ("unknown", "unavailable", "probe_error")),
    (8, "smart_failed", ("active", "failed", "smart_error")),
])
def test_smartctl_exit_code_disambiguation(tmp_path, fx, rc, key, expected):
    out = fx[key] if key else "Some random ATA command error"
    probe, calls = _run_smart_sh(tmp_path, fx["proc_mounts_mounted"], smart_rc=rc, smart_out=out)
    assert (probe["power"], probe["smart"], probe["detail"]) == expected
    assert calls and "-n standby,3,5" in calls[0]


def test_active_healthy_disk_identity_and_payload_budget(tmp_path, fx):
    probe, smart_calls = _run_smart_sh(tmp_path, fx["proc_mounts_sdb1"], dev="sdb", smart_rc=0, smart_out=fx["smart_passed"])
    assert smart_calls and "-n standby,3,5" in smart_calls[0] and "/dev/sdb" in smart_calls[0]
    assert probe["disk_ok"] is True and probe["power"] == "active" and probe["smart"] == "passed"

    res = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const { fx, now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const df_calls = [];
const files = {
  "/proc/mounts": fx.proc_mounts_sdb1,
  "/sys/block/sdb/device/vendor": "ACME    \\n",
  "/sys/block/sdb/device/model": "Fixture Disk   \\n",
};
const m = require(shim).load(uc, {
  readfile: p => files[p] ?? null,
  popen: cmd => { df_calls.push(cmd); return { read: () => fx.df_healthy, close: () => 0 }; },
});
const disk = m.resolve_mounted_disk("/mnt/fixture-nas");
const ok = m.verify_identity(disk, "ACME", "Fixture Disk");
const cap = m.check_df("/mnt/fixture-nas");
const out = m.process_sample(m.default_state(), disk != null, ok, { power: "active", smart: "passed", ts: now }, cap, now, now, 85, 95, 80, 3600);
console.log(JSON.stringify({ disk, ok, cap, df_calls, out, max: m.MAX_PAYLOAD }));
""",
        {"fx": fx, "now": NOW},
    )
    assert res["df_calls"] == ["df -Pk /mnt/fixture-nas 2>/dev/null"]
    assert res["disk"] == "sdb" and res["ok"] is True
    assert res["cap"] == {"used_pct": 42, "avail_gb": 1063, "total_gb": 1832}
    st = res["out"]["status"]
    assert res["out"]["events"] == [] and res["out"]["notifications"] == []
    assert st["disk_ok"] is True and st["last_smart_ts"] == NOW and st["last_cap_ts"] == NOW
    wire = json.dumps(st, separators=(",", ":")).encode("utf-8")
    assert len(wire) <= res["max"]
    ov = backend.Overview(lambda: NOW)
    ov.connected(True)
    assert ov.ingest(STATUS_TOPIC, wire, expiry=180)


def test_disk_identity_mismatch_skips_smartctl_and_df(tmp_path, fx):
    probe, calls = _run_smart_sh(tmp_path, fx["proc_mounts_mounted"], vendor="OTHER", model="Wrong Drive")
    assert calls == [] and probe["disk_ok"] is False and probe["detail"] == "identity_mismatch"

    res = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const { fx, now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const df_calls = [];
const files = {
  "/proc/mounts": fx.proc_mounts_mounted,
  "/sys/block/sda/device/vendor": "OTHER\\n",
  "/sys/block/sda/device/model": "Wrong Drive\\n",
};
const m = require(shim).load(uc, {
  readfile: p => files[p] ?? null,
  popen: cmd => { df_calls.push(cmd); return { read: () => "", close: () => 0 }; },
});
const disk = m.resolve_mounted_disk("/mnt/fixture-nas");
const ok = m.verify_identity(disk, "ACME", "Fixture Disk");
const out = m.process_sample(m.default_state(), disk != null, ok, { power: "unknown", smart: "unavailable", ts: null }, null, null, now, 85, 95, 80, 3600);
console.log(JSON.stringify({ ok, df_calls, out }));
""",
        {"fx": fx, "now": NOW},
    )
    assert res["ok"] is False and res["df_calls"] == []
    assert res["out"]["status"]["disk_ok"] is False
    assert len(res["out"]["events"]) == 1 and res["out"]["events"][0]["event"] == "disk_mismatch"
    assert len(res["out"]["notifications"]) == 1 and res["out"]["notifications"][0]["urgent"] is False
    assert res["out"]["notifications"][0]["title"] == "NAS disk mismatch"


def test_standby_preserves_cached_timestamps_and_never_runs_df(tmp_path, fx):
    probe, calls = _run_smart_sh(tmp_path, fx["proc_mounts_mounted"], smart_rc=3, smart_out=fx["smart_standby"])
    assert len(calls) == 1 and probe["power"] == "standby"

    res = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const { now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const df_calls = [];
const m = require(shim).load(uc, { popen: cmd => { df_calls.push(cmd); return { read: () => "", close: () => 0 }; } });
const st = m.default_state();
m.process_sample(st, true, true, { power: "active", smart: "passed", ts: now }, { used_pct: 42, avail_gb: 1063, total_gb: 1832 }, now, now, 85, 95, 80, 3600);
const standby = m.process_sample(st, true, true, { power: "standby", smart: "unknown", ts: now + 1800 }, null, null, now + 1800, 85, 95, 80, 3600);
console.log(JSON.stringify({ df_calls, standby }));
""",
        {"now": NOW},
    )
    assert res["df_calls"] == []
    assert res["standby"]["events"] == [] and res["standby"]["notifications"] == []
    sb = res["standby"]["status"]
    assert sb["power"] == "standby" and sb["smart"] == "passed"
    assert sb["last_smart_ts"] == NOW and sb["last_cap_ts"] == NOW
    assert sb["used_pct"] == 42 and sb["avail_gb"] == 1063 and sb["total_gb"] == 1832
    ov = backend.Overview(lambda: NOW + 1800)
    ov.connected(True)
    assert ov.ingest(STATUS_TOPIC, json.dumps(sb, separators=(",", ":")).encode("utf-8"), expiry=180)


def test_unmounted_and_recovery_events(fx):
    res = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const { fx, now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const m = require(shim).load(uc, { readfile: p => p === "/proc/mounts" ? fx.proc_mounts_unmounted : null });
const unmounted_disk = m.resolve_mounted_disk("/mnt/fixture-nas");
const st = m.default_state();
const unm = m.process_sample(st, false, false, { power: "unavailable", smart: "unavailable", ts: null }, null, null, now, 85, 95, 80, 0);
const unm_dup = m.process_sample(st, false, false, { power: "unavailable", smart: "unavailable", ts: null }, null, null, now + 60, 85, 95, 80, 0);
const rec = m.process_sample(st, true, true, { power: "active", smart: "passed", ts: now + 120 }, { used_pct: 42, avail_gb: 1063, total_gb: 1832 }, now + 120, now + 120, 85, 95, 80, 0);
console.log(JSON.stringify({ unmounted_disk, unm, unm_dup, rec }));
""",
        {"fx": fx, "now": NOW},
    )
    assert res["unmounted_disk"] is None
    assert res["unm"]["status"]["mounted"] is False and res["unm"]["status"]["used_pct"] is None and res["unm"]["status"]["last_cap_ts"] is None
    assert len(res["unm"]["events"]) == 1 and res["unm"]["events"][0]["event"] == "unmounted" and res["unm"]["events"][0]["reason"] == "mount_missing"
    assert len(res["unm"]["notifications"]) == 1 and res["unm"]["notifications"][0]["urgent"] is False and res["unm"]["notifications"][0]["title"] == "NAS unmounted"
    assert _valid_nas_event(res["unm"]["events"][0], NOW)
    assert _valid_notification(res["unm"]["notifications"][0], NOW)
    assert res["unm_dup"]["events"] == [] and res["unm_dup"]["notifications"] == []
    assert res["rec"]["status"]["last_event"] == "recovered"
    assert len(res["rec"]["events"]) == 1 and res["rec"]["events"][0]["event"] == "recovered"
    assert len(res["rec"]["notifications"]) == 1 and res["rec"]["notifications"][0]["urgent"] is False


def test_smart_failure_and_warn_crit_capacity_hysteresis(tmp_path, fx):
    probe, _ = _run_smart_sh(tmp_path, fx["proc_mounts_mounted"], smart_rc=8, smart_out=fx["smart_failed"])
    assert probe["power"] == "active" and probe["smart"] == "failed"

    res = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const { fx, now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
let dfOut = fx.df_warn;
const m = require(shim).load(uc, { popen: () => ({ read: () => dfOut, close: () => 0 }) });
const st = m.default_state();
const smart_f = m.process_sample(st, true, true, { power: "active", smart: "failed", ts: now }, { used_pct: 42, avail_gb: 1063, total_gb: 1832 }, now, now, 85, 95, 80, 3600);
m.process_sample(st, true, true, { power: "active", smart: "passed", ts: now + 100 }, { used_pct: 42, avail_gb: 1063, total_gb: 1832 }, now + 100, now + 100, 85, 95, 80, 3600);
dfOut = fx.df_warn; const cap_warn = m.check_df("/mnt/fixture-nas");
dfOut = fx.df_crit; const cap_crit = m.check_df("/mnt/fixture-nas");
dfOut = fx.df_hysteresis_hold; const cap_hold = m.check_df("/mnt/fixture-nas");
dfOut = fx.df_hysteresis_clear; const cap_clear = m.check_df("/mnt/fixture-nas");
const ev_w = m.process_sample(st, true, true, { power: "active", smart: "passed", ts: now + 200 }, cap_warn, now + 200, now + 200, 85, 95, 80, 3600);
const ev_c = m.process_sample(st, true, true, { power: "active", smart: "passed", ts: now + 3900 }, cap_crit, now + 3900, now + 3900, 85, 95, 80, 3600);
const ev_h = m.process_sample(st, true, true, { power: "active", smart: "passed", ts: now + 7500 }, cap_hold, now + 7500, now + 7500, 85, 95, 80, 3600);
const lvl_hold = st.cap_level;
m.process_sample(st, true, true, { power: "active", smart: "passed", ts: now + 11100 }, cap_clear, now + 11100, now + 11100, 85, 95, 80, 3600);
const lvl_clear = st.cap_level;
console.log(JSON.stringify({ smart_f, cap_warn, cap_crit, ev_w, ev_c, ev_h, lvl_hold, lvl_clear }));
""",
        {"fx": fx, "now": NOW},
    )
    assert res["smart_f"]["status"]["smart"] == "failed"
    assert res["smart_f"]["events"][0]["event"] == "smart_failed" and res["smart_f"]["events"][0]["reason"] == "smart_error"
    assert res["smart_f"]["notifications"][0]["urgent"] is False and res["smart_f"]["notifications"][0]["title"] == "NAS disk fault"
    assert res["cap_warn"]["used_pct"] == 87 and res["cap_crit"]["used_pct"] == 96
    assert len(res["ev_w"]["events"]) == 1 and res["ev_w"]["events"][0]["event"] == "capacity_warn"
    assert len(res["ev_w"]["notifications"]) == 1 and res["ev_w"]["notifications"][0]["urgent"] is False and "87%" in res["ev_w"]["notifications"][0]["text"]
    assert len(res["ev_c"]["events"]) == 1 and res["ev_c"]["events"][0]["event"] == "capacity_crit"
    assert len(res["ev_c"]["notifications"]) == 1 and res["ev_c"]["notifications"][0]["title"] == "NAS storage critical"
    assert res["ev_h"]["events"] == [] and res["lvl_hold"] == 2
    assert res["lvl_clear"] == 0


def test_dashboard_backend_nas_validation_staleness_and_subscription(monkeypatch):
    now = [NOW]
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
        json.dumps(dict(valid, mounted=False, disk_ok=False)).encode(),
        json.dumps(dict(valid, last_cap_ts=None)).encode(),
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


def test_v037_firmware_contracts_accept_all_nas_notifications(tmp_path):
    json_dirs = list((ROOT / ".esphome/build").glob("*/managed_components/bblanchon__arduinojson/src"))
    if not json_dirs:
        pytest.skip("build the opt-in profile to materialize pinned ArduinoJson headers")
    cxx = shutil.which("g++") or shutil.which("clang++")
    if not cxx:
        pytest.skip("no host C++ compiler")

    notes = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const { now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const m = require(shim).load(uc);
const st = m.default_state();
const n1 = m.process_sample(st, false, false, { power: "unavailable", smart: "unavailable", ts: null }, null, null, now, 85, 95, 80, 0).notifications[0];
const n2 = m.process_sample(st, true, false, { power: "unknown", smart: "unavailable", ts: null }, null, null, now + 5, 85, 95, 80, 0).notifications[0];
const n3 = m.process_sample(st, true, true, { power: "active", smart: "passed", ts: now + 10 }, { used_pct: 42, avail_gb: 1063, total_gb: 1832 }, now + 10, now + 10, 85, 95, 80, 0).notifications[0];
const n4 = m.process_sample(st, true, true, { power: "active", smart: "failed", ts: now + 20 }, { used_pct: 42, avail_gb: 1063, total_gb: 1832 }, now + 20, now + 20, 85, 95, 80, 0).notifications[0];
m.process_sample(st, true, true, { power: "active", smart: "passed", ts: now + 30 }, { used_pct: 42, avail_gb: 1063, total_gb: 1832 }, now + 30, now + 30, 85, 95, 80, 0);
const n5 = m.process_sample(st, true, true, { power: "active", smart: "passed", ts: now + 40 }, { used_pct: 87, avail_gb: 238, total_gb: 1832 }, now + 40, now + 40, 85, 95, 80, 0).notifications[0];
const n6 = m.process_sample(st, true, true, { power: "active", smart: "passed", ts: now + 50 }, { used_pct: 96, avail_gb: 73, total_gb: 1832 }, now + 50, now + 50, 85, 95, 80, 0).notifications[0];
console.log(JSON.stringify([n1, n2, n3, n4, n5, n6]));
""",
        {"now": NOW},
    )
    assert all(n["urgent"] is False for n in notes)
    cpp = tmp_path / "check_nas_notify.cpp"
    exe = tmp_path / "check_nas_notify.exe"
    checks = "\n".join(
        f'  {{ JsonDocument d; Notification n; auto r = object(R"({json.dumps(note, separators=(",", ":"))})", d); '
        f'assert(r && notification(r, {note["ts"] + 2}, n) && recent_ids().admit(n, {note["ts"] + 2})); }}'
        for note in notes
    )
    cpp.write_text(f'#include <cassert>\n#include "contracts.h"\nusing namespace cgdn1_mqtt;\nint main() {{\n{checks}\n  return 0;\n}}\n', encoding="utf-8")
    subprocess.run([cxx, "-std=c++17", "-O2", "-o", str(exe), str(cpp), f"-I{ROOT / 'components/cgdn1_mqtt'}", f"-I{json_dirs[0]}"], check=True)
    subprocess.run([str(exe)], check=True)


def test_openwrt_nas_scripts_privilege_separation_and_limits():
    uc = UC_PATH.read_text(encoding="utf-8")
    sh = (ROOT / "integrations/nas/cgdn1-nas.sh").read_text(encoding="utf-8")
    smart_sh = SMART_SH.read_text(encoding="utf-8")
    init = (ROOT / "integrations/nas/cgdn1-nas.init").read_text(encoding="utf-8")
    collect_uc = (ROOT / "integrations/dashboard/router/collect.uc").read_text(encoding="utf-8")
    assert "-n standby,3,5" in smart_sh
    assert "mosquitto_pub" not in smart_sh and "df " not in smart_sh
    assert "smartctl" not in uc
    assert "probe.power == 'active'" in uc
    assert "user cgdn1-nas" in init and "smart_probe" in init
    assert "/proc/mounts" in sh and "/proc/mounts" in init and "/proc/mounts" in smart_sh
    assert "'home/infra/nas/status'" in collect_uc
    assert (ROOT / "integrations/dashboard/preview.js").stat().st_size < 65536
