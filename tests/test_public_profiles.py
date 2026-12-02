"""Validate the exact production YAML profiles with the installed ESPHome."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from conftest import PUBLIC_PROFILES

ROOT = Path(__file__).resolve().parents[1]


class Loader(yaml.SafeLoader):
    pass


def plain_tag(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    return loader.construct_mapping(node, deep=True)


Loader.add_multi_constructor("!", plain_tag)


@pytest.mark.parametrize("profile", PUBLIC_PROFILES)
def test_public_profile_config(profile):
    yaml_name = PUBLIC_PROFILES[profile]
    result = subprocess.run([sys.executable, "-m", "esphome", "config", yaml_name], cwd=ROOT,
                            text=True, encoding="utf-8", capture_output=True,
                            env=os.environ | {"PYTHONUTF8": "1"})
    assert result.returncode == 0, f"{yaml_name} config did not validate"
    cfg = yaml.load(result.stdout, Loader)
    assert cfg["api"]["reboot_timeout"] == "0s"
    assert cfg["web_server"]["ota"] in (False, "false")
    assert cfg["web_server"]["auth"]["type"] == "digest"
    assert cfg["web_server"]["auth"]["username"] and cfg["web_server"]["auth"]["password"]
    assert cfg["time"][0]["platform"] == "sntp"
    assert cfg["substitutions"]["timezone"] == "UTC"
    assert "esp32_ble_tracker" not in cfg and "bluetooth_proxy" not in cfg
    assert cfg["safe_mode"]["storage"] == "rtc"
    prefs = next(entry for entry in cfg["globals"] if entry["id"] == "ui_prefs")
    assert prefs["type"] == "cgdn1_display::PagePreferences" and not prefs["restore_value"]
    keys = 1
    for kind in ("globals", "number", "select", "datetime", "switch", "light", "text"):
        for entry in cfg.get(kind, []):
            keys += entry.get("restore_value") is True
            keys += str(entry.get("restore_mode", "")).startswith("RESTORE_")
    assert keys <= 24

    if profile == "standalone":
        assert "mqtt" not in cfg
    else:
        assert cfg["mqtt"]["reboot_timeout"] == "0s"
        assert cfg["mqtt"]["broker"] and cfg["mqtt"]["username"] and cfg["mqtt"]["password"]
