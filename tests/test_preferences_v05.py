"""Host tests for V5 IU\\x05 70-byte preference schema, V1-V4 migration, rollback projection, and KI-16E."""
from __future__ import annotations

from pathlib import Path
import pytest

from test_v030 import ROOT, compile_cpp
from tools import cgdn1_display_settings as dset

DISPLAY = ROOT / "components/cgdn1_display"


def test_v5_preferences_migration_dynamic_follow_and_corruption_cpp(tmp_path):
    compile_cpp(tmp_path, r'''
#include <cassert>
#include "cgdn1_display/smart_pages.h"
#include "cgdn1_display/oled_protection.h"
using namespace esphome::cgdn1_display;

int main() {
  // 1. Exact 17-page IU\x05 (70 B) round-trip + custom order + KI-16E + V0.5 intel prefs
  SmartSettings s;
  s.order = {CLOCK_PAGE, OUTLOOK_PAGE, FORECAST_PAGE, VENTILATION_PAGE, ASSISTANT_PAGE,
             PM1_PAGE, PM25_PAGE, PM10_PAGE, CO2_PAGE, TEMP_PAGE, RH_PAGE,
             DOWNLOADS_PAGE, NAS_PAGE, BACKUP_PAGE, NETWORK_PAGE, ACTION_PAGE, PRODUCTIVITY_PAGE, INFO_PAGE};
  s.page_mask = ALL_PAGES_V5;
  s.rotation_mask = ALL_PAGES_V5 & ~INFO_MASK;
  s.home_page = ACTION_PAGE;
  s.follow_pm25 = true;
  s.follow_co2 = true;
  s.targets[1] = {0, 32, 5};   // Custom PM2.5 target preserved underneath dynamic follow!
  s.targets[3] = {0, 1200, 100};
  s.intel_modes = {OUTLOOK_ATTENTION, VENT_OPPORTUNITY, ACTION_ACTIVE};
  s.pred_enabled = false;
  s.pred_horizon_idx = 2;  // 30m
  s.notify_pred = false;
  s.notify_vent = true;
  s.notify_action = false;
  s.vent_guidance = false;

  const auto enc = smart_wire::encode(s);
  assert(enc.size == 70 && enc.bytes[0] == 'I' && enc.bytes[1] == 'U' && enc.bytes[2] == 5);
  SmartSettings dec;
  assert(smart_wire::decode(enc.bytes.data(), enc.size, dec));
  assert(dec.order == s.order && dec.page_mask == s.page_mask && dec.rotation_mask == s.rotation_mask);
  assert(dec.home_page == ACTION_PAGE);
  assert(dec.follow_pm25 && dec.follow_co2);
  assert(dec.targets[1].high == 32 && dec.targets[3].high == 1200);
  assert(dec.intel_modes == s.intel_modes);
  assert(!dec.pred_enabled && dec.pred_horizon_idx == 2);
  assert(!dec.notify_pred && dec.notify_vent && !dec.notify_action && !dec.vent_guidance);

  // Every single-bit flip in 70 bytes fails CRC cleanly
  for (size_t i = 0; i < enc.size; ++i) {
    auto corrupt = enc.bytes;
    corrupt[i] ^= 1;
    assert(!smart_wire::decode(corrupt.data(), corrupt.size(), dec));
  }

  // System Info must remain visible and permanently last
  auto bad_info = s;
  bad_info.page_mask &= ~INFO_MASK;
  assert(smart_wire::encode(bad_info).size == 0);
  bad_info = s;
  std::swap(bad_info.order[16], bad_info.order[17]);
  assert(smart_wire::encode(bad_info).size == 0);

  // 2. KI-16E: Dynamic Follow Air Assistant binding responds immediately to advisor thresholds
  SmartNavigation nav;
  auto dyn = s;
  dyn.smart_rotation = true;
  dyn.conditional = (1u << (PM25_PAGE - PM1_PAGE)) | (1u << (CO2_PAGE - PM1_PAGE));
  dyn.targets[1] = {0, 35, 5};
  dyn.targets[3] = {0, 1250, 100};
  dyn.follow_pm25 = true;
  dyn.follow_co2 = true;
  std::array<PageSample, SENSOR_PAGES> samples{};
  samples[1] = {28.0f, 1000u};
  samples[3] = {950.0f, 1000u};
  NavigationContext ctx{};
  ctx.advisor_pm25_thresh = 25.0f;
  ctx.advisor_co2_thresh = 900.0f;
  nav.refresh(dyn, samples, 1000u, ctx);
  samples[1] = {28.0f, 32000u};
  samples[3] = {950.0f, 32000u};
  nav.refresh(dyn, samples, 32000u, ctx);
  // Both 28 > 25 and 950 > 900 trigger attention even though saved custom targets are 35 & 1250!
  assert(nav.attention() & (1u << PM25_PAGE));
  assert(nav.attention() & (1u << CO2_PAGE));
  // Saved custom targets remain untouched
  assert(dyn.targets[1].high == 35 && dyn.targets[3].high == 1250);

  // 3. Three new conditional intel pages visibility & home fallback
  dyn.intel_modes = {OUTLOOK_ATTENTION, VENT_OPPORTUNITY, ACTION_ACTIVE_OR_RECENT};
  dyn.home_page = OUTLOOK_PAGE;
  nav.refresh(dyn, samples, 33000u, ctx);
  assert(!(nav.effective().page_mask & (1u << OUTLOOK_PAGE)));
  assert(!(nav.effective().page_mask & (1u << VENTILATION_PAGE)));
  assert(!(nav.effective().page_mask & (1u << ACTION_PAGE)));
  assert(nav.effective().home_page == CLOCK_PAGE);  // Safe fallback when Outlook hidden!
  ctx.intel_attention = {true, false, false};
  ctx.intel_opportunity = true;
  ctx.action_recent = true;
  nav.refresh(dyn, samples, 34000u, ctx);
  assert((nav.effective().page_mask & CONDITIONAL_INTEL_MASK) == CONDITIONAL_INTEL_MASK);
  assert(nav.effective().home_page == OUTLOOK_PAGE);

  // 4. KI-16B authoritative OledPowerState wire code
  assert(std::string_view(OledProtectionEngine::state_code(OledPowerState::OFF_NIGHT)) == "night");
  assert(std::string_view(OledProtectionEngine::state_code(OledPowerState::OFF_SLEEP)) == "sleep");
  assert(std::string_view(OledProtectionEngine::state_code(OledPowerState::ON_NOTIFY_WAKE)) == "notify_wake");
  return 0;
}
''', tmp_path, ROOT / "components")


def test_v5_python_snapshot_and_rollback_projections(tmp_path):
    hex_blob = compile_cpp(tmp_path, r'''
#include <iostream>
#include "smart_pages.h"
using namespace esphome::cgdn1_display;
int main() {
  SmartSettings s;
  s.order = {CLOCK_PAGE, OUTLOOK_PAGE, NETWORK_PAGE, DOWNLOADS_PAGE, FORECAST_PAGE, ASSISTANT_PAGE,
             PM1_PAGE, PM25_PAGE, PM10_PAGE, CO2_PAGE, TEMP_PAGE, RH_PAGE,
             NAS_PAGE, BACKUP_PAGE, VENTILATION_PAGE, ACTION_PAGE, PRODUCTIVITY_PAGE, INFO_PAGE};
  s.page_mask = ALL_PAGES_V5;
  s.rotation_mask = ALL_PAGES_V5 & ~INFO_MASK;
  s.home_page = ACTION_PAGE;
  s.conditional = 1u << 3;
  s.targets[3] = {0, 1000, 50};
  s.follow_co2 = true;
  const auto enc = smart_wire::encode(s);
  std::cout << smart_wire::to_hex(enc.bytes, enc.size).data();
  return 0;
}
''', DISPLAY).strip()
    assert len(hex_blob) == 140
    assert dset.validate_blob(hex_blob) == hex_blob
    v4_hex = dset.rollback_projection(hex_blob, "0.4.0")
    assert len(v4_hex) == 124 and bytes.fromhex(v4_hex)[:3] == b"IU\x04"
    v3_hex = dset.rollback_projection(hex_blob, "0.3.7")
    assert len(v3_hex) == 122 and bytes.fromhex(v3_hex)[:3] == b"IU\x03"
    v2_hex = dset.rollback_projection(hex_blob, "0.3.5")
    assert len(v2_hex) == 32 and bytes.fromhex(v2_hex)[:3] == b"IU\x02"
    v1_hex = dset.rollback_projection(hex_blob, "0.3.3")
    assert len(v1_hex) == 32 and bytes.fromhex(v1_hex)[:3] == b"IU\x01"
