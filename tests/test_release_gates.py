"""Release gates that need no firmware build, plus guards on the CI workflow itself.

None of these say anything about a running device. Largest free block, heap
stability, free NVS entries and physical OLED, LED and sensor behaviour are
acceptance checks on hardware (docs/TESTING.md).
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from conftest import require
from test_prod_v01 import _Loader, assert_prod_invariants, restored_key_count

ROOT = Path(__file__).resolve().parent.parent
CONFIGS = ("cgdn1.yaml", "cgdn1_trial.yaml", "cgdn1_prod.yaml", "cgdn1_prod_mqtt.yaml")


@pytest.mark.parametrize("yaml_name", ["cgdn1_prod.yaml", "cgdn1_prod_mqtt.yaml"])
def test_merged_production_profile_keeps_safety_and_nvs_budget(yaml_name):
    """The MQTT profile merges a package over the base: check what actually compiles."""
    require((ROOT / "secrets.yaml").exists(), "secrets.yaml absent; run tools/ci_secrets.py")
    result = subprocess.run([sys.executable, "-m", "esphome", "config", yaml_name],
                            cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr[-3000:]
    cfg = yaml.load(result.stdout, Loader=_Loader)
    assert_prod_invariants(_typed(cfg))
    assert restored_key_count(cfg) == 24, "a new or removed restored key needs a deliberate review"
    assert ("mqtt" in cfg) == (yaml_name == "cgdn1_prod_mqtt.yaml")
    if "mqtt" in cfg:
        assert cfg["mqtt"]["reboot_timeout"] == "0s"


def _typed(value):
    """`esphome config` may quote booleans that came through substitutions."""
    if isinstance(value, dict):
        return {key: _typed(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_typed(item) for item in value]
    return {"true": True, "false": False}.get(value, value) if isinstance(value, str) else value


def test_ci_secrets_cover_every_reference_and_never_overwrite(tmp_path):
    referenced = set()
    for path in [*ROOT.glob("*.yaml"), *ROOT.glob("packages/*.yaml")]:
        if not path.name.startswith("secrets"):
            referenced |= set(re.findall(r"!secret\s+(\w+)", path.read_text(encoding="utf-8")))
    (tmp_path / "tools").mkdir()
    script = shutil.copy(ROOT / "tools" / "ci_secrets.py", tmp_path / "tools")
    assert subprocess.run([sys.executable, str(script)], capture_output=True).returncode == 0
    written = yaml.safe_load((tmp_path / "secrets.yaml").read_text(encoding="utf-8"))
    assert referenced <= set(written), referenced - set(written)
    before = (tmp_path / "secrets.yaml").read_bytes()
    assert subprocess.run([sys.executable, str(script)], capture_output=True).returncode == 1
    assert (tmp_path / "secrets.yaml").read_bytes() == before


@pytest.mark.parametrize("script", sorted(
    p.relative_to(ROOT).as_posix()
    for d in ("integrations/dashboard/router", "integrations/calendar")
    for p in (ROOT / d).iterdir() if p.suffix in (".sh", ".init")))
def test_router_shell_syntax(script):
    shell = shutil.which("sh")
    require(shell is not None, "sh not found")
    source = (ROOT / script).read_bytes().replace(b"\r\n", b"\n")
    result = subprocess.run([shell, "-n"], input=source, capture_output=True)
    assert result.returncode == 0, result.stderr.decode(errors="replace")


def test_workflow_builds_every_profile_before_the_full_suite():
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    job = workflow["jobs"]["release-gates"]
    steps = job["steps"]
    commands = "\n".join(step.get("run", "") for step in steps)
    for config in CONFIGS:
        assert re.search(rf"^\s*esphome compile {re.escape(config)}\s*$", commands, re.M), config
    assert "CGDN1_IMAGE_TARGETS" not in yaml.safe_dump(job), "the release job must check every build"
    assert "continue-on-error" not in yaml.safe_dump(workflow)
    # The preference recovery rehearsal reads archived revisions.
    checkout = next(s for s in steps if s.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["fetch-depth"] == 0
    assert commands.index("esphome compile cgdn1_prod_mqtt.yaml") < commands.index("pytest")


def test_requirements_pin_every_test_plugin_the_suite_uses():
    """CI installs only requirements.txt: an async test without its plugin fails there, not here."""
    pinned = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    uses_async = any("pytest.mark.asyncio" in p.read_text(encoding="utf-8") for p in (ROOT / "tests").glob("test_*.py"))
    assert not uses_async or re.search(r"^pytest-asyncio==", pinned, re.M)
