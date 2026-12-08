"""Pin the ESPHome firmware images + partition table to the stock CGDN1 layout.

Partition CSV and static YAML checks always run; build tests check the last
compiled output of every profile in ALL_TARGETS and skip without one locally
(or fail in CI).
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from cgdn1_image import SLOT_SIZE, check_esp_image, parse_segments, validate_cgdn1_image
from conftest import PUBLIC_PROFILES, require

ROOT = Path(__file__).resolve().parent.parent
ESPHOME_DIR = ROOT
CSV = ESPHOME_DIR / "components" / "cgdn1_boot" / "cgdn1-partitions.csv"

STOCK = {
    "nvs": ("data", "nvs", 0x9000, 0x4000),
    "otadata": ("data", "ota", 0xD000, 0x2000),
    "phy_init": ("data", "phy", 0xF000, 0x1000),
    "ota_0": ("app", "ota_0", 0x10000, 0x1E0000),
    "ota_1": ("app", "ota_1", 0x1F0000, 0x1E0000),
    "test": ("app", "test", 0x3D0000, 0x23000),
    "factory_nvs": ("data", "nvs", 0x3F3000, 0x4000),
    "nvs_keys": ("data", "nvs_keys", 0x3F7000, 0x1000),
    "minvs": ("data", "0xfe", 0x3F8000, 0x4000),
}

# (build directory, YAML). The ESPHome name differs from the directory only for the MQTT profile.
ALL_TARGETS = [
    ("cgdn1", "cgdn1.yaml"),
    ("cgdn1-trial", "cgdn1_trial.yaml"),
    ("cgdn1-prod", "cgdn1_prod.yaml"),
    ("cgdn1-prod-mqtt", "cgdn1_prod_mqtt.yaml"),
]
SDKCONFIG_NAMES = {"cgdn1-prod-mqtt": "cgdn1-prod"}

# A job that builds one upstream variant names it here. Unset means every build is required.
_ONLY = os.environ.get("CGDN1_IMAGE_TARGETS", "").split()
if unknown := set(_ONLY) - {name for name, _ in ALL_TARGETS}:
    raise ValueError(f"unknown CGDN1_IMAGE_TARGETS: {sorted(unknown)}")
TARGETS = [t for t in ALL_TARGETS if not _ONLY or t[0] in _ONLY]


def pytest_generate_tests(metafunc):
    if "image_build" not in metafunc.fixturenames:
        return
    names = [name for name, _ in TARGETS]
    chosen = metafunc.config.getoption("--public-profile")
    if chosen and not _ONLY:
        by_yaml = {yaml_name: name for name, yaml_name in ALL_TARGETS}
        names = [by_yaml[PUBLIC_PROFILES[profile]] for profile in dict.fromkeys(chosen)]
    metafunc.parametrize("image_build", names, indirect=True)


@pytest.fixture
def image_build(request):
    paths = _build_paths(request.param)
    for kind in ("image", "sdkconfig", "csv"):
        require(paths[kind].is_file(), f"{paths[kind]} missing; compile {request.param} first")
    return paths


def _build_paths(target: str) -> dict[str, Path]:
    build = ESPHOME_DIR / ".esphome" / "build" / target
    return {
        "build": build,
        "image": build / "build" / "firmware.ota.bin",
        "sdkconfig": build / f"sdkconfig.{SDKCONFIG_NAMES.get(target, target)}",
        "csv": build / "partitions.csv",
    }

def parse_csv(path=CSV):
    rows = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, typ, sub, off, size = [f.strip() for f in line.split(",")[:5]]
        rows[name] = (typ, sub, int(off, 0), int(size, 0))
    return rows


def test_partition_table_matches_stock():
    assert parse_csv() == STOCK


def test_ota_0_fits_slot():
    typ, sub, off, size = parse_csv()["ota_0"]
    assert size <= SLOT_SIZE


def test_build_used_stock_partition_table(image_build):
    built_csv = image_build["csv"]
    assert parse_csv(built_csv) == STOCK


def _read_sdkconfig(image_build) -> dict[str, str]:
    sdk_path = image_build["sdkconfig"]
    opts = {}
    for line in sdk_path.read_text(encoding="utf-8").splitlines():
        if m := re.fullmatch(r"(CONFIG_\w+)=(.*)", line):
            opts[m[1]] = m[2]
        elif m := re.fullmatch(r"# (CONFIG_\w+) is not set", line):
            opts[m[1]] = "n"
    return opts


@pytest.mark.parametrize(
    "key,want",
    [
        # The stock 4.0.3 bootloader has no rollback: an image that expects it is never confirmed.
        ("CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE", "n"),
        # NVS still holds stock's WiFi/MQTT/HomeKit config (stock stays in the other slot).
        ("CONFIG_ESP_WIFI_NVS_ENABLED", "n"),
        ("CONFIG_ESP_PHY_CALIBRATION_AND_DATA_STORAGE", "n"),
        ("CONFIG_ESPTOOLPY_FLASHMODE_DIO", "y"),
        ("CONFIG_ESPTOOLPY_FLASHFREQ_80M", "y"),
        ("CONFIG_ESPTOOLPY_FLASHSIZE_4MB", "y"),
        ("CONFIG_PARTITION_TABLE_CUSTOM", "y"),
        ("CONFIG_ESP_MAC_IGNORE_MAC_CRC_ERROR", "y"),
    ],
)
def test_sdkconfig_keeps_stock_safe(image_build, key, want):
    assert _read_sdkconfig(image_build).get(key, "n") == want


def test_image_fits_ota_0(image_build):
    img = image_build["image"]
    assert img.stat().st_size <= SLOT_SIZE


def test_image_structure_and_header(image_build):
    img = image_build["image"]
    data = img.read_bytes()
    facts = validate_cgdn1_image(data)
    assert facts["segments"] <= 8, "9+ segment images hang the stock OTA commit-verify at 99%"
    assert data[12:14] == b"\x00\x00", "chip id must be 0 (ESP32)"
    assert data[23] == 1, "hash-appended byte must be set"
    assert facts["flash_mode"] == "DIO"
    assert facts["flash_freq"] == "80m"
    assert facts["flash_size"] == "4MB"
    assert facts["extra_bytes"] == 0


def test_image_header_via_esptool(image_build):
    img = image_build["image"]
    out = subprocess.run([sys.executable, "-m", "esptool", "image-info", str(img)],
                         capture_output=True, text=True, check=True).stdout
    assert "Detected image type: ESP32" in out
    assert re.search(r"Flash mode:\s*DIO", out)
    assert re.search(r"Flash freq:\s*80m", out)
    assert re.search(r"Flash size:\s*4MB", out)
    assert re.search(r"Validation hash: [0-9a-f]{64} \(valid\)", out)


def test_load_regions_safe_for_old_bootloader(image_build):
    """The 4.0.3 bootloader loads RAM segments itself; overlap with its own area would crash it."""
    img = image_build["image"]
    segs = parse_segments(img.read_bytes())
    assert segs
    for addr, length in segs:
        end = addr + length
        if 0x40080000 <= addr <= 0x400BFFFF:
            assert end < 0x400A0000, f"IRAM segment {addr:#x}+{length:#x} ends past 0x400A0000"
        if 0x3FFAE000 <= addr <= 0x3FFFFFFF:
            assert end < 0x3FFE0000, f"DRAM segment {addr:#x}+{length:#x} reaches 0x3FFE0000"


@pytest.mark.parametrize("yaml_name", [*(yaml_name for _, yaml_name in ALL_TARGETS), "packages/prod_mqtt.yaml"])
def test_yaml_does_not_enable_sram1_as_iram(yaml_name):
    assert "sram1_as_iram" not in (ESPHOME_DIR / yaml_name).read_text(encoding="utf-8").lower()
