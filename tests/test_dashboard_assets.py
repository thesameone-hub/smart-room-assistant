"""Served dashboard asset size gates aligned with OpenWrt http.uc limits."""
from pathlib import Path

ROOT = Path(__file__).parents[1]
DASH = ROOT / "integrations" / "dashboard"
SERVED_SUFFIXES = {".js", ".css", ".html", ".svg"}

# http.uc reads at most 131,072 bytes per static asset.
MAX_SINGLE_ASSET_BYTES = 131_072
MAX_PREVIEW_JS_BYTES = 65_536
# Total served dashboard bundle budget for OpenWrt /usr/share/cgdn1-dashboard.
# Raised from 655,360 B (+16 KiB) for compact Transmission failure details and acknowledgement UI.
MAX_TOTAL_ASSETS_BYTES = 671_744


def served_size(path):
    # Bytes as deployed (Unix line endings), whatever the checkout's line-ending conversion did.
    return len(path.read_bytes().replace(b"\r\n", b"\n"))


def served_assets():
    return sorted(p for p in DASH.iterdir() if p.is_file() and p.suffix in SERVED_SUFFIXES)


def test_single_asset_size_within_router_limit():
    for path in served_assets():
        assert served_size(path) < MAX_SINGLE_ASSET_BYTES, f"{path.name}: {served_size(path)} B"
    assert served_size(DASH / "preview.js") < MAX_PREVIEW_JS_BYTES


def test_total_served_assets_within_budget():
    total = sum(served_size(path) for path in served_assets())
    assert total <= MAX_TOTAL_ASSETS_BYTES, f"total served assets {total} B > {MAX_TOTAL_ASSETS_BYTES} B"
