"""Verify conservative opt-in behavior for experimental infrastructure adapters."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from contextlib import nullcontext

import pytest

from tools import cgdn1_network_publish as network


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("name", ("transmission", "nas", "backup", "network"))
def test_disabled_publisher_is_a_noop(name):
    examples = json.loads((ROOT / "examples/infrastructure.example.json").read_text(encoding="utf-8"))
    cfg = examples
    assert cfg["enabled"] is False
    with tempfile.TemporaryDirectory(prefix="sra-infra-fixture-") as temporary:
        local = Path(temporary) / "collector.json"
        local.write_text(json.dumps(cfg), encoding="utf-8")
        result = subprocess.run([sys.executable, ROOT / f"tools/cgdn1_{name}_publish.py", "--config", local, "--once"],
                                capture_output=True, text=True, timeout=8)
    assert result.returncode == 0
    assert not result.stdout


def test_network_probe_only_dials_configured_targets_with_bounded_timeout():
    ports = []
    def mock_connect(endpoint, timeout):
        ports.append((endpoint, timeout))
        if endpoint[1] == 53:
            raise OSError
        return nullcontext()

    now = 1796016600
    target = network.Target("Sample gateway", "192.0.2.3", 80)
    dns = network.Target("Sample DNS", "192.0.2.4", 53)
    probe = network.poll_targets([target], {"dns": dns}, now, connect=mock_connect, monotonic=lambda: 0.0)
    assert ports == [(("192.0.2.4", 53), 1), (("192.0.2.3", 80), 1)]
    tracker = network.NetworkTracker(fail_threshold=1)
    net, routers, _, _ = tracker.evaluate(probe)
    assert routers["total"] == routers["online"] == 1 and routers["r4"] == "unknown"
    assert net["gw"] == net["inet"] == "unknown"
    absent = network.poll_targets([], {}, now + 70, connect=mock_connect)
    net, routers, _, _ = tracker.evaluate(absent)
    assert net["err"] == "unavailable" and routers is None
    assert len(ports) == 2


@pytest.mark.parametrize("name", (
    "backup/cgdn1-backup.uc", "nas/cgdn1-nas.uc", "network/cgdn1-net.uc",
    "transmission/cgdn1-transmission.uc", "dashboard/router/http.uc", "dashboard/router/control.uc",
))
def test_adapter_source_parses_and_requires_local_configuration(name):
    node = shutil.which("node")
    assert node, "Node is required for source syntax checks"
    text = (ROOT / "integrations" / name).read_text(encoding="utf-8")
    result = subprocess.run([node, "--check", "--input-type=module"], input=text, text=True,
                            encoding="utf-8", capture_output=True)
    assert result.returncode == 0, result.stderr
    if name.endswith("http.uc"):
        assert "REMOTE_USER" in text and "expected_origin" in text
    elif name.endswith("control.uc"):
        assert "control_schema.json" in text
    else:
        assert ".enabled != true" in text
        assert "-h %s -p %d" in text
