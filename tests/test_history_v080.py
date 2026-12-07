"""V0.8 history checks. The behavioural cases are Node fixtures so they execute the shipped sources."""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@pytest.mark.parametrize("fixture", sorted(p.name for p in (ROOT / "tests/fixtures").glob("v080-*.cjs")))
def test_node_fixture(fixture):
    run = subprocess.run([NODE, str(ROOT / "tests/fixtures" / fixture)], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr


def test_web_account_reads_only_the_published_policy():
    router = ROOT / "integrations/dashboard/router"
    web = (router / "http.uc").read_text(encoding="utf-8")
    assert "/etc/cgdn1-dashboard/" not in web
    assert "/tmp/cgdn1-history-restore/policy.json" in web
    assert '"$restored/policy.json"' in (router / "history_archive.sh").read_text(encoding="utf-8")
    assert "rm -f /tmp/cgdn1-history-restore/policy.json" in (router / "cgdn1-dashboard.init").read_text(encoding="utf-8")


def test_history_package_safety_contract():
    router = ROOT / "integrations/dashboard/router"
    archive = (router / "history_archive.sh").read_text(encoding="utf-8")
    assert "smartctl -n standby" in archive
    # Drive access goes through transfer(), reached only from the standby-gated attempt() and
    # from final(), which needs the daily policy and a separate approval before waking.
    assert "disk_awake || return 1\n    transfer" in archive
    body = archive[archive.index("final() {"):archive.index("# The drive is queried at most")]
    gate = body.index('[ "$policy" = daily ] && [ "$approved" = true ] || return 1')
    assert body.index("attempt && return 0") < gate < body.index("transfer ||")
    assert body.index("unsaved || return 0") < body.index("attempt && return 0")
    calls = [line.strip() for line in archive.splitlines() if line.strip().startswith("transfer")]
    assert calls == ["transfer() {", "transfer", 'transfer || echo "cgdn1-history: pre-reboot flush failed" >&2']
    service = archive[archive.index("--service)\n        trap"):]
    assert "run " not in service and "transfer" not in service
    assert "/overlay" not in archive
    assert "/api/v1/archive" not in (router / "history_store.uc").read_text(encoding="utf-8")
    assert "history.json" in (router / "cgdn1-dashboard.init").read_text(encoding="utf-8")
