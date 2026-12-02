"""Host tests for V0.4.4 4-router/network monitoring contracts and state machine."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest

from tools import cgdn1_network_publish as net


ROOT = Path(__file__).resolve().parents[1]
NET_FIXTURE = ROOT / "tests" / "fixtures" / "network-status.json"
ROUTERS_FIXTURE = ROOT / "tests" / "fixtures" / "routers-status.json"
NOW = 1796016600


def _probe(now: int, **overrides) -> net.NetworkProbe:
    base = dict(
        now=now,
        gw_ok=True,
        inet_ok=True,
        dns_ok=True,
        ts_state="running",
        ts_online=True,
        mqtt_ok=True,
        up_s=43210,
        load=0.35,
        ram_pct=52,
        ram_mb=218,
        temp_c=60,
        rx_bytes=10_000_000,
        tx_bytes=2_000_000,
        iface="br-lan",
        svc_down=0,
        routers=((True, 1), (True, 2), (True, 0), (True, 2)),
    )
    base.update(overrides)
    return net.NetworkProbe(**base)


def test_fixtures_are_valid_and_within_payload_limit():
    fx_net = json.loads(NET_FIXTURE.read_text(encoding="utf-8"))
    fx_rtr = json.loads(ROUTERS_FIXTURE.read_text(encoding="utf-8"))
    assert net.validate_network_status(fx_net["network_status"], fx_net["now"]) is not None
    assert net.validate_routers_status(fx_rtr["routers_status"], fx_rtr["now"]) is not None
    for obj in (fx_net["network_status"], fx_rtr["routers_status"]):
        wire = json.dumps(obj, separators=(",", ":")).encode("utf-8")
        assert len(wire) <= net.MAX_PAYLOAD


def test_proc_parsers_and_traffic_rate_calculation():
    avail_mb, used_pct = net.parse_meminfo("MemTotal:         450560 kB\nMemAvailable:     225280 kB\n")
    assert avail_mb == 220 and used_pct == 50
    assert net.parse_loadavg("0.42 0.31 0.25 1/90 1234\n") == 0.42
    assert net.parse_uptime("43210.95 81000.12\n") == 43210
    rx, tx = net.parse_net_dev("Inter-|\n br-lan: 102400 100 0 0 0 0 0 0 20480 50\n", "br-lan")
    assert rx == 102400 and tx == 20480

    tracker = net.NetworkTracker()
    n1, _, _, _ = tracker.evaluate(_probe(NOW, rx_bytes=1_024_000, tx_bytes=512_000))
    assert n1["rx_kbs"] is None and n1["tx_kbs"] is None
    # +60 s: +614,400 RX bytes = 10.0 KB/s, +307,200 TX bytes = 5.0 KB/s
    n2, _, _, _ = tracker.evaluate(_probe(NOW + 60, rx_bytes=1_638_400, tx_bytes=819_200))
    assert n2["rx_kbs"] == 10.0 and n2["tx_kbs"] == 5.0
    # Counter wrap resets gracefully to null rather than negative rate
    n3, _, _, _ = tracker.evaluate(_probe(NOW + 120, rx_bytes=100, tx_bytes=50))
    assert n3["rx_kbs"] is None and n3["tx_kbs"] is None


def test_consecutive_failure_debounce_recovery_and_cooldown():
    tracker = net.NetworkTracker(fail_threshold=3, notify_cooldown_seconds=900)
    # Startup poll establishes baseline with zero alert spam
    _, r0, ev0, note0 = tracker.evaluate(_probe(NOW))
    assert r0["online"] == 4 and r0["r2"] == "ok" and ev0 == [] and note0 == []

    # 1st and 2nd failure stay debounced ("ok", no alert)
    _, r1, ev1, note1 = tracker.evaluate(_probe(NOW + 60, routers=((True, 1), (False, None), (True, 0), (True, 2))))
    assert r1["r2"] == "ok" and r1["r2_f"] == 1 and ev1 == [] and note1 == []
    _, r2, ev2, note2 = tracker.evaluate(_probe(NOW + 120, routers=((True, 1), (False, None), (True, 0), (True, 2))))
    assert r2["r2"] == "ok" and r2["r2_f"] == 2 and ev2 == [] and note2 == []

    # 3rd consecutive failure transitions to down and emits urgent=False notification
    _, r3, ev3, note3 = tracker.evaluate(_probe(NOW + 180, routers=((True, 1), (False, None), (True, 0), (True, 2))))
    assert r3["r2"] == "down" and r3["r2_f"] == 3 and r3["online"] == 3 and r3["err"] == "partial"
    assert len(ev3) == 1 and ev3[0]["event"] == "down" and ev3[0]["target"] == "r2"
    assert len(note3) == 1 and note3[0]["urgent"] is False
    assert net.validate_event(ev3[0], NOW + 180) is not None
    assert net.validate_notification(note3[0], NOW + 180) is not None

    # 4th consecutive failure does not duplicate alert
    _, r4, ev4, note4 = tracker.evaluate(_probe(NOW + 240, routers=((True, 1), (False, None), (True, 0), (True, 2))))
    assert r4["r2"] == "down" and ev4 == [] and note4 == []

    # Recovery transitions immediately; notification respects 900s cooldown until expired
    _, rec, ev_rec, note_rec = tracker.evaluate(_probe(NOW + 300))
    assert rec["r2"] == "ok" and rec["r2_f"] == 0 and rec["online"] == 4
    assert len(ev_rec) == 1 and ev_rec[0]["event"] == "recovered"
    assert note_rec == []  # within 900s cooldown after down alert at NOW + 180


def test_maintenance_window_and_unexpected_restart_detection():
    # Use an explicit synthetic UTC maintenance window.
    maint_now = NOW // 86400 * 86400 + 237 * 60  # Verify directly with helper
    assert net.in_maintenance_window(maint_now, tz_offset_s=0, start_min=232, end_min=242)

    tracker = net.NetworkTracker(fail_threshold=1, notify_cooldown_seconds=0,
                                 maint_start_min=232, maint_end_min=242)
    tracker.evaluate(_probe(maint_now - 600, up_s=50000))
    # Scheduled reboot drop during maintenance window -> maint=True, restarted=False, no alerts
    net_m, rtr_m, ev_m, note_m = tracker.evaluate(
        _probe(maint_now, gw_ok=False, inet_ok=False, dns_ok=False, up_s=45,
               routers=((False, None), (False, None), (True, 0), (False, None)))
    )
    assert net_m["maint"] is True and net_m["restarted"] is False and net_m["gw"] == "maint"
    assert rtr_m["r1"] == "maint" and ev_m == [] and note_m == []

    # Normal operation after maintenance increases uptime, then unexpected reboot drops uptime
    outside = maint_now + 7200
    assert not net.in_maintenance_window(outside, tz_offset_s=0, start_min=232, end_min=242)
    tracker.evaluate(_probe(outside - 60, up_s=7140))
    net_u, _, ev_u, note_u = tracker.evaluate(_probe(outside, up_s=60))
    assert net_u["restarted"] is True and len(ev_u) == 1 and ev_u[0]["cat"] == "restart"
    assert len(note_u) == 1 and note_u[0]["urgent"] is False

    # Fresh tracker starting right after unexpected boot (up_s < 300 outside window) also flags restart once
    fresh = net.NetworkTracker(notify_cooldown_seconds=0)
    net_f, _, ev_f, note_f = fresh.evaluate(_probe(outside + 10, up_s=90))
    assert net_f["restarted"] is True and len(ev_f) == 1 and len(note_f) == 1


def test_category_filter_blocks_disabled_notifications_only():
    tracker = net.NetworkTracker(fail_threshold=1, notify_categories=frozenset(("routers",)))
    tracker.evaluate(_probe(NOW))
    _, _, ev, notes = tracker.evaluate(_probe(NOW + 60, dns_ok=False))
    assert len(ev) == 1 and ev[0]["cat"] == "dns"
    assert notes == []


def test_firmware_contracts_accept_network_notifications(tmp_path):
    json_dirs = list((ROOT / ".esphome/build").glob("*/managed_components/bblanchon__arduinojson/src"))
    if not json_dirs:
        pytest.skip("build the opt-in profile to materialize pinned ArduinoJson headers")
    cxx = shutil.which("g++") or shutil.which("clang++")
    if not cxx:
        pytest.skip("no host C++ compiler")

    tracker = net.NetworkTracker(fail_threshold=1, notify_cooldown_seconds=0)
    tracker.evaluate(_probe(NOW))
    _, _, _, notes = tracker.evaluate(
        _probe(NOW + 60, dns_ok=False, routers=((True, 1), (False, None), (True, 0), (True, 2)))
    )
    assert len(notes) == 2 and all(n["urgent"] is False for n in notes)
    cpp = tmp_path / "check_net_notify.cpp"
    exe = tmp_path / "check_net_notify.exe"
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


def test_openwrt_network_scripts_privacy_and_user_isolation():
    uc = (ROOT / "integrations" / "network" / "cgdn1-net.uc").read_text(encoding="utf-8")
    sh = (ROOT / "integrations" / "network" / "cgdn1-net.sh").read_text(encoding="utf-8")
    init = (ROOT / "integrations" / "network" / "cgdn1-net.init").read_text(encoding="utf-8")
    assert "/root/.ssh" not in uc and "/root/.ssh" not in sh and "/root/.ssh" not in init
    assert "/mnt/media" not in uc and "/mnt/media" not in sh
    assert "user cgdn1-net" in init
    assert "speedtest" not in uc.lower()
    # Regression guard: ucode sleep() takes milliseconds, never raw second intervals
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
