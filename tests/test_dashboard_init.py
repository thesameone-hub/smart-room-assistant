"""Run the Router init script with stubbed OpenWrt helpers and record the instances it starts."""

from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
INIT = ROOT / "integrations/dashboard/router/cgdn1-dashboard.init"
SH = shutil.which("sh")
CREDENTIALS = ("tls.crt", "tls.key", "auth.json")
STUBS = r"""
awk() { return 0; }
ubus() { echo state; }
jsonfilter() {
    case "$*" in
        *@.up*) echo true ;;
        *l3_device*) echo br-lan ;;
        *.mask*) echo 24 ;;
        *address*) echo 192.0.2.1 ;;
    esac
}
chown() { :; }
chmod() { :; }
hexdump() { echo 00000000000000000000000000000001; }
logger() { echo "log $*"; }
procd_open_instance() { echo "instance $1"; }
procd_set_param() { [ "$1" = command ] && echo "command $*"; return 0; }
procd_close_instance() { :; }
"""


def start(tmp_path, present=CREDENTIALS, empty=()):
    for name in ("etc", "control-config", "productivity/mqtt", "history-config", "state", "tmp"):
        (tmp_path / name).mkdir(parents=True, exist_ok=True)
    for name in present:
        (tmp_path / "etc" / name).write_text("" if name in empty else "synthetic\n")
    (tmp_path / "control-config/enabled").write_text("1\n")
    (tmp_path / "productivity/enabled").write_text("1\n")
    (tmp_path / "productivity/mqtt/mosquitto_pub").write_text("synthetic\n")
    base = tmp_path.as_posix()
    script = INIT.read_text(encoding="utf-8")
    for old, new in (
        # First: on Linux the substituted base itself lives under /tmp/.
        ("/tmp/", f"{base}/tmp/"),
        ("/etc/cgdn1-dashboard-control", f"{base}/control-config"),
        ("/etc/cgdn1-dashboard-state", f"{base}/state"),
        ("/etc/cgdn1-dashboard", f"{base}/etc"),
        ("/etc/cgdn1-productivity", f"{base}/productivity"),
        ("/etc/cgdn1-history", f"{base}/history-config"),
    ):
        script = script.replace(old, new)
    harness = tmp_path / "harness.sh"
    harness.write_bytes((STUBS + script + "\nstart_service\n").encode())
    result = subprocess.run([SH, harness.as_posix()], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    return [line.split()[1] for line in lines if line.startswith("instance ")], lines


@pytest.mark.skipif(not SH, reason="POSIX sh not available")
def test_https_only_web_server_with_complete_credentials(tmp_path):
    instances, lines = start(tmp_path)
    assert instances == ["feed", "http", "control_events", "productivity"]
    command = next(line for line in lines if "uhttpd" in line)
    assert " -s 192.0.2.1:8089 " in command and " -p " not in command
    assert not [line for line in lines if line.startswith("log ")]


@pytest.mark.skipif(not SH, reason="POSIX sh not available")
@pytest.mark.parametrize("name", CREDENTIALS)
@pytest.mark.parametrize("damage", ["missing", "empty"])
def test_missing_credentials_withhold_only_the_web_server(tmp_path, name, damage):
    if damage == "missing":
        instances, lines = start(tmp_path, [c for c in CREDENTIALS if c != name])
    else:
        instances, lines = start(tmp_path, empty=[name])
    assert instances == ["feed", "control_events", "productivity"]
    assert not [line for line in lines if "uhttpd" in line]
    assert any("web server not started" in line for line in lines)
