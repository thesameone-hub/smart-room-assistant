"""B1 dashboard correctness. The browser regressions live in fixtures/v100-dashboard-browser.js."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
DASH = ROOT / "integrations" / "dashboard"


def test_dashboard_b1_logic():
    if not shutil.which("node"):
        pytest.skip("node is required for dashboard logic checks")
    subprocess.run(["node", str(ROOT / "tests" / "fixtures" / "v100-dashboard.cjs")], check=True, timeout=60)


def test_action_bars_mark_their_pending_buttons():
    html = (DASH / "index.html").read_text(encoding="utf-8")
    for name in ("display", "page", "lighting", "settings"):
        for action in ("apply", "discard"):
            at = html.index(f'id="{name}-{action}"')
            tag = html[html.rindex("<", 0, at):html.index(">", at)]
            assert "data-pending" in tag, f"{name}-{action}"
    assert html.count('class="action-bar" data-dirty="false"') == 4


def test_no_internal_wording_in_page_text():
    html = (DASH / "index.html").read_text(encoding="utf-8")
    for term in ("V0.4.0", "V0.5.0", "/api/", "Authoritative", "gateway", "telemetry"):
        assert term not in html, term


def test_served_assets_stay_within_router_limit():
    from tests.test_dashboard_assets import (
        test_single_asset_size_within_router_limit,
        test_total_served_assets_within_budget,
    )
    test_single_asset_size_within_router_limit()
    test_total_served_assets_within_budget()
