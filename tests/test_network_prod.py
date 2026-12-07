"""Production ucode tests for V0.4.4 4-router/network monitoring."""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
SHIM = ROOT / "tests" / "fixtures" / "ucode-shim.cjs"
UC_PATH = ROOT / "integrations" / "network" / "cgdn1-net.uc"
NET_FIXTURE = ROOT / "tests" / "fixtures" / "network-status.json"
ROUTERS_FIXTURE = ROOT / "tests" / "fixtures" / "routers-status.json"
NOW = 1796016600
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


def _valid_net_event(obj: dict, now: int) -> bool:
    if set(obj.keys()) != {"v", "ts", "id", "src", "cat", "event", "target", "reason"}:
        return False
    if obj["v"] != 1 or obj["src"] != "net" or not (1704067200 <= obj["ts"] <= now and now - obj["ts"] < 300):
        return False
    if not isinstance(obj["id"], str) or not ID_RE.fullmatch(obj["id"]):
        return False
    if obj["cat"] not in ("routers", "internet", "dns", "tailscale", "restart", "services"):
        return False
    if obj["event"] not in ("down", "recovered", "restarted", "degraded"):
        return False
    if not isinstance(obj["target"], str) or not re.fullmatch(r"[a-z0-9_.-]{1,24}", obj["target"]):
        return False
    if not isinstance(obj["reason"], str) or not re.fullmatch(r"[a-z0-9_.-]{1,32}", obj["reason"]):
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


def test_fixtures_are_valid_and_within_payload_limit():
    from integrations.dashboard import backend
    fx_net = json.loads(NET_FIXTURE.read_text(encoding="utf-8"))
    fx_rtr = json.loads(ROUTERS_FIXTURE.read_text(encoding="utf-8"))
    ov_net = backend.Overview(lambda: fx_net["now"])
    ov_net.connected(True)
    net_wire = json.dumps(fx_net["network_status"], separators=(",", ":")).encode("utf-8")
    assert len(net_wire) <= 512
    assert ov_net.ingest(backend.NETWORK_TOPIC, net_wire, expiry=600)

    ov_rtr = backend.Overview(lambda: fx_rtr["now"])
    ov_rtr.connected(True)
    rtr_wire = json.dumps(fx_rtr["routers_status"], separators=(",", ":")).encode("utf-8")
    assert len(rtr_wire) <= 512
    assert ov_rtr.ingest(backend.ROUTERS_TOPIC, rtr_wire, expiry=600)


def test_proc_parsers_and_traffic_rate_calculation():
    res = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const { now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const proc = {
  "/proc/meminfo": "MemTotal:         450560 kB\\nMemAvailable:     225280 kB\\n",
  "/proc/loadavg": "0.42 0.31 0.25 1/90 1234\\n",
  "/proc/uptime": "43210.95 81000.12\\n",
  "/proc/net/dev": "Inter-|\\n br-lan: 102400 100 0 0 0 0 0 0 20480 50\\n",
};
const m = require(shim).load(uc, { readfile: p => proc[p] ?? null });
const ram = m.read_ram(), load = m.read_load_1m(), up = m.read_uptime_s(), nd = m.read_net_bytes("br-lan");
const cfg = {
  routers: [{}, {}, {}, {}], iface: "br-lan", tz_offset_s: 19800, maint_start_min: 238, maint_end_min: 248,
  fail_threshold: 3, notify_cooldown_seconds: 900, restart_hold_s: 1800,
  notify_categories: ["routers", "internet", "dns", "tailscale", "restart", "services"],
};
const base = { up_s: 43210, load: 0.35, ram_pct: 52, ram_mb: 218, temp_c: 60, gw_ok: true, inet_ok: true, dns_ok: true,
               svc_down: 0, ts_state: "running", ts_online: true, mqtt_ok: true, routers: [[true,1],[true,2],[true,0],[true,2]] };
const st = m.default_state();
const n1 = m.evaluate_sample(st, cfg, { ...base, now, rx_b: 1024000, tx_b: 512000 }).net_msg;
const n2 = m.evaluate_sample(st, cfg, { ...base, now: now + 60, rx_b: 1638400, tx_b: 819200 }).net_msg;
const n3 = m.evaluate_sample(st, cfg, { ...base, now: now + 120, rx_b: 100, tx_b: 50 }).net_msg;
console.log(JSON.stringify({ ram, load, up, nd, n1, n2, n3 }));
""",
        {"now": NOW},
    )
    assert res["ram"] == [50, 220]
    assert res["load"] == 0.42
    assert res["up"] == 43210
    assert res["nd"] == [102400, 20480]
    assert res["n1"]["rx_kbs"] is None and res["n1"]["tx_kbs"] is None
    assert res["n2"]["rx_kbs"] == 10.0 and res["n2"]["tx_kbs"] == 5.0
    assert res["n3"]["rx_kbs"] is None and res["n3"]["tx_kbs"] is None


_NET_CFG_JS = """
const cfg = {
  routers: [{}, {}, {}, {}], iface: "br-lan", tz_offset_s: 19800, maint_start_min: 238, maint_end_min: 248,
  fail_threshold: 3, notify_cooldown_seconds: 900, restart_hold_s: 1800,
  notify_categories: ["routers", "internet", "dns", "tailscale", "restart", "services"],
};
const base = { up_s: 43210, load: 0.35, ram_pct: 52, ram_mb: 218, temp_c: 60, rx_b: 1000, tx_b: 500,
               gw_ok: true, inet_ok: true, dns_ok: true, svc_down: 0, ts_state: "running", ts_online: true, mqtt_ok: true,
               routers: [[true,1],[true,2],[true,0],[true,2]] };
"""


def test_consecutive_failure_debounce_recovery_and_cooldown():
    res = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const { now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const m = require(shim).load(uc);
""" + _NET_CFG_JS + """
const r2down = [[true,1],[false,null],[true,0],[true,2]];
const st = m.default_state();
const o0 = m.evaluate_sample(st, cfg, { ...base, now });
const o1 = m.evaluate_sample(st, cfg, { ...base, now: now + 60, routers: r2down });
const o2 = m.evaluate_sample(st, cfg, { ...base, now: now + 120, routers: r2down });
const o3 = m.evaluate_sample(st, cfg, { ...base, now: now + 180, routers: r2down });
const o4 = m.evaluate_sample(st, cfg, { ...base, now: now + 240, routers: r2down });
const o5 = m.evaluate_sample(st, cfg, { ...base, now: now + 300 });
console.log(JSON.stringify({ o0, o1, o2, o3, o4, o5 }));
""",
        {"now": NOW},
    )
    assert res["o0"]["routers_msg"]["online"] == 4 and res["o0"]["routers_msg"]["r2"] == "ok" and res["o0"]["events"] == [] and res["o0"]["notifications"] == []
    assert res["o1"]["routers_msg"]["r2"] == "ok" and res["o1"]["routers_msg"]["r2_f"] == 1 and res["o1"]["events"] == [] and res["o1"]["notifications"] == []
    assert res["o2"]["routers_msg"]["r2"] == "ok" and res["o2"]["routers_msg"]["r2_f"] == 2 and res["o2"]["events"] == [] and res["o2"]["notifications"] == []
    assert res["o3"]["routers_msg"]["r2"] == "down" and res["o3"]["routers_msg"]["r2_f"] == 3 and res["o3"]["routers_msg"]["online"] == 3 and res["o3"]["routers_msg"]["err"] == "partial"
    assert len(res["o3"]["events"]) == 1 and res["o3"]["events"][0]["event"] == "down" and res["o3"]["events"][0]["target"] == "r2"
    assert len(res["o3"]["notifications"]) == 1 and res["o3"]["notifications"][0]["urgent"] is False
    assert _valid_net_event(res["o3"]["events"][0], NOW + 180)
    assert _valid_notification(res["o3"]["notifications"][0], NOW + 180)
    assert res["o4"]["routers_msg"]["r2"] == "down" and res["o4"]["events"] == [] and res["o4"]["notifications"] == []
    assert res["o5"]["routers_msg"]["r2"] == "ok" and res["o5"]["routers_msg"]["r2_f"] == 0 and res["o5"]["routers_msg"]["online"] == 4
    assert len(res["o5"]["events"]) == 1 and res["o5"]["events"][0]["event"] == "recovered"
    assert res["o5"]["notifications"] == []


def test_maintenance_window_and_unexpected_restart_detection():
    res = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const m = require(shim).load(uc);
""" + _NET_CFG_JS + """
const maint_now = 1796077920;
const in_m = m.in_maint(maint_now, 19800, 238, 248);
const outside = maint_now + 7200;
const out_m = m.in_maint(outside, 19800, 238, 248);
const st = m.default_state();
const cfg2 = { ...cfg, fail_threshold: 1, notify_cooldown_seconds: 0 };
m.evaluate_sample(st, cfg2, { ...base, now: maint_now - 600, up_s: 50000 });
const om = m.evaluate_sample(st, cfg2, { ...base, now: maint_now, gw_ok: false, inet_ok: false, dns_ok: false, up_s: 45,
                                         routers: [[false,null],[false,null],[true,0],[false,null]] });
m.evaluate_sample(st, cfg2, { ...base, now: outside - 60, up_s: 7140 });
const ou = m.evaluate_sample(st, cfg2, { ...base, now: outside, up_s: 60 });
const ofresh = m.evaluate_sample(m.default_state(), cfg2, { ...base, now: outside + 10, up_s: 90 });
console.log(JSON.stringify({ in_m, out_m, om, ou, ofresh }));
""",
    )
    assert res["in_m"] is True
    assert res["out_m"] is False
    assert res["om"]["net_msg"]["maint"] is True and res["om"]["net_msg"]["restarted"] is False and res["om"]["net_msg"]["gw"] == "maint"
    assert res["om"]["routers_msg"]["r1"] == "maint" and res["om"]["events"] == [] and res["om"]["notifications"] == []
    assert res["ou"]["net_msg"]["restarted"] is True and len(res["ou"]["events"]) == 1 and res["ou"]["events"][0]["cat"] == "restart"
    assert len(res["ou"]["notifications"]) == 1 and res["ou"]["notifications"][0]["urgent"] is False
    assert res["ofresh"]["net_msg"]["restarted"] is True and len(res["ofresh"]["events"]) == 1 and len(res["ofresh"]["notifications"]) == 1


def test_category_filter_blocks_disabled_notifications_only():
    res = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const { now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const m = require(shim).load(uc);
""" + _NET_CFG_JS + """
const st = m.default_state();
const cfg3 = { ...cfg, fail_threshold: 1, notify_categories: ["routers"] };
m.evaluate_sample(st, cfg3, { ...base, now });
const ocat = m.evaluate_sample(st, cfg3, { ...base, now: now + 60, dns_ok: false });
console.log(JSON.stringify(ocat));
""",
        {"now": NOW},
    )
    assert len(res["events"]) == 1 and res["events"][0]["cat"] == "dns"
    assert res["notifications"] == []


def test_firmware_contracts_accept_network_notifications(tmp_path):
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
const cfg = {
  routers: [{}, {}, {}, {}], iface: "br-lan", tz_offset_s: 19800, maint_start_min: 238, maint_end_min: 248,
  fail_threshold: 1, notify_cooldown_seconds: 0, restart_hold_s: 1800,
  notify_categories: ["routers", "internet", "dns", "tailscale", "restart", "services"],
};
const base = { up_s: 43210, load: 0.35, ram_pct: 52, ram_mb: 218, temp_c: 60, rx_b: 1000, tx_b: 500,
               gw_ok: true, inet_ok: true, dns_ok: true, svc_down: 0, ts_state: "running", ts_online: true, mqtt_ok: true,
               routers: [[true,1],[true,2],[true,0],[true,2]] };
const st = m.default_state();
m.evaluate_sample(st, cfg, { ...base, now });
const out = m.evaluate_sample(st, cfg, { ...base, now: now + 60, dns_ok: false, routers: [[true,1],[false,null],[true,0],[true,2]] });
console.log(JSON.stringify(out.notifications));
""",
        {"now": NOW},
    )
    assert len(notes) == 2 and all(n["urgent"] is False for n in notes)
    cpp = tmp_path / "check_net_notify.cpp"
    exe = tmp_path / "check_net_notify.exe"
    checks = "\n".join(
        f'  {{ JsonDocument d; Notification n; auto r = object(R"({json.dumps(note, separators=(",", ":"))})", d); '
        f'assert(r && notification(r, {note["ts"] + 2}, n) && recent_ids().admit(n, {note["ts"] + 2})); }}'
        for note in notes
    )
    cpp.write_text(f'#include <cassert>\n#include "contracts.h"\nusing namespace cgdn1_mqtt;\nint main() {{\n{checks}\n  return 0;\n}}\n', encoding="utf-8")
    subprocess.run([cxx, "-std=c++17", "-O2", "-o", str(exe), str(cpp), f"-I{ROOT / 'components/cgdn1_mqtt'}", f"-I{json_dirs[0]}"], check=True)
    subprocess.run([str(exe)], check=True)


def test_openwrt_network_scripts_privacy_and_user_isolation():
    uc = UC_PATH.read_text(encoding="utf-8")
    sh = (ROOT / "integrations/network/cgdn1-net.sh").read_text(encoding="utf-8")
    init = (ROOT / "integrations/network/cgdn1-net.init").read_text(encoding="utf-8")
    assert "/root/.ssh" not in uc and "/root/.ssh" not in sh and "/root/.ssh" not in init
    assert "/mnt/media" not in uc and "/mnt/media" not in sh
    assert "user cgdn1-net" in init
    assert "speedtest" not in uc.lower()
    assert "sleep(cfg.poll_seconds * 1000)" in uc
    for rel in (
        "integrations/transmission/cgdn1-transmission.uc",
        "integrations/nas/cgdn1-nas.uc",
        "integrations/backup/cgdn1-backup.uc",
        "integrations/network/cgdn1-net.uc",
    ):
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert "sleep(poll_seconds);" not in src
        assert "sleep(mount_poll);" not in src
        assert "sleep(cfg.poll_seconds);" not in src
        assert "sleep(1);" not in src and "sleep(2);" not in src
