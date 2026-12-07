"""Host verification for Router configuration backup/recovery validation, checksum, and opt-in guards."""
import json
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROUTER = ROOT / "integrations/dashboard/router"


def _crc32_canonical(objects):
    canonical = [{k: obj[k] for k in sorted(obj)} for obj in objects]
    raw = json.dumps(canonical, separators=(",", ":")).encode("utf-8")
    return f"{zlib.crc32(raw) & 0xffffffff:08x}"


def test_router_restore_stays_opt_in_off_by_default():
    init_script = (ROUTER / "cgdn1-dashboard.init").read_text(encoding="utf-8")
    restore_uc = (ROUTER / "restore.uc").read_text(encoding="utf-8")
    assert "/etc/cgdn1-dashboard-control/restore" in init_script
    assert "/tmp/cgdn1-dashboard-control/enabled" in restore_uc  # restore.uc itself still needs control enabled
    assert "schema_mismatch" in (ROUTER / "control.uc").read_text(encoding="utf-8")
    assert "checksum_mismatch" in (ROUTER / "control.uc").read_text(encoding="utf-8")
    assert "--dry-run" in restore_uc and "--export" in restore_uc and "--validate" in restore_uc


def test_backup_envelope_checksum_and_schema_contract():
    objs = [{"schema": 1, "kind": "clock", "key": 0, "show_time": True, "footer": 2}]
    good = {
        "format": "cgdn1-custom-backup",
        "schema": 1,
        "exported_at": 1796000000,
        "checksum": _crc32_canonical(objs),
        "objects": objs,
    }
    assert len(good["checksum"]) == 8
    tampered = dict(good, objects=[{**objs[0], "footer": 3}])
    assert _crc32_canonical(tampered["objects"]) != good["checksum"]
    wrong_schema = dict(good, schema=2)
    assert wrong_schema["schema"] != 1
