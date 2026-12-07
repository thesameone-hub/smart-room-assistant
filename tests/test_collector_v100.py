"""A1 collector reliability. Shell behaviour against a real broker is covered natively by
tests/fixtures/v100-collector-router.sh."""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_long_running_collector():
    run = subprocess.run([NODE, str(ROOT / "tests/fixtures/v100-collector.cjs")],
                         capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr


def test_subscription_has_no_periodic_timeout():
    script = (ROOT / "integrations/dashboard/router/collector.sh").read_text(encoding="utf-8")
    subscriber = next(line for line in script.splitlines() if "-F '%j'" in line)
    assert " -W " not in subscriber and " -C " not in subscriber
    assert " -E -W 5 " in script, "broker probe keeps loss detection"
