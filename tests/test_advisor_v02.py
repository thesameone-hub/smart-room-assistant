"""Tests for Smart Room Assistant V0.2 / V0.2.1: advisor correctness (KI-01), Web UI auth (KI-02), trends, and LED pulse."""
from __future__ import annotations

import re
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


def test_v022_yaml_web_auth_log_off_confirmation_and_advisor():
    cfg = yaml.load(PROD_YAML.read_text(encoding="utf-8"), Loader=_Loader)
    assert re.fullmatch(r"(0\.[3-9]|1\.[0-9])\.\d+(-[a-z0-9.]+)?", cfg["substitutions"]["fw_version"])

    # Local Web UI (v3, offline local assets, Digest Auth enabled, browser log stream OFF, OTA strictly disabled)
    ws = cfg["web_server"]
    assert ws["version"] == 3
    assert ws["local"] is True
    assert ws["log"] is False
    assert ws["ota"] is False
    assert "auth" in ws, "KI-02: web_server must enforce authentication"
    assert ws["auth"]["username"] == "web_username"
    assert ws["auth"]["password"] == "web_password"
    assert ws["auth"]["type"] == "digest"
    assert len(ws["sorting_groups"]) >= 6

    # Native ESPHome API actions for custom OLED messages & outdoor weather/context
    actions = {a["action"] for a in cfg["api"]["actions"]}
    assert "notify_push" in actions
    assert "set_outdoor_context" in actions
    assert "set_outdoor_weather" in actions

    # Confirmation guard for calibration, restart & rollback
    switches = {s["id"] for s in cfg["switch"]}
    assert "maint_armed" in switches
    raw_btns = {b.get("id"): b for b in cfg["button"] if b.get("id")}
    assert raw_btns["raw_restart_btn"]["internal"] is True
    assert raw_btns["raw_safe_mode_btn"]["internal"] is True
    assert "guarded_restart_btn" in raw_btns
    assert "guarded_safe_mode_btn" in raw_btns
    assert "guarded_rollback_btn" in raw_btns

    # Custom OLED message inputs (RAM-only, bounded lengths)
    texts = {t["id"]: t for t in cfg["text"]}
    assert texts["custom_msg_title"]["restore_value"] is False
    assert texts["custom_msg_title"]["max_length"] <= 64
    assert texts["custom_msg_text"]["restore_value"] is False
    assert texts["custom_msg_text"]["max_length"] <= 200

    # Configurable notification behaviour switches & TTL + advisor thresholds
    switches = {s["id"] for s in cfg["switch"]}
    for want in ("notify_enabled", "notify_advisories", "notify_wake", "notify_quiet_night", "notify_led_pulse"):
        assert want in switches
    numbers = {n.get("id") for n in cfg["number"]}
    for want in ("notify_default_ttl", "advisor_pm25_elevated", "advisor_co2_high"):
        assert want in numbers

    # Runtime heap diagnostic sensors (KI-06)
    sensor_ids = {s.get("id") for s in cfg["sensor"] if isinstance(s, dict)}
    for want in ("free_heap_sensor", "min_free_heap_sensor", "largest_free_block_sensor"):
        assert want in sensor_ids

    # Advisor & trend entities
    ts_ids = {t.get("id") for t in cfg["text_sensor"]}
    for want in ("advisor_text", "advisor_severity", "co2_trend_text", "pm25_trend_text", "temp_trend_text", "humi_trend_text", "last_notify_outcome", "oled_status_text"):
        assert want in ts_ids


def test_advisor_correctness_ki01_trends_and_led_pulse_cpp(tmp_path):
    cxx = shutil.which("g++") or shutil.which("clang++") or shutil.which("c++")
    if not cxx:
        pytest.skip("no host C++ compiler on PATH")

    harness = tmp_path / "test_v021_cpp.cpp"
    harness.write_text(
        r"""
#include <cassert>
#include <cmath>
#include <string>
#include "trends.h"
#include "advisor.h"
#include "led_controller.h"

int main() {
  using namespace cgdn1_advisor;

  // 1. Sensor trends: requires >= 3 samples, applies deadband.
  TrendTracker tr;
  tr.sample(600, 15, 24.0f, 45.0f);
  tr.sample(620, 15, 24.1f, 45.0f);
  assert(!tr.snapshot().co2_ready);
  tr.sample(660, 14, 24.5f, 42.0f);
  auto ts = tr.snapshot();
  assert(ts.co2_ready && ts.co2 == TrendDir::RISING);
  assert(ts.pm25_ready && ts.pm25 == TrendDir::STABLE);
  assert(ts.temp_ready && ts.temp == TrendDir::RISING);
  assert(ts.humi_ready && ts.humi == TrendDir::FALLING);

  // 2. KI-01 REGRESSION: PM2.5 = 46 ug/m3 MUST NEVER report GOOD/OK or "Air feels great".
  {
    AdvisorEngine adv;
    AdvisorInputs in;
    in.co2 = 700; in.pm25 = 46.0f; in.temp = 23.8f; in.humi = 53.3f;
    in.uptime_ms = 120000u;
    auto r = adv.evaluate(in, 120000u);
    assert(r.severity == Severity::NOTICE);
    assert(r.code == AdviceCode::PM25_ELEVATED);
    assert(std::string(severity_tag(r.severity)) == "MOD");
    assert(r.headline.find("feels great") == std::string::npos);
    assert(r.headline.find("Open window") == std::string::npos);  // never assume outdoor air is clean
    assert(!r.sustained);

    // Same PM2.5 = 46 ug/m3 sustained for 15+ minutes -> distinguishes sustained exposure.
    r = adv.evaluate(in, 120000u + 900000u);
    assert(r.severity == Severity::NOTICE && r.code == AdviceCode::PM25_ELEVATED);
    assert(r.sustained);
    assert(r.detail.find("15m+") != std::string::npos);

    // Drops to 22 (above clear threshold 20) -> hysteresis holds elevated.
    in.pm25 = 22.0f;
    r = adv.evaluate(in, 120000u + 910000u);
    assert(r.severity == Severity::NOTICE && r.code == AdviceCode::PM25_ELEVATED);

    // Drops to 18 (below clear threshold 20) -> cleanly clears to GOOD.
    in.pm25 = 18.0f;
    r = adv.evaluate(in, 120000u + 920000u);
    assert(r.severity == Severity::GOOD && r.code == AdviceCode::ALL_GOOD);
  }

  // 3. KI-01 REGRESSION: Missing / NaN / warming / stale sensor readings NEVER report GOOD.
  {
    AdvisorEngine adv;
    AdvisorInputs in;
    // All NaN during startup warmup -> UNKNOWN / SENSORS_WARMING
    in.uptime_ms = 15000u;
    auto r = adv.evaluate(in, 15000u);
    assert(r.severity == Severity::UNKNOWN && r.code == AdviceCode::SENSORS_WARMING);

    // PM2.5 = 46 during CO2 warmup -> STILL reports PM2.5 elevated immediately (never hidden!)
    in.pm25 = 46.0f;
    r = adv.evaluate(in, 20000u);
    assert(r.severity == Severity::NOTICE && r.code == AdviceCode::PM25_ELEVATED);

    // Clean PM2.5 = 10 while CO2 is still NaN during warmup -> UNKNOWN (warming), NOT GOOD
    in.pm25 = 10.0f;
    r = adv.evaluate(in, 25000u);
    assert(r.severity == Severity::UNKNOWN && r.code == AdviceCode::SENSORS_WARMING);

    // Clean PM2.5 = 10 while CO2 is NaN AFTER warmup -> UNKNOWN (incomplete), NOT GOOD
    in.uptime_ms = 180000u;
    r = adv.evaluate(in, 180000u);
    assert(r.severity == Severity::UNKNOWN && r.code == AdviceCode::SENSORS_INCOMPLETE);

    // Both present, but CO2 age > 180s (stale) -> UNKNOWN (stale), NOT GOOD
    in.co2 = 600.0f;
    in.co2_age_ms = 240000u;
    r = adv.evaluate(in, 240000u);
    assert(r.severity == Severity::UNKNOWN && r.code == AdviceCode::SENSORS_STALE);

    // Both fresh and normal -> GOOD
    in.co2_age_ms = 10000u;
    in.pm25_age_ms = 10000u;
    in.temp = 24.0f; in.humi = 48.0f;
    r = adv.evaluate(in, 250000u);
    assert(r.severity == Severity::GOOD && r.code == AdviceCode::ALL_GOOD);
  }

  // 4. Configurable thresholds & hysteresis, cooldowns, snooze, and severity escalation.
  {
    AdvisorEngine adv;
    adv.configure_user_thresholds(35.0f, 1100.0f);
    AdvisorInputs in;
    in.co2 = 1050; in.pm25 = 30; in.temp = 24.0f; in.humi = 48.0f;
    // PM2.5=30 < configured 35, CO2=1050 >= elevated (950) -> NOTICE (not HIGH yet)
    auto r = adv.evaluate(in, 100000u);
    assert(r.severity == Severity::NOTICE && r.code == AdviceCode::CO2_ELEVATED);
    assert(!adv.should_popup());

    // CO2=1150 >= configured high 1100 -> ADVISORY popup (without assuming clean outdoor air)
    in.co2 = 1150;
    r = adv.evaluate(in, 110000u);
    assert(r.severity == Severity::ADVISORY && r.code == AdviceCode::CO2_HIGH);
    assert(r.headline.find("Open window") == std::string::npos);
    assert(adv.should_popup());
    adv.mark_popped();
    assert(!adv.should_popup());

    // Snooze 30 min -> suppresses advisory
    adv.acknowledge(110000u, 1800000u);
    r = adv.evaluate(in, 120000u);
    assert(r.snoozed && !adv.should_popup());

    // Escalation to ALERT (CO2 >= 1500) breaks BOTH snooze and popup cooldown
    in.co2 = 1550;
    r = adv.evaluate(in, 130000u);
    assert(r.severity == Severity::ALERT && r.code == AdviceCode::CO2_VERY_HIGH);
    assert(!r.snoozed && adv.should_popup());
    adv.mark_popped();

    // Recovery clears latches; rapid re-trigger within 15m cooldown is suppressed for same severity
    in.co2 = 700;
    r = adv.evaluate(in, 140000u);
    assert(r.severity == Severity::GOOD);
    in.co2 = 1150;
    r = adv.evaluate(in, 200000u);  // only 70s since last popup (< 900s cooldown)
    assert(r.severity == Severity::ADVISORY);
    assert(!adv.should_popup());
    // After 15m cooldown expires -> popup allowed again
    r = adv.evaluate(in, 130000u + 900000u);
    assert(adv.should_popup());
  }

  // 5. Outdoor-aware PM2.5 & CO2 recommendation
  {
    AdvisorEngine adv;
    AdvisorInputs in;
    in.co2 = 650; in.pm25 = 70; in.temp = 24.0f; in.humi = 48.0f;
    in.outdoor_pm25 = 18.0f;
    auto r = adv.evaluate(in, 100000u);
    assert(r.code == AdviceCode::PM25_HIGH_OPEN_WINDOW);

    in.outdoor_pm25 = 110.0f;
    r = adv.evaluate(in, 110000u);
    assert(r.code == AdviceCode::PM25_HIGH_CLOSE_WINDOW);

    in.pm25 = 12.0f;
    in.co2 = 1100.0f;
    in.outdoor_pm25 = 12.0f;
    r = adv.evaluate(in, 120000u);
    assert(r.code == AdviceCode::CO2_HIGH && r.outdoor_air == OutdoorAir::FAVORABLE);
    assert(std::string(r.guidance).find("Ventilation may help lower CO2") != std::string::npos);

    in.co2 = 1500;
    in.pm25 = 70;
    in.outdoor_pm25 = 80;
    r = adv.evaluate(in, 130000u);
    assert(r.severity == Severity::ALERT && r.code == AdviceCode::CO2_VERY_HIGH);
    assert(std::string(r.guidance).find("filtered fresh air") != std::string::npos);

    in.outdoor_pm25 = NAN;
    r = adv.evaluate(in, 140000u);
    assert(r.outdoor_air == OutdoorAir::UNKNOWN);
    assert(std::string(r.guidance).find("unavailable") != std::string::npos);

    in.outdoor_pm25 = -1;
    r = adv.evaluate(in, 150000u);
    assert(r.outdoor_air == OutdoorAir::UNKNOWN);

    in.co2_age_ms = 180001;
    in.outdoor_pm25 = 12;
    r = adv.evaluate(in, 160000u);
    assert(r.code == AdviceCode::PM25_HIGH_OPEN_WINDOW);
    assert(std::string(r.guidance).find("other outdoor conditions") != std::string::npos);

    in.co2_age_ms = 0;
    in.co2 = 1100;
    in.pm25 = 130;
    in.outdoor_pm25 = 80;
    r = adv.evaluate(in, 170000u);
    assert(r.code == AdviceCode::PM25_ALERT && r.severity == Severity::ALERT);
    assert(std::string(r.guidance).find("filtered fresh air") != std::string::npos);
  }

  // 6. Notification LED pulse overrides Auto/Manual, yields to OTA white and power-off
  {
    cgdn1_led::Controller ctrl;
    cgdn1_led::ControllerInputs ci;
    ci.mode = cgdn1_led::LedMode::OFF;
    ci.notify_pulse = true;
    ci.notify_urgent = false;
    ci.tick_ms = 1000;
    auto cyan = ctrl.tick(ci);
    assert(cyan.r == 0.0f && cyan.b > 0.5f);

    ci.notify_urgent = true;
    auto amber = ctrl.tick(ci);
    assert(amber.r > 0.5f && amber.b == 0.0f);

    ci.auto_in.ota = true;
    auto white = ctrl.tick(ci);
    assert(white.r > 0.2f && white.g > 0.2f && white.b > 0.2f);
  }

  return 0;
}
""",
        encoding="utf-8",
    )
    exe = tmp_path / "test_v021_cpp.exe"
    subprocess.run(
        [
            cxx,
            "-std=c++17",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{ROOT / 'components' / 'cgdn1_advisor'}",
            f"-I{ROOT / 'components' / 'cgdn1_led'}",
            str(harness),
            "-o",
            str(exe),
        ],
        check=True,
    )
    subprocess.run([str(exe)], check=True)
