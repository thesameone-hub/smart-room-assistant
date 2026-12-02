"""Tests for NVS/flash protection, stock preservation profile, raw RO scanner, and ELF symbols."""
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from conftest import PUBLIC_PROFILES

ROOT = Path(__file__).resolve().parent.parent
BOOT_DIR = ROOT / "components" / "cgdn1_boot"


class _Loader(yaml.SafeLoader):
    pass


def _untagged(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    return loader.construct_mapping(node, deep=True)


_Loader.add_multi_constructor("!", _untagged)


def _load_cgdn1_boot_module():
    spec = importlib.util.spec_from_file_location("cgdn1_boot_init", BOOT_DIR / "__init__.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def _base_valid_full_cfg():
    return {
        "esp32": {
            "flash_size": "4MB",
            "framework": {
                "type": "esp-idf",
                "advanced": {
                    "enable_ota_rollback": False,
                    "ignore_efuse_mac_crc": True,
                },
                "sdkconfig_options": {
                    "CONFIG_ESPTOOLPY_FLASHMODE_DIO": "y",
                    "CONFIG_ESPTOOLPY_FLASHFREQ_80M": "y",
                    "CONFIG_ESPTOOLPY_FLASHSIZE_4MB": "y",
                    "CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE": "n",
                    "CONFIG_ESP_WIFI_NVS_ENABLED": "n",
                    "CONFIG_ESP_PHY_CALIBRATION_AND_DATA_STORAGE": "n",
                },
            },
        }
    }


def _base_boot_cfg(**overrides):
    cfg = {
        "trial_mode": False,
        "nvs_read_only": False,
        "preserve_stock": False,
        "hold_power_latch": False,
        "low_battery_cutoff": False,
        "sensor_bus_recovery": False,
        "flash_log": False,
    }
    cfg.update(overrides)
    return cfg


def _run_final_validate(full_cfg, boot_cfg):
    import esphome.final_validate as fv

    mod = _load_cgdn1_boot_module()
    token = fv.full_config.set(full_cfg)
    try:
        return mod._final_validate(boot_cfg)
    finally:
        fv.full_config.reset(token)


def test_final_validate_accepts_safe_configs():
    res = _run_final_validate(
        _base_valid_full_cfg(),
        _base_boot_cfg(trial_mode=True, nvs_read_only=True, preserve_stock=True),
    )
    assert res["nvs_read_only"] is True
    assert res["preserve_stock"] is True

    # Browser UI with OTA explicitly disabled is permitted under preserve_stock
    cfg_ws = _base_valid_full_cfg()
    cfg_ws["web_server"] = {"port": 80, "ota": False}
    res2 = _run_final_validate(cfg_ws, _base_boot_cfg(preserve_stock=True))
    assert res2["preserve_stock"] is True


@pytest.mark.parametrize(
    "mutation",
    [
        lambda f, b: f.update({"factory_reset": {}}),
        lambda f, b: f.update({"button": [{"platform": "factory_reset", "name": "Reset"}]}),
        lambda f, b: f.update({"switch": [{"platform": "factory_reset", "name": "Reset"}]}),
        lambda f, b: f["esp32"].update({"partitions": "custom.csv"}),
        lambda f, b: f["esp32"].update({"flash_size": "8MB"}),
        lambda f, b: f["esp32"]["framework"]["advanced"].update({"enable_ota_rollback": True}),
        lambda f, b: f["esp32"]["framework"]["advanced"].update({"ignore_efuse_mac_crc": False}),
        lambda f, b: f["esp32"]["framework"]["sdkconfig_options"].update({"CONFIG_ESP_WIFI_NVS_ENABLED": "y"}),
        lambda f, b: f["esp32"]["framework"]["sdkconfig_options"].update(
            {"CONFIG_ESP_PHY_CALIBRATION_AND_DATA_STORAGE": "y"}
        ),
        lambda f, b: b.update({"trial_mode": True, "hold_power_latch": True}),
        lambda f, b: b.update({"nvs_read_only": True, "flash_log": True}),
        lambda f, b: (b.update({"nvs_read_only": True}), f.update({"globals": [{"id": "g1", "restore_value": True}]})),
        lambda f, b: (
            b.update({"nvs_read_only": True}),
            f.update({"switch": [{"id": "s1", "restore_mode": "RESTORE_DEFAULT_ON"}]}),
        ),
        # Stock-preservation mode rejections (Section C)
        lambda f, b: (b.update({"preserve_stock": True}), f.update({"ota": [{"platform": "esphome"}]})),
        lambda f, b: (b.update({"preserve_stock": True}), f.update({"captive_portal": {}})),
        lambda f, b: (b.update({"preserve_stock": True}), f.update({"update": [{"platform": "http_request"}]})),
        lambda f, b: (b.update({"preserve_stock": True}), f.update({"web_server": {"port": 80}})),
        lambda f, b: (b.update({"preserve_stock": True}), f.update({"web_server": {"port": 80, "ota": True}})),
        lambda f, b: b.update({"preserve_stock": True, "flash_log": True}),
    ],
    ids=[
        "top_level_factory_reset",
        "button_factory_reset",
        "switch_factory_reset",
        "custom_partitions",
        "wrong_flash_size",
        "ota_rollback_enabled",
        "missing_ignore_mac_crc",
        "wifi_nvs_enabled",
        "phy_nvs_enabled",
        "hold_latch_with_trial",
        "flash_log_with_nvs_ro",
        "restore_value_with_nvs_ro",
        "restore_mode_with_nvs_ro",
        "preserve_stock_rejects_ota",
        "preserve_stock_rejects_captive_portal",
        "preserve_stock_rejects_update_entity",
        "preserve_stock_rejects_web_server_default_ota",
        "preserve_stock_rejects_web_server_ota_true",
        "preserve_stock_rejects_flash_log",
    ],
)
def test_final_validate_rejects_unsafe_configs(mutation):
    import esphome.config_validation as cv

    full_cfg = _base_valid_full_cfg()
    boot_cfg = _base_boot_cfg()
    mutation(full_cfg, boot_cfg)
    with pytest.raises(cv.Invalid):
        _run_final_validate(full_cfg, boot_cfg)


def test_nvs_guard_source_protects_all_stock_partitions():
    hdr = (BOOT_DIR / "nvs_guard.h").read_text(encoding="utf-8")
    cpp = (BOOT_DIR / "nvs_guard.cpp").read_text(encoding="utf-8")
    for part in ('"nvs"', '"factory_nvs"', '"nvs_keys"', '"minvs"'):
        assert part in hdr
    for addr in ("0x009000u", "0x3D0000u", "0x3F3000u", "0x3F7000u", "0x3F8000u", "0x010000u", "0x1F0000u"):
        assert addr in hdr
    for sym in (
        "__wrap_nvs_flash_erase",
        "__wrap_nvs_flash_erase_partition",
        "__wrap_nvs_flash_erase_partition_ptr",
        "__wrap_esp_partition_write",
        "__wrap_esp_partition_write_raw",
        "__wrap_esp_partition_erase_range",
        "__wrap_nvs_flash_init",
        "__wrap_nvs_flash_init_partition",
        "__wrap_nvs_flash_init_partition_ptr",
        "__wrap_nvs_open",
        "__wrap_nvs_open_from_partition",
    ):
        assert sym in cpp


def test_nvs_guard_and_ro_scanner_cpp_unit_tests(tmp_path):
    cxx = shutil.which("g++") or shutil.which("clang++") or shutil.which("c++")
    if not cxx:
        pytest.skip("no host C++ compiler (g++/clang++/c++) on PATH for native nvs_guard/nvs_ro_scan harness")
    harness = tmp_path / "test_nvs_guard.cpp"
    harness.write_text(
        r"""
#include <cassert>
#include <cstring>
#include <vector>
#include "nvs_guard.h"
#include "nvs_ro_scan.h"

static void write_u32(uint8_t *p, uint32_t v) {
  p[0] = v & 0xFF;
  p[1] = (v >> 8) & 0xFF;
  p[2] = (v >> 16) & 0xFF;
  p[3] = (v >> 24) & 0xFF;
}

static void make_page(uint8_t *sec, uint32_t state, uint32_t seq, uint8_t ver,
                      size_t written_entries, size_t namespaces, bool corrupt_crc = false) {
  std::memset(sec, 0xFF, cgdn1_nvs::RAW_SECTOR_SIZE);
  if (state == cgdn1_nvs::PAGE_STATE_UNINITIALIZED) return;
  write_u32(sec + 0, state);
  write_u32(sec + 4, seq);
  sec[8] = ver;
  uint32_t crc = cgdn1_nvs::rom_crc32_le(0xFFFFFFFFu, sec + 4, 24);
  if (corrupt_crc) crc ^= 1u;
  write_u32(sec + 28, crc);

  for (size_t i = 0; i < written_entries; ++i) {
    uint8_t *word_ptr = sec + cgdn1_nvs::RAW_BITMAP_OFFSET + (i / 16u) * 4u;
    uint32_t w = cgdn1_nvs::read_u32_le(word_ptr);
    w &= ~(0x3u << ((i % 16u) * 2u));
    w |= (static_cast<uint32_t>(cgdn1_nvs::ENTRY_STATE_WRITTEN) << ((i % 16u) * 2u));
    write_u32(word_ptr, w);

    uint8_t *entry = sec + cgdn1_nvs::RAW_DATA_OFFSET + i * cgdn1_nvs::RAW_ENTRY_SIZE;
    if (i < namespaces) {
      entry[0] = cgdn1_nvs::NVS_NS_INDEX;
      entry[1] = cgdn1_nvs::NVS_ITEM_TYPE_U8;
    } else {
      entry[0] = 1;  // regular item in ns 1
      entry[1] = 0x21;  // string
    }
  }
}

int main() {
  using namespace cgdn1_nvs;

  // 1. NVS erase/init/open policy
  assert(should_block_nvs_erase_name(nullptr));
  assert(should_block_nvs_erase_name(""));
  assert(should_block_nvs_erase_name("nvs"));
  assert(should_block_nvs_erase_name("factory_nvs"));
  assert(should_block_nvs_erase_name("nvs_keys"));
  assert(should_block_nvs_erase_name("minvs"));
  assert(!should_block_nvs_erase_name("scratch_nvs"));

  assert(should_block_nvs_erase_ptr("custom", 0x9000, 0x1000));
  assert(should_block_nvs_erase_ptr("custom", 0x3D1000, 0x1000));
  assert(should_block_nvs_erase_ptr("custom", 0x3F3000, 0x4000));
  assert(!should_block_nvs_erase_ptr("scratch", 0x3E3000, 0x10000));

  assert(should_block_nvs_init_name(true, "nvs"));
  assert(should_block_nvs_init_name(true, nullptr));
  assert(!should_block_nvs_init_name(false, "nvs"));
  assert(should_block_nvs_init_ptr(true, "x", 0x9000, 0x4000));

  assert(should_block_nvs_open(true, "nvs", true));
  assert(!should_block_nvs_open(true, "nvs", false));
  assert(!should_block_nvs_open(false, "nvs", true));

  // 2. Partition-boundary write/erase guard (must always preserve otadata 0xD000+0x2000!)
  assert(!should_block_partition_mutation(true, true, "otadata", 0xD000, 0x1000));
  assert(!should_block_partition_mutation(true, true, "otadata", 0xE000, 0x1000));
  // Trial zero-write blocks nvs writes/erases
  assert(should_block_partition_mutation(true, true, "nvs", 0x9000, 32));
  assert(should_block_partition_mutation(true, false, "unknown", 0xB000, 4096));
  // Permanent (non-RO) allows nvs writes (subject to nvs_flash_erase wrap) but ALWAYS blocks immutable stock regions
  assert(!should_block_partition_mutation(false, false, "nvs", 0x9000, 32));
  assert(should_block_partition_mutation(false, false, "test", 0x3D0000, 4096));
  assert(should_block_partition_mutation(false, false, "test", 0x3D2000, 64));
  assert(should_block_partition_mutation(false, false, "factory_nvs", 0x3F3000, 4096));
  assert(should_block_partition_mutation(false, false, "nvs_keys", 0x3F7000, 4096));
  assert(should_block_partition_mutation(false, false, "minvs", 0x3F8000, 4096));
  // Stock preservation blocks ota_0 and ota_1 writes/erases while permitting otadata
  assert(should_block_partition_mutation(false, true, "ota_0", 0x10000, 4096));
  assert(should_block_partition_mutation(false, true, "ota_1", 0x1F0000, 4096));
  assert(!should_block_partition_mutation(false, false, "ota_1", 0x1F0000, 4096));

  // 3. Pure read-only raw NVS scanner: healthy 4-sector (16 KB) partition
  std::vector<uint8_t> part(4 * RAW_SECTOR_SIZE, 0xFF);
  make_page(part.data() + 0 * RAW_SECTOR_SIZE, PAGE_STATE_FULL, 0, NVS_V2_VERSION, 100, 3);
  make_page(part.data() + 1 * RAW_SECTOR_SIZE, PAGE_STATE_ACTIVE, 1, NVS_V2_VERSION, 40, 2);
  make_page(part.data() + 2 * RAW_SECTOR_SIZE, PAGE_STATE_UNINITIALIZED, 0, NVS_V2_VERSION, 0, 0);
  make_page(part.data() + 3 * RAW_SECTOR_SIZE, PAGE_STATE_UNINITIALIZED, 0, NVS_V2_VERSION, 0, 0);
  std::vector<uint8_t> snapshot = part;
  RawScanStats s = scan_raw_partition(part.data(), part.size());
  assert(part == snapshot);  // guaranteed zero mutation
  assert(s.valid && !s.has_anomalies());
  assert(s.sectors_scanned == 4);
  assert(s.full_pages == 1 && s.active_pages == 1 && s.empty_pages == 2);
  assert(s.used_entries == 140);
  assert(s.total_entries == 504);
  assert(s.free_entries == 364);
  assert(s.available_entries == 238);  // 364 - 126 GC reserve
  assert(s.namespace_count == 5);

  // 4. Full partition (0 free entries -> available_entries == 0, no crash/underflow)
  for (size_t i = 0; i < 4; ++i)
    make_page(part.data() + i * RAW_SECTOR_SIZE, PAGE_STATE_FULL, static_cast<uint32_t>(i), NVS_V2_VERSION, 126, 1);
  s = scan_raw_partition(part.data(), part.size());
  assert(s.valid && s.used_entries == 504 && s.free_entries == 0 && s.available_entries == 0);

  // 5. Corrupt CRC + FREEING mid-GC + dirty UNINITIALIZED page -> flagged as anomalies, never crashes
  make_page(part.data() + 0 * RAW_SECTOR_SIZE, PAGE_STATE_ACTIVE, 0, NVS_V2_VERSION, 10, 1, true);
  make_page(part.data() + 1 * RAW_SECTOR_SIZE, PAGE_STATE_FREEING, 1, NVS_V2_VERSION, 20, 1, false);
  make_page(part.data() + 2 * RAW_SECTOR_SIZE, PAGE_STATE_UNINITIALIZED, 0, NVS_V2_VERSION, 0, 0);
  part[2 * RAW_SECTOR_SIZE + 128] = 0x55;  // non-0xFF in uninitialized page -> corrupt
  make_page(part.data() + 3 * RAW_SECTOR_SIZE, PAGE_STATE_ACTIVE, 2, 0xFD, 5, 1, false);  // newer incompatible ver
  s = scan_raw_partition(part.data(), part.size());
  assert(s.valid && s.has_anomalies());
  assert(s.corrupt_pages == 2);
  assert(s.freeing_pages == 1);
  assert(s.incompatible_pages == 1);
  assert(s.available_entries == 0);  // incompatible version forces 0 available

  // 6. CapacityAssessment threshold + anomaly gating
  CapacityAssessment ca{};
  ca.valid = true;
  ca.available_entries = 200;
  assert(ca.safe_for_esphome_writes());
  ca.corrupt_pages = 1;
  assert(!ca.safe_for_esphome_writes());
  return 0;
}
""",
        encoding="utf-8",
    )
    exe = tmp_path / ("test_nvs_guard.exe" if sys.platform == "win32" else "test_nvs_guard")
    subprocess.run([cxx, "-std=c++17", "-Wall", "-Wextra", f"-I{BOOT_DIR}", str(harness), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)


@pytest.mark.parametrize("yaml_name", PUBLIC_PROFILES.values())
def test_production_source_retains_nvs_and_ota_guards(yaml_name):
    for name in {yaml_name, "cgdn1_prod.yaml"}:
        source = (ROOT / name).read_text(encoding="utf-8")
        assert not re.search(r"(?m)^\s*(?:platform:\s*)?factory_reset\s*:", source)
        assert "enable_ota_rollback: true" not in source
    base = (ROOT / "cgdn1_prod.yaml").read_text(encoding="utf-8")
    assert re.search(r"(?m)^\s*storage:\s*rtc\s*$", base)
    assert 'CONFIG_ESP_WIFI_NVS_ENABLED: "n"' in base
    assert 'CONFIG_ESP_PHY_CALIBRATION_AND_DATA_STORAGE: "n"' in base


WRAPPED = {
    "nvs_flash_erase", "nvs_flash_erase_partition", "nvs_flash_erase_partition_ptr",
    "esp_partition_write", "esp_partition_write_raw", "esp_partition_erase_range",
}


def test_public_build_links_all_flash_guards(public_build):
    from elftools.elf.elffile import ELFFile

    with public_build["elf"].open("rb") as file:
        elf = ELFFile(file)
        symbols = elf.get_section_by_name(".symtab")
        assert symbols is not None
        functions = {sym.name: sym["st_size"] for sym in symbols.iter_symbols()
                     if sym["st_shndx"] != "SHN_UNDEF" and sym["st_info"]["type"] == "STT_FUNC"}
        assert not any("factory_reset" in name.lower() for name in functions)
        for name in WRAPPED:
            assert functions.get("__wrap_" + name, 0) > 0, f"unlinked wrapper: {name}"

        dram = sum(section["sh_size"] for section in elf.iter_sections()
                   if section.name in (".dram0.data", ".dram0.bss", ".noinit"))
        assert 0 < dram <= 180736
        text = elf.get_section_by_name(".iram0.text")
        assert text is not None and text["sh_addr"] + text["sh_size"] < 0x400A0000

    link_map = public_build["map"].read_text(encoding="utf-8", errors="replace")
    assert "Cross Reference Table" in link_map
    crossrefs = link_map.split("Cross Reference Table", 1)[1]
    for name in WRAPPED:
        assert re.search(rf"(?m)^__wrap_{name}\s+.*nvs_guard\.cpp\.obj", crossrefs), name
        definition = re.search(rf"(?m)^{name}\s+\S+\n((?:[ \t]+\S+\n)*)", crossrefs)
        if definition:
            assert all("nvs_guard.cpp.obj" in line for line in definition[1].splitlines()), name

    cache = public_build["cmake_cache"].read_text(encoding="utf-8")
    objdump = re.search(r"(?m)^CMAKE_OBJDUMP:FILEPATH=(.+)$", cache)
    assert objdump and Path(objdump[1]).is_file(), "missing IDF objdump"
    disasm = subprocess.run([objdump[1], "-d", "--demangle", str(public_build["elf"])],
                            capture_output=True, text=True, check=True).stdout
    opened = re.search(r"<esphome::esp32::ESP32Preferences::open\(\)>:\n(.*?)(?=\n[0-9a-f]+ <|\Z)",
                       disasm, re.DOTALL)
    assert opened and "<__wrap_nvs_flash_erase>" in opened[1]
    assert "<nvs_flash_erase>" not in opened[1]
