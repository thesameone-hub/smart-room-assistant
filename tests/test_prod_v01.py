"""Focused tests for Production Firmware V0.1: multi-mode LED controller, battery auto-off, and config invariants."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
PROD_YAML = ROOT / "cgdn1_prod.yaml"


class _Loader(yaml.SafeLoader):
    pass


def _untagged(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    return loader.construct_mapping(node, deep=True)


_Loader.add_multi_constructor("!", _untagged)


def _load_prod_yaml() -> dict:
    return yaml.load(PROD_YAML.read_text(encoding="utf-8"), Loader=_Loader)


def restored_key_count(cfg: dict) -> int:
    """Physical NVS preference keys the configuration asks ESPHome to restore."""
    restored = 1  # PagePreferences retains the former restoring global's single physical key.
    for domain in ("globals", "number", "select", "datetime", "switch", "light", "text"):
        for entry in cfg.get(domain, []):
            if entry.get("restore_value") in (True, "true"):
                restored += 1
            if str(entry.get("restore_mode", "")).upper().startswith("RESTORE_"):
                restored += 1
    return restored


def test_prod_yaml_safety_and_feature_invariants():
    assert_prod_invariants(_load_prod_yaml())


def assert_prod_invariants(cfg: dict) -> None:
    """Holds for the production YAML and for each merged production profile."""
    # Boot & safety flags
    boot = cfg["cgdn1_boot"]
    assert boot["trial_mode"] is False
    assert boot["preserve_stock"] is False
    assert boot["nvs_read_only"] is False
    assert boot["flash_log"] is False

    # Stock bootloader & partition safety
    esp32 = cfg["esp32"]
    assert esp32["flash_size"] == "4MB"
    assert "partitions" not in esp32
    assert esp32["framework"]["type"] == "esp-idf"
    assert esp32["framework"]["advanced"]["enable_ota_rollback"] is False
    assert esp32["framework"]["advanced"]["ignore_efuse_mac_crc"] is True
    sdk = esp32["framework"]["sdkconfig_options"]
    assert sdk["CONFIG_ESP_WIFI_NVS_ENABLED"] == "n"
    assert sdk["CONFIG_ESP_PHY_CALIBRATION_AND_DATA_STORAGE"] == "n"

    # No factory_reset anywhere
    assert "factory_reset" not in cfg
    for b in cfg.get("button", []):
        assert b.get("platform") != "factory_reset"

    # Native authenticated ESPHome OTA + Safe Mode on RTC RAM + Fallback AP
    otas = cfg["ota"]
    assert any(o.get("platform") == "esphome" and o.get("password") for o in otas)
    assert cfg["preferences"]["rtc_storage"] is True
    assert cfg["safe_mode"]["storage"] == "rtc"
    assert cfg["wifi"]["ap"]["ssid"]
    assert cfg["wifi"]["ap"]["password"]
    assert "captive_portal" in cfg

    # Standalone operation without Home Assistant (no API reboot timeout, SNTP clock)
    assert cfg["api"]["reboot_timeout"] == "0s"
    assert any(t.get("platform") == "sntp" for t in cfg["time"])

    # BLE proxy & BTHome disabled by default
    assert "esp32_ble" not in cfg
    assert "esp32_ble_tracker" not in cfg
    assert "bluetooth_proxy" not in cfg

    # Independent Manual RGB LED + Auto AQI mode + Manual CO2 calibration
    assert any(l.get("platform") == "rgb" and l.get("id") == "manual_led" for l in cfg["light"])
    led_mode = next(s for s in cfg["select"] if s.get("id") == "led_mode")
    assert led_mode["options"] == ["Auto AQI", "Manual", "Off"]
    assert any(b.get("id") == "co2_frc_button" for b in cfg["button"])

    # Disciplined NVS preference budget (<= 24 restored keys vs 171 available hardware entries)
    ui_prefs = next(g for g in cfg["globals"] if g.get("id") == "ui_prefs")
    assert ui_prefs["type"] == "cgdn1_display::PagePreferences" and not ui_prefs.get("restore_value")
    restored = restored_key_count(cfg)
    assert restored <= 24, f"NVS restored key budget exceeded: {restored} > 24"


def test_led_controller_and_battery_auto_off_cpp(tmp_path):
    cxx = shutil.which("g++") or shutil.which("clang++") or shutil.which("c++")
    if not cxx:
        pytest.skip("no host C++ compiler on PATH")
    harness = tmp_path / "test_prod_cpp.cpp"
    harness.write_text(
        r"""
#include <cassert>
#include <cmath>
#include "led_controller.h"
#include "battery_auto_off.h"

static bool near(float a, float b) { return std::fabs(a - b) < 1e-4f; }

int main() {
  // 1. Auto AQI mode matches stock green for PM2.5 = 10 and respects brightness scaling
  cgdn1_led::Controller ctrl;
  cgdn1_led::ControllerInputs ci;
  ci.mode = cgdn1_led::LedMode::AUTO_AQI;
  ci.auto_brightness = 1.0f;
  ci.auto_in.display_on = true;
  ci.auto_in.sensor = cgdn1_led::SENSOR_PM25;
  ci.auto_in.value = 10.0f;
  auto out_full = ctrl.tick(ci);
  auto stock_green = cgdn1_led::duty(cgdn1_led::GREEN);
  assert(near(out_full.r, stock_green.r / 1024.0f));
  assert(near(out_full.g, stock_green.g / 1024.0f));
  assert(near(out_full.b, stock_green.b / 1024.0f));

  ci.auto_brightness = 0.5f;
  auto out_half = ctrl.tick(ci);
  assert(near(out_half.g, out_full.g * 0.5f));
  assert(ctrl.configure_colour(0,0xff0000,true));
  assert(!ctrl.configure_colour(0,0xff0000,true));
  assert(near(ctrl.tick(ci).r,0.5f) && ctrl.auto_colour() == cgdn1_led::GREEN);
  assert(ctrl.configure_colour(4,0x0000ff,true));
  ci.session_colour = 4;
  assert(near(ctrl.tick(ci).b,0.5f));
  ci.critical_environment = true;
  assert(near(ctrl.tick(ci).r,0.5f));
  assert(ctrl.configure_behaviour(1,2,2,50));
  ci.environment_colour = 0;
  ci.critical_environment = false;
  ci.quiet_hours = true;
  ci.tick_ms = 0;
  assert(near(ctrl.tick(ci).r,0.25f));
  ci.tick_ms = 1200;
  assert(near(ctrl.tick(ci).r,0.05f));
  ci.tick_ms = 7200;
  assert(near(ctrl.tick(ci).r,0.25f));
  ci.critical_environment = true;  // urgent alerts ignore effects and quiet-hours dimming
  ci.tick_ms = 1200;
  assert(near(ctrl.tick(ci).r,0.5f));
  ci.critical_environment = false;

  // 2. Manual mode works independently even when OLED display is off
  ci.mode = cgdn1_led::LedMode::MANUAL;
  ci.auto_in.display_on = false;
  ci.manual = {true, 0.2f, 0.4f, 0.8f};
  auto out_man = ctrl.tick(ci);
  assert(near(out_man.r, 0.2f) && near(out_man.g, 0.4f) && near(out_man.b, 0.8f));

  // 3. OTA white ALWAYS overrides Manual and Off modes
  ci.mode = cgdn1_led::LedMode::OFF;
  ci.auto_in.ota = true;
  auto out_ota = ctrl.tick(ci);
  auto stock_white = cgdn1_led::duty(cgdn1_led::WHITE);
  assert(near(out_ota.r, stock_white.r / 1024.0f));
  assert(near(out_ota.b, stock_white.b / 1024.0f));

  // 4. Powering off ALWAYS forces LED off (even during OTA)
  ci.auto_in.powering_off = true;
  auto out_off = ctrl.tick(ci);
  assert(near(out_off.r, 0.0f) && near(out_off.g, 0.0f) && near(out_off.b, 0.0f));

  // 5. Battery auto-off policy
  cgdn1_battery::AutoOffInputs aoi;
  aoi.timeout_min = 0;
  aoi.usb_present = false;
  aoi.power_off_armed = true;
  aoi.idle_ms = 99999999u;
  assert(!cgdn1_battery::should_auto_power_off(aoi));  // disabled

  aoi.timeout_min = 10;
  aoi.usb_present = true;
  assert(!cgdn1_battery::should_auto_power_off(aoi));  // never on USB

  aoi.usb_present = false;
  aoi.ota_active = true;
  assert(!cgdn1_battery::should_auto_power_off(aoi));  // never during OTA

  aoi.ota_active = false;
  aoi.touch_active = true;
  assert(!cgdn1_battery::should_auto_power_off(aoi));  // never while touched

  aoi.touch_active = false;
  aoi.idle_ms = 599999u;
  assert(!cgdn1_battery::should_auto_power_off(aoi));  // 1ms short of 10 min

  aoi.idle_ms = 600000u;
  assert(cgdn1_battery::should_auto_power_off(aoi));   // fires at 10 min on battery

  return 0;
}
""",
        encoding="utf-8",
    )
    exe = tmp_path / "test_prod_cpp.exe"
    subprocess.run(
        [
            cxx,
            "-std=c++17",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{ROOT / 'components' / 'cgdn1_led'}",
            f"-I{ROOT / 'components' / 'cgdn1_boot'}",
            str(harness),
            "-o",
            str(exe),
        ],
        check=True,
    )
    subprocess.run([str(exe)], check=True)
