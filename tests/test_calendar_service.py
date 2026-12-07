"""Host tests for the Router-side calendar service wrapper, procd init, example config, and CLI."""
import json
import re
import shutil
import subprocess

import pytest

from conftest import require
from test_v030 import ROOT

CAL_DIR = ROOT / "integrations/calendar"
UC_PATH = CAL_DIR / "cgdn1-calendar.uc"
SH_PATH = CAL_DIR / "cgdn1-calendar.sh"
INIT_PATH = CAL_DIR / "cgdn1-calendar.init"
CONF_PATH = CAL_DIR / "calendar.conf.example"
SHIM = ROOT / "tests/fixtures/ucode-shim.cjs"
NODE = shutil.which("node")


@pytest.mark.parametrize("script_path", [SH_PATH, INIT_PATH], ids=["sh", "init"])
def test_calendar_shell_syntax(script_path):
    shell = shutil.which("sh")
    require(shell is not None, "sh not found")
    source = script_path.read_bytes().replace(b"\r\n", b"\n")
    result = subprocess.run([shell, "-n"], input=source, capture_output=True)
    assert result.returncode == 0, result.stderr.decode(errors="replace")


def test_calendar_service_privacy_and_conventions():
    uc = UC_PATH.read_text(encoding="utf-8")
    sh = SH_PATH.read_text(encoding="utf-8")
    init = INIT_PATH.read_text(encoding="utf-8")
    conf = CONF_PATH.read_text(encoding="utf-8")

    # No URL fetch, no oauth, no /mnt/media, no SSH paths in any module file
    for label, text in (("uc", uc), ("sh", sh), ("init", init), ("conf", conf)):
        low = text.lower()
        for forbidden in ("http://", "https://", "curl", "wget", "uclient-fetch", "oauth", "/mnt/media", "/root/.ssh"):
            assert forbidden not in low, f"forbidden token {forbidden!r} in {label}"

    # Init script is disabled unless /etc/cgdn1-calendar/enabled exists and runs unprivileged
    assert "test -f /etc/cgdn1-calendar/enabled || return 0" in init
    assert "procd_set_param user cgdn1-calendar" in init
    assert "procd_set_param group cgdn1-calendar" in init
    assert "test -r /etc/cgdn1-calendar/mosquitto_pub" in init
    assert "test -r /etc/cgdn1-calendar/calendar.conf" in init

    # Wrapper script uses XDG_CONFIG_HOME, 3h message-expiry, 15m quiet repeat, /tmp-only state
    assert "export XDG_CONFIG_HOME=/etc/cgdn1-calendar" in sh
    assert "EXPIRY_S=10800" in sh
    assert "QUIET_REPEAT_S=900" in sh
    assert "message-expiry-interval" in sh
    assert "home/calendar/events" in sh
    assert "STATE_DIR=/tmp/cgdn1-calendar" in sh
    assert "awk '$2==\"/tmp\" && $3==\"tmpfs\"" in sh
    # No redirection to any path outside $STATE_DIR (/tmp/cgdn1-calendar)
    for target in re.findall(r"(?<![>=<-])>(?![=>])\s*([^\s;&|]+)", sh):
        assert target.startswith('"$STATE_DIR/') or target == "/dev/null", f"write outside /tmp: {target}"

    # Example config uses synthetic domain and /tmp paths only
    assert "example.invalid" in conf
    assert "/tmp/cgdn1-calendar/" in conf
    assert "option poll_seconds '300'" in conf


def test_calendar_uc_fixture_and_once_cli_via_shim(tmp_path):
    if not NODE:
        pytest.skip("node is required for ucode shim CLI tests")

    ics_file = tmp_path / "fixture.ics"
    ics_file.write_text(
        "\r\n".join([
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "BEGIN:VEVENT",
            "UID:cli-fixture@example.invalid",
            "DTSTART;TZID=\"UTC+05:30\":20260601T143000",
            "DTEND;TZID=\"UTC+05:30\":20260601T150000",
            "SUMMARY:Fixture Sync",
            "END:VEVENT",
            "END:VCALENDAR",
        ]),
        encoding="utf-8",
    )
    now = 1780300800

    script = r"""
const assert = require('node:assert/strict');
const [shimPath, ucPath, icsPath, nowStr, missingCfg] = process.argv.slice(1);
const shim = require(shimPath);

// 1. --fixture <ics> <now> <tz_offset_min>
let printed = '', code = null;
shim.load(ucPath, {
  ARGV: ['--fixture', icsPath, nowStr, '0'],
  print: s => { printed += s; },
  exit: c => { code = c; },
});
assert.equal(code, 0);
const doc = JSON.parse(printed.trim());
assert.equal(doc.v, 1);
assert.equal(doc.ts, Number(nowStr));
assert.equal(doc.n, 1);
assert.ok(doc.e0.endsWith('|Fixture Sync'));
assert.ok(Buffer.byteLength(printed.trim(), 'utf8') <= 512);

// 2. --once with missing config prints nothing and exits 0
let printed2 = '', code2 = null;
shim.load(ucPath, {
  ARGV: ['--once', missingCfg],
  time: () => Number(nowStr),
  print: s => { printed2 += s; },
  exit: c => { code2 = c; },
});
assert.equal(code2, 0);
assert.equal(printed2, '');
console.log('ok');
"""
    run = subprocess.run(
        [NODE, "-e", script, str(SHIM), str(UC_PATH), str(ics_file), str(now), str(tmp_path / "missing.conf")],
        capture_output=True,
        text=True,
    )
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "ok"
