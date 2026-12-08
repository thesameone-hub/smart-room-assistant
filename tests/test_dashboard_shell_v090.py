import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "integrations" / "dashboard"


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_shell_routing_and_health_model():
    subprocess.run(["node", str(ROOT / "tests" / "fixtures" / "v090-shell.cjs")], check=True)


def test_every_script_is_served_by_both_servers():
    scripts = re.findall(r'<script src="/([^"]+)"', (WEB / "index.html").read_text(encoding="utf-8"))
    router = (WEB / "router" / "http.uc").read_text(encoding="utf-8")
    fixture = (WEB / "backend.py").read_text(encoding="utf-8")
    assert "dashboard-shell.js" in scripts
    for name in scripts:
        assert f"'/{name}': ['{name}'" in router, name
        assert f'"/{name}": ("{name}"' in fixture, name


def test_markup_stays_csp_clean_and_ids_unique():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"<style|\sstyle=|\son[a-z]+=|<script>(?!</script>)", html)
    ids = re.findall(r'\sid="([^"]+)"', html)
    assert len(ids) == len(set(ids))
    assert html.count("data-destination=") == 8
