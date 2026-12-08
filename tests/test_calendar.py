"""Host tests for read-only calendar ucode parser, MQTT contract, and reminder unification."""
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

from test_v030 import ROOT, compile_cpp

NODE = shutil.which("node")
CAL_UC = ROOT / "integrations/calendar/cgdn1-calendar.uc"
SHIM = ROOT / "tests/fixtures/ucode-shim.cjs"


def _run_uc_js(script: str, *args: str) -> str:
    if not NODE:
        pytest.skip("node is required for ucode shim tests")
    run = subprocess.run([NODE, "-e", script, str(SHIM), str(CAL_UC), *args],
                         capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    return run.stdout


def test_calendar_privacy_and_hygiene():
    src = CAL_UC.read_text(encoding="utf-8")
    low = src.lower()
    for forbidden in ("http://", "https://", "curl", "wget", "oauth", "/mnt/media"):
        assert forbidden not in low, f"forbidden token {forbidden!r} in {CAL_UC}"
    # Every writefile target must be guarded under /tmp/.
    assert "writefile" in src
    assert "substr(cfg.state_dir, 0, 5) == '/tmp/'" in src
    for path_lit in re.findall(r"['\"](/[^'\"]+)['\"]", src):
        if path_lit.startswith("/etc/"):
            pytest.fail(f"unexpected writeable /etc path literal: {path_lit}")


def test_ics_parsing_rrule_exdate_tzid_and_limits(tmp_path):
    # Reference now: 2026-06-01T08:00:00Z = 1780300800
    now = 1780300800
    ics = "\r\n".join([
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Synthetic//Test//EN",
        # 1. Fixed-offset TZID (+05:30): 14:30+05:30 == 09:00Z (1780304400)
        "BEGIN:VEVENT",
        "UID:evt-tz@example.invalid",
        'DTSTART;TZID="UTC+05:30":20260601T143000',
        'DTEND;TZID="UTC+05:30":20260601T150000',
        "SUMMARY:Standup | Very Long Title That Exceeds Twenty Four Chars",
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        "SUMMARY:Alarm must not overwrite event title",
        "END:VALARM",
        "END:VEVENT",
        # 2. CANCELLED must be skipped
        "BEGIN:VEVENT",
        "UID:evt-cancel@example.invalid",
        "DTSTART:20260601T083000Z",
        "DTEND:20260601T090000Z",
        "STATUS:CANCELLED",
        "SUMMARY:Cancelled Call",
        "END:VEVENT",
        # 3. Unsupported DST-dependent IANA TZID must be rejected cleanly
        "BEGIN:VEVENT",
        "UID:evt-dst@example.invalid",
        "DTSTART;TZID=America/New_York:20260601T100000",
        "DTEND;TZID=America/New_York:20260601T110000",
        "SUMMARY:DST Zone Skipped",
        "END:VEVENT",
        # 4. Daily RRULE with INTERVAL=2, COUNT=4, EXDATE skipping June 3
        "BEGIN:VEVENT",
        "UID:evt-daily@example.invalid",
        "DTSTART:20260601T120000Z",
        "DTEND:20260601T123000Z",
        "RRULE:FREQ=DAILY;INTERVAL=2;COUNT=4",
        "EXDATE:20260603T120000Z",
        "SUMMARY:Water Plants",
        "END:VEVENT",
        # 5. Weekly RRULE with BYDAY=TU,TH and UNTIL
        "BEGIN:VEVENT",
        "UID:evt-weekly@example.invalid",
        "DTSTART:20260601T150000Z",
        "DTEND:20260601T160000Z",
        "RRULE:FREQ=WEEKLY;INTERVAL=1;BYDAY=TU,TH;UNTIL=20260605T235959Z",
        "SUMMARY:Team Sync",
        "END:VEVENT",
        # 6. All-day event on 2026-06-02
        "BEGIN:VEVENT",
        "UID:evt-allday@example.invalid",
        "DTSTART;VALUE=DATE:20260602",
        "DTEND;VALUE=DATE:20260603",
        "SUMMARY:Filter Check",
        "END:VEVENT",
        # 7. Beyond 7-day horizon (2026-06-10) must be excluded
        "BEGIN:VEVENT",
        "UID:evt-far@example.invalid",
        "DTSTART:20260610T090000Z",
        "DTEND:20260610T100000Z",
        "SUMMARY:Far Future",
        "END:VEVENT",
        "END:VCALENDAR",
    ])
    ics_file = tmp_path / "cal.ics"
    ics_file.write_text(ics, encoding="utf-8")

    out = _run_uc_js(
        """
        const fs = require('node:fs');
        const [shimPath, ucPath, icsPath, nowStr] = process.argv.slice(1);
        const mod = require(shimPath).load(ucPath);
        const text = fs.readFileSync(icsPath, 'utf8');
        const events = mod.parse_ics(text, Number(nowStr), 0);
        const payload = mod.build_payload(events, Number(nowStr), 'ics');
        console.log(JSON.stringify({ events, payload }));
        """,
        str(ics_file),
        str(now),
    )
    res = json.loads(out)
    events = res["events"]
    payload = res["payload"]
    assert len(payload.encode("utf-8")) <= 512
    assert len(events) == 5  # Capped at 5
    # First event: 09:00Z Standup, '|' replaced with '-', truncated to 24 chars, VALARM ignored
    assert events[0]["start"] == 1780304400
    assert events[0]["title"] == "Standup - Very Long Titl"
    assert len(events[0]["title"]) <= 24
    assert re.fullmatch(r"[0-9a-f]{8}", events[0]["id"])
    # Second event: 12:00Z Water Plants
    assert events[1]["start"] == 1780315200
    assert events[1]["title"] == "Water Plants"
    # Third event: 2026-06-02 all-day Filter Check
    assert events[2]["all_day"] is True
    assert events[2]["title"] == "Filter Check"
    # Fourth event: 2026-06-02T15:00Z Team Sync (TU)
    assert events[3]["title"] == "Team Sync"
    # June 3 Water Plants was excluded by EXDATE; fifth event is 2026-06-04T15:00Z Team Sync (TH)
    assert all(not (e["title"] == "Water Plants" and e["start"] == 1780315200 + 2 * 86400) for e in events)
    assert events[4]["title"] == "Team Sync"
    # Cancelled, DST-zone, and >7d events absent
    titles = [e["title"] for e in events]
    assert "Cancelled Call" not in titles
    assert "DST Zone Skipped" not in titles
    assert "Far Future" not in titles


def test_ics_hostile_inputs_and_missing_source(tmp_path):
    now = 1780300800
    out = _run_uc_js(
        """
        const assert = require('node:assert/strict');
        const [shimPath, ucPath, missingCfg, nowStr] = process.argv.slice(1);
        const mod = require(shimPath).load(ucPath);
        const now = Number(nowStr);
        // Oversized (> 128 KiB) rejected
        assert.equal(mod.parse_ics('A'.repeat(131073), now, 0), null);
        // Binary / NUL rejected
        assert.equal(mod.parse_ics('BEGIN:VCALENDAR\\n\\0\\x01\\x02', now, 0), null);
        // Huge line + nested BEGIN:VEVENT handled safely without crashing
        const hostile = [
          'BEGIN:VCALENDAR',
          'BEGIN:VEVENT',
          'UID:nested-outer@example.invalid',
          'DTSTART:20260601T090000Z',
          'SUMMARY:' + 'X'.repeat(6000),
          'BEGIN:VEVENT',
          'UID:nested-inner@example.invalid',
          'END:VEVENT',
          'BEGIN:VEVENT',
          'UID:ok@example.invalid',
          'DTSTART:20260601T100000Z',
          'DTEND:20260601T110000Z',
          'SUMMARY:Valid After Hostile',
          'END:VEVENT',
          'END:VCALENDAR',
        ].join('\\n');
        const parsed = mod.parse_ics(hostile, now, 0);
        assert.equal(parsed.length, 1);
        assert.equal(parsed[0].title, 'Valid After Hostile');
        // Missing config degrades silently
        assert.equal(mod.run_once(missingCfg, now), null);
        // >200 VEVENT cap
        let many = 'BEGIN:VCALENDAR\\n';
        for (let i = 0; i < 250; i++) {
          many += `BEGIN:VEVENT\\nUID:u${i}@example.invalid\\nDTSTART:20260601T100000Z\\nDTEND:20260601T110000Z\\nSUMMARY:E${i}\\nEND:VEVENT\\n`;
        }
        many += 'END:VCALENDAR\\n';
        assert.equal(mod.parse_ics(many, now, 0).length, 5);
        console.log('ok');
        """,
        str(tmp_path / "does-not-exist.uci"),
        str(now),
    )
    assert out.strip() == "ok"


def test_calendar_contract_and_idempotent_reminders(tmp_path):
    json_dirs = list((ROOT / ".esphome/build").glob("*/managed_components/bblanchon__arduinojson/src"))
    if not json_dirs:
        pytest.skip("build the opt-in profile to materialize pinned ArduinoJson headers")
    # Provide a tiny esphome/components shim include path pointing to ROOT/components
    shim_inc = tmp_path / "inc"
    (shim_inc / "esphome" / "components" / "cgdn1_display").mkdir(parents=True)
    (shim_inc / "esphome" / "components" / "cgdn1_display" / "productivity.h").write_text(
        f'#include "{(ROOT / "components/cgdn1_display/productivity.h").as_posix()}"\n', encoding="utf-8"
    )
    compile_cpp(tmp_path, r'''
#include <cassert>
#include <string>
#include "contracts.h"
#include "productivity_wire.h"

using namespace cgdn1_mqtt;
using namespace esphome::cgdn1_productivity;

int main() {
  JsonDocument doc;
  Context ctx;
  constexpr uint32_t ts = 1780300800;
  constexpr uint32_t now = ts + 10;

  // Reject payload > 512 B and unknown version
  assert(!object(std::string(513, 'x'), doc));
  assert(!object(R"({"v":2,"ts":1780300800,"src":"ics","n":0})", doc));

  // Valid empty calendar
  const char *empty = R"({"v":1,"ts":1780300800,"src":"ics","n":0})";
  assert(ctx.accept_calendar(object(empty, doc), now));
  assert(ctx.calendar(now) != nullptr && ctx.calendar(now)->count == 0);

  // Reject duplicate/non-monotonic ts
  assert(!ctx.accept_calendar(object(empty, doc), now));

  // Reject > 5 events
  assert(!ctx.accept_calendar(object(
      R"({"v":1,"ts":1780300860,"src":"ics","n":6,"e0":"a1b2c3d4|1780304400|1780308000|0|A","e1":"a1b2c3d5|1780308000|1780311600|0|B","e2":"a1b2c3d6|1780311600|1780315200|0|C","e3":"a1b2c3d7|1780315200|1780318800|0|D","e4":"a1b2c3d8|1780318800|1780322400|0|E","e5":"a1b2c3d9|1780322400|1780326000|0|F"})",
      doc), now + 60));

  // Reject non-monotonic event starts
  assert(!ctx.accept_calendar(object(
      R"({"v":1,"ts":1780300860,"src":"ics","n":2,"e0":"a1b2c3d4|1780308000|1780311600|0|Late","e1":"a1b2c3d5|1780304400|1780308000|0|Early"})",
      doc), now + 60));

  // Reject past-only data
  assert(!ctx.accept_calendar(object(
      R"({"v":1,"ts":1780300860,"src":"ics","n":1,"e0":"a1b2c3d4|1780300000|1780300500|0|Past"})",
      doc), now + 60));

  // Accept valid 2-event calendar
  const char *valid = R"({"v":1,"ts":1780300860,"src":"ics","n":2,"e0":"a1b2c3d4|1780304400|1780308000|0|Standup","e1":"e5f60718|1780387200|1780473600|1|Filter Check"})";
  assert(ctx.accept_calendar(object(valid, doc), now + 60));
  assert(ctx.calendar(ts + 60 + CALENDAR_AGE - 1) != nullptr);
  assert(ctx.calendar(ts + 60 + CALENDAR_AGE) == nullptr);  // Stale after 3h

  // Reminder unification: idempotent, preserves dismissal, recreates when start changes
  Engine engine;
  const auto *cal = ctx.calendar(now + 60);
  assert(cal != nullptr);
  sync_calendar_reminders(*cal, engine, now + 60, 300);
  const uint32_t rev1 = engine.revision;
  assert(rev1 > 0);
  // Repeated sync is idempotent (no revision bump, no duplicates)
  sync_calendar_reminders(*cal, engine, now + 70, 300);
  assert(engine.revision == rev1);

  // Router agenda reconcile must NOT wipe cal-* occurrences
  std::array<Occurrence, UPCOMING> empty_router{};
  engine.reconcile(empty_router, now + 70);
  assert(std::string_view(engine.agenda[0].id.data()).rfind("cal-a1b2c3d4-", 0) == 0);

  // Fire and dismiss first reminder at due = 1780304400 - 300 = 1780304100
  unsigned fired = 0;
  engine.tick(1000, 1780304100, [&](auto, auto, auto, auto, auto) { ++fired; });
  assert(fired == 1 && engine.agenda[0].disposition == Disposition::Active);
  assert(engine.acknowledge(engine.agenda[0].id.data(), 1010, false, 1780304100));
  assert(engine.agenda[0].disposition == Disposition::Dismissed);

  // Re-syncing same event start does NOT recreate dismissed reminder
  sync_calendar_reminders(*cal, engine, 1780304110, 300);
  assert(engine.agenda[0].disposition == Disposition::Dismissed);

  // Changing event start creates a new occurrence id and schedules it
  const char *moved = R"({"v":1,"ts":1780304120,"src":"ics","n":1,"e0":"a1b2c3d4|1780309000|1780312600|0|Standup"})";
  assert(ctx.accept_calendar(object(moved, doc), 1780304125));
  sync_calendar_reminders(*ctx.calendar(1780304125), engine, 1780304125, 300);
  bool found_moved = false;
  for (const auto &slot : engine.agenda) {
    if (std::string_view(slot.id.data()).rfind("cal-a1b2c3d4-", 0) == 0 &&
        slot.due == 1780309000 - 300 && slot.disposition == Disposition::Upcoming)
      found_moved = true;
  }
  assert(found_moved);
}
''', ROOT / "components/cgdn1_mqtt", json_dirs[0], shim_inc)
