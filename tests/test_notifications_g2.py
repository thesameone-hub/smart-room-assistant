"""Host tests for Batch G2: persistent notifications, OLED longevity, arbitration,
per-message LED pulse burst, notify_ack, and 3-layer 512 B serialized UTF-8 validation."""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _compile_and_run(tmp_path, source, *includes):
    cxx = shutil.which("g++") or shutil.which("c++") or shutil.which("clang++")
    if not cxx:
        pytest.skip("no C++ compiler on PATH")
    cpp = tmp_path / "test_g2.cpp"
    exe = tmp_path / "test_g2"
    cpp.write_text(source, encoding="utf-8")
    cmd = [cxx, "-std=c++17", "-O1", "-Wall", "-Werror"]
    for inc in includes:
        cmd.extend(["-I", str(inc)])
    cmd.extend([str(cpp), "-o", str(exe)])
    subprocess.run(cmd, check=True)
    return subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout


def test_persistent_queue_arbitration_snooze_led_and_oled_longevity(tmp_path):
    source = r'''
#include <cassert>
#include <cstdio>
#include "notify.h"
#include "oled_protection.h"

using namespace cgdn1_notify;
using namespace esphome::cgdn1_display;

static Message make_persistent(const char *id, const char *text, bool wake = true, bool urgent = false, bool led = true) {
  Message m;
  m.id = id;
  m.title = "Notice";
  m.text = text;
  m.persistent = true;
  m.wake = wake;
  m.urgent = urgent;
  m.led = led;
  m.track_delivery = true;
  return m;
}

static Message make_timed(const char *id, const char *text, int32_t sec, bool wake = true, bool urgent = false) {
  Message m;
  m.id = id;
  m.text = text;
  m.timeout_s = sec;
  m.wake = wake;
  m.urgent = urgent;
  m.track_delivery = true;
  return m;
}

int main() {
  Queue q;

  // 1. Push persistent notice (no 24h expiry, auto Dismiss / Snooze 5m labels, wake once).
  assert(q.push(make_persistent("ctl:p1", "Take meds")));
  assert(q.active() && q.persistent_size() == 1 && q.timed_size() == 0);
  assert(q.current().persistent && q.current().timeout_s == 0);
  assert(q.current().labels[TAP_LEFT] == "Dismiss" && q.current().labels[TAP_RIGHT] == "Snooze 5m");
  assert(q.take_new_current());
  assert(q.take_wake_request());
  assert(!q.take_wake_request());  // consumed once

  q.shown(1000);
  auto out = q.take_outcomes();
  assert(out.size() == 1 && out[0].id == "ctl:p1" && out[0].response == "displayed");
  assert(q.remaining(5000) == 0.0f);  // no countdown bar for persistent

  // 2. LED pulse lasts 30 s then stops (even though persistent remains active).
  assert(q.led_pulse_active(1000));
  assert(q.led_pulse_active(30999));
  assert(!q.led_pulse_active(31000));

  // 3. No 24 h expiry: stays logically active even 48 hours later!
  q.tick(1000u + 48u * 3600u * 1000u);
  assert(q.active() && q.current().id == "ctl:p1");

  // 4. Anti-starvation: non-urgent timed alert (e.g. timer) interrupts persistent, finishes, persistent returns without re-waking!
  assert(q.push(make_timed("prod:t1", "Timer done", 10, true, false)));
  assert(q.current().id == "prod:t1");
  assert(q.take_new_current());
  assert(q.take_wake_request());
  q.shown(50000);
  q.tick(60000);  // timer alert completes
  assert(q.active() && q.current().id == "ctl:p1");
  assert(q.take_new_current());
  assert(!q.take_wake_request());  // MUST NOT re-wake a sleeping OLED when returning!
  assert(!q.led_pulse_active(60000));  // MUST NOT re-pulse LED on return!
  q.shown(60001);
  out = q.take_outcomes();
  assert(out.size() == 2 && out[0].id == "prod:t1" && out[0].response == "displayed" &&
         out[1].id == "prod:t1" && out[1].response == "completed");  // no duplicate "displayed" for p1

  // 5. Urgent alert interrupts persistent and returns afterwards.
  assert(q.push(make_timed("advisory", "CO2 very high", 15, true, true)));
  assert(q.current().id == "advisory" && q.current().urgent);
  assert(q.take_wake_request());
  q.shown(70000);
  q.gesture("tap_left", 72000);
  assert(q.active() && q.current().id == "ctl:p1");
  assert(!q.take_wake_request());
  out = q.take_outcomes();
  assert(out.size() == 2 && out[0].id == "advisory" && out[0].response == "displayed" &&
         out[1].id == "advisory" && out[1].response == "dismissed");

  // 6. Bounded persistent depth (MAX_PERSISTENT = 2): 2nd fits, 3rd is refused (never dropped silently).
  assert(q.push(make_persistent("ctl:p2", "Package at door", false, false, false)));
  assert(q.persistent_full() && q.persistent_size() == 2);
  assert(!q.push(make_persistent("ctl:p3", "Overflow")));
  assert(q.persistent_size() == 2);

  // 7. Unmapped gestures swallowed on persistent notice; TAP_RIGHT snoozes p1 for 5 min and surfaces p2!
  q.gesture("swipe_left", 80000);
  q.gesture("tap_centre", 80001);
  assert(q.current().id == "ctl:p1");
  q.gesture("tap_right", 80000);
  out = q.take_outcomes();
  assert(out.size() == 1 && out[0].id == "ctl:p1" && out[0].response == "snoozed");
  assert(q.active() && q.current().id == "ctl:p2");
  assert(!q.led_pulse_active(80000));  // p2 had led = false!

  // Dismiss p2 by TAP_LEFT -> nothing active while p1 is still snoozed.
  q.gesture("tap_left", 81000);
  out = q.take_outcomes();
  assert(out.size() == 1 && out[0].id == "ctl:p2" && out[0].response == "dismissed");
  assert(!q.active() && q.persistent_size() == 1);

  // Dashboard ack snooze while already snoozed fails cleanly; dismiss of snoozed with "" succeeds if called.
  assert(!q.ack_persistent("", true, 100000));

  // After 5 min (80000 + 300000 = 380000), p1 returns with one fresh wake + 30 s LED pulse!
  q.tick(379999);
  assert(!q.active());
  q.tick(380000);
  assert(q.active() && q.current().id == "ctl:p1");
  assert(q.take_new_current());
  assert(q.take_wake_request());
  assert(q.led_pulse_active(380000));
  assert(!q.led_pulse_active(410000));

  // 8. Dashboard notify_ack (dismiss by empty target, then empty queue returns false -> "nothing to dismiss").
  assert(q.ack_persistent("", false, 385000));
  assert(!q.active() && q.persistent_size() == 0);
  out = q.take_outcomes();
  assert(out.size() == 1 && out[0].id == "ctl:p1" && out[0].response == "dismissed");
  assert(!q.ack_persistent("", false, 385001));
  assert(!q.ack_persistent("", true, 385002));

  // 9. OLED longevity integration: persistent notice NEVER holds OLED awake, respects dim/sleep/shift, wake-only first touch!
  OledProtectionEngine oled;
  auto cfg = preset_config(ProtectionMode::BALANCED);  // dim 2m, sleep 15m, shift 20s +-2px
  cfg.shift_adaptive_max_px = MAX_ADAPTIVE_SHIFT_PX;
  oled.set_config(cfg);

  OledProtectionInputs in{};
  in.now_ms = 0;
  in.pages_begun = true;
  auto dec = oled.tick(in);
  assert(dec.state == OledPowerState::ON_ACTIVE);

  // Panel goes to sleep after 15 min idle.
  in.now_ms = 900000;
  dec = oled.tick(in);
  assert(dec.state == OledPowerState::OFF_SLEEP && !dec.panel_on);

  // Persistent notification arrives with wake=true: temporary wake via request_notify_wake capped to 30 s.
  assert(q.push(make_persistent("ctl:longevity", "Still sleeps")));
  assert(q.take_wake_request());
  assert(oled.request_notify_wake(900000, 30000u, false, false));
  in.notify_active = q.active();
  in.shift_slack_px = 2;  // clamped to 2 while notification active
  in.now_ms = 910000;
  dec = oled.tick(in);
  assert(dec.state == OledPowerState::ON_NOTIFY_WAKE && dec.panel_on && dec.shift_range <= 2);

  // After 30 s wake cap expires, OLED returns to OFF_SLEEP even while persistent notice is still active!
  in.now_ms = 930000;
  dec = oled.tick(in);
  assert(dec.state == OledPowerState::OFF_SLEEP && !dec.panel_on);
  assert(q.active());

  // First touch wakes the sleeping OLED WITHOUT dismissing the persistent notice!
  bool consumed_as_wake = oled.on_touch(940000, false);
  assert(consumed_as_wake);
  in.now_ms = 940000;
  dec = oled.tick(in);
  assert(dec.state == OledPowerState::ON_ACTIVE && dec.panel_on);
  assert(q.active());

  // After 2 min idle with persistent notice still on screen, OLED dims (ON_DIMMED) and shifts within +-2 px!
  in.now_ms = 940000 + 120000;
  dec = oled.tick(in);
  assert(dec.state == OledPowerState::ON_DIMMED && dec.panel_on && dec.shift_range <= 2);

  // After 15 min idle, OLED sleeps again even with persistent notice still logically active!
  in.now_ms = 940000 + 900000;
  dec = oled.tick(in);
  assert(dec.state == OledPowerState::OFF_SLEEP && !dec.panel_on && q.active());

  // Clear all removes persistent notices cleanly.
  q.clear("");
  assert(!q.active() && q.persistent_size() == 0);

  std::printf("OK\n");
  return 0;
}
'''
    out = _compile_and_run(
        tmp_path, source,
        ROOT / "components/cgdn1_notify",
        ROOT / "components/cgdn1_display",
    )
    assert out.strip() == "OK"


def test_contracts_wire_size_helpers_exact_math(tmp_path):
    src = (ROOT / "components/cgdn1_mqtt/contracts.h").read_text(encoding="utf-8")
    start = src.index("inline size_t json_string_wire_bytes")
    end = src.index("struct Notification {")
    helpers = src[start:end]
    cpp = (
        "#include <cassert>\n#include <cstdint>\n#include <cstdio>\n"
        "#include <string>\n#include <string_view>\n"
        + helpers
        + r'''
int main() {
  const std::string cid = "0123456789abcdef0123456789abcdef";
  const std::string q48(48, '"'), q180(180, '"');
  assert(notify_push_wire_bytes(cid, q48, q180, 4294967295u, 120u, false) == 565u);
  assert(notify_control_wire_bytes(cid, q48, q180, 4294967295u, 15u, 120, false, false) == 606u);
  assert(notify_control_wire_bytes(cid, q48, q180, 4294967295u, 15u, 0, false, false, true, true, false, true) == 622u);
  assert(notify_control_wire_bytes(cid, q48, q180, 4294967295u, 15u, 0, false, false, true, true, true, false) == 634u);
  const std::string a48(48, 'a');
  const std::string exact_body = std::string(134, '"') + std::string(46, 'b');
  assert(notify_control_wire_bytes(cid, a48, exact_body, 4294967295u, 15u, 120, false, false, false, false, false, true, true) == 512u);
  const std::string over_body = std::string(134, '"') + "/" + std::string(45, 'b');
  assert(notify_control_wire_bytes(cid, a48, over_body, 4294967295u, 15u, 120, false, false, false, false, false, true, true) == 513u);
  std::printf("OK\n");
  return 0;
}
'''
    )
    assert _compile_and_run(tmp_path, cpp).strip() == "OK"


def test_g2_dashboard_and_router_wire_validation_via_node():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required")
    subprocess.run([node, str(ROOT / "tests/fixtures/g2-notifications.cjs")], check=True)


def test_control_events_uc_accepts_snoozed_outcome():
    src = (ROOT / "integrations/dashboard/router/control_events.uc").read_text(encoding="utf-8")
    assert "'snoozed'" in src


def test_dashboard_control_uc_fixture_via_ucode_shim():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required")
    script = r'''
const fs = require("node:fs");
const [shim, schedUc, ctlUc, fxUc] = process.argv.slice(1);
const { load } = require(shim);
const sched = load(schedUc);
const ctl = load(ctlUc, { display_text: sched.display_text });
const src = fs.readFileSync(fxUc, "utf8").replace(/^import .*$/gm, "")
  .replace(/for \(let (\w+) in (\w+)\)/g, "for (let $1 of $2)");
const fn = new Function("parse_settings", "exit", "print", src);
fn(ctl.parse_settings, code => process.exit(code), s => process.stdout.write(s));
'''
    subprocess.run(
        [node, "-e", script,
         str(ROOT / "tests/fixtures/ucode-shim.cjs"),
         str(ROOT / "integrations/dashboard/router/productivity_schedule.uc"),
         str(ROOT / "integrations/dashboard/router/control.uc"),
         str(ROOT / "tests/fixtures/dashboard_control.uc")],
        check=True,
    )
