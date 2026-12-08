"""Check navigation and the persisted Page Manager format on a host compiler."""
from test_v030 import ROOT, compile_cpp


def test_page_preferences(tmp_path):
    compile_cpp(tmp_path, r'''
#include <algorithm>
#include <cassert>
#include <cstring>
#include "page_manager.h"
using namespace esphome::cgdn1_display;

int main() {
  const PageSettings defaults;
  assert(defaults.page_mask == ALL_PAGES_V5 && defaults.rotation_mask == (ALL_PAGES_V5 & ~INFO_MASK));
  assert(defaults.order[2] == FORECAST_PAGE && defaults.order.back() == INFO_PAGE);

  // Exact bytes emitted by the previous V0.3.5 writer at 15cc745.
  const page_wire::Bytes v035{0x49, 0x55, 0x02, 0xb7, 0x31, 0xa7, 0x96, 0x02,
                            0x61, 0x27, 0x80, 0x00, 0x3f, 0x06, 0x64, 0xd1};
  UiPrefs previous;
  std::memcpy(static_cast<void *>(&previous), v035.data(), v035.size());
  const auto imported = decode_page_settings(previous);
  const auto old_relative_order = migrate_legacy_order({0, 1, 3, 2, 4, 5, 6, 7, 9, 8});
  assert(imported.order == old_relative_order && imported.page_mask == (0x205 | INFO_MASK));
  assert(imported.rotation_mask == 0x201 && imported.home_page == FORECAST_PAGE);
  assert(imported.home_return_min == 3 && imported.auto_rotate && imported.rotate_interval_s == 90);
  assert(imported.clock_24h && imported.shift_interval_s == 27 && imported.dim_ratio_pct == 35);
  assert(imported.style == AIR_CLOCK && imported.clock_fields == 7 &&
         imported.bottom_row == AQI_ROW && imported.battery_icon == BATTERY_ALWAYS);
  for (const auto mask : {PAGE_MASK_ALL, PAGE_MASK_ESSENTIAL, PAGE_MASK_COMPACT, PAGE_MASK_MINIMAL}) {
    UiPrefs old;
    old.page_mask = mask;
    old.home_page = INFO_PAGE;
    old.clock_24h = 1;
    old.shift_interval_s = 47;
    old.dim_ratio_pct = 45;
    old.home_return_min = 8;
    old.auto_rotate = 1;
    old.rotate_interval_s = 300;
    const auto p = decode_page_settings(old);
    assert(p.page_mask == mask && p.rotation_mask == (mask & ~INFO_MASK) && p.home_page == INFO_PAGE);
    assert(p.clock_24h && p.shift_interval_s == 47 && p.dim_ratio_pct == 45 && p.home_return_min == 8);
    assert(p.auto_rotate && p.rotate_interval_s == 300 && p.order == DEFAULT_ORDER);
    const auto compatible = save_page_settings(p);
    const auto recovered = sanitize_ui_prefs(compatible);
    assert(compatible.version == UI_PREFS_VERSION && recovered.home_page == INFO_PAGE);
    assert(recovered.page_mask == mask && recovered.shift_interval_s == 47 && recovered.clock_24h);
    const auto persisted = encode_page_settings(p);
    const auto roundtrip = encode_page_settings(decode_page_settings(persisted));
    assert(std::memcmp(&roundtrip, &persisted, sizeof(persisted)) == 0);
    const auto legacy = sanitize_ui_prefs(persisted);
    assert(legacy.version == UI_PREFS_VERSION && legacy.page_mask == PAGE_MASK_ALL && legacy.shift_interval_s == 20);
  }
  PageSettings p;
  p.order = migrate_legacy_order({FORECAST_PAGE, RH_PAGE, TEMP_PAGE, CO2_PAGE, PM10_PAGE, PM25_PAGE, PM1_PAGE,
                                  ASSISTANT_PAGE, CLOCK_PAGE, INFO_PAGE});
  p.page_mask = (1u << FORECAST_PAGE) | (1u << INFO_PAGE) | (1u << CLOCK_PAGE);
  p.rotation_mask = (1u << FORECAST_PAGE) | (1u << CLOCK_PAGE);
  p.home_page = FORECAST_PAGE;
  set_style_defaults(p, AIR_CLOCK);
  assert(p.bottom_row == AQI_ROW && p.clock_fields == 7);
  p.battery_icon = BATTERY_HIDDEN;
  const auto wire = encode_page_settings(p);
  assert(save_page_settings(p).version == page_wire::VERSION);
  const auto restored = decode_page_settings(wire);
  assert(restored.order == p.order && restored.page_mask == p.page_mask && restored.home_page == FORECAST_PAGE);
  assert(restored.battery_icon == BATTERY_HIDDEN && restored.style == AIR_CLOCK);
  const auto layout = visible_pages(restored);
  assert(layout.size == 3 && layout.ids[0] == FORECAST_PAGE && layout.ids[1] == CLOCK_PAGE && layout.ids[2] == INFO_PAGE);
  assert(layout.next_rotation(0, p.rotation_mask) == 1 && layout.next_rotation(1, p.rotation_mask) == 0);
  assert(layout.next_rotation(1, 0) == 1 && layout.next_rotation(1, 1) == 1);
  assert(layout.index_of(PM25_PAGE) == -1);
  assert(!valid_page_settings([&] { auto bad = p; bad.order[0] = bad.order[1]; return bad; }()));
  assert(!valid_page_settings([&] { auto bad = p; bad.order[0] = PAGE_COUNT; return bad; }()));
  assert(!valid_page_settings([&] { auto bad = p; bad.page_mask = 0; return bad; }()));
  assert(!valid_page_settings([&] { auto bad = p; bad.page_mask &= ~INFO_MASK; return bad; }()));
  assert(!valid_page_settings([&] { auto bad = p; std::swap(bad.order[0], bad.order.back()); return bad; }()));
  assert(!valid_page_settings([&] { auto bad = p; bad.home_page = PM25_PAGE; return bad; }()));
  assert(!valid_page_settings([&] { auto bad = p; bad.rotation_mask |= 1u << PM25_PAGE; return bad; }()));
  auto corrupt = wire;
  reinterpret_cast<unsigned char *>(&corrupt)[10] ^= 1;
  assert(decode_page_settings(corrupt).order == defaults.order);
  assert(decode_page_settings(corrupt).page_mask == defaults.page_mask);
  // Simulate a checksum-valid V0.3.5 record with Info hidden and third in its saved order.
  page_wire::Bytes old;
  std::memcpy(old.data(), &wire, old.size());
  for (unsigned bit = 55; bit < 87; ++bit)
    old[bit / 8] &= ~(1u << (bit % 8));
  std::array<uint8_t, LEGACY_PAGE_COUNT> old_order{FORECAST_PAGE, RH_PAGE, INFO_PAGE, TEMP_PAGE, CO2_PAGE,
      PM10_PAGE, PM25_PAGE, PM1_PAGE, ASSISTANT_PAGE, CLOCK_PAGE};
  unsigned at = 55;
  page_wire::put(old, at, 10, p.page_mask & ~INFO_MASK);
  page_wire::put(old, at, 22, page_wire::rank(old_order));
  const auto crc = page_wire::checksum(old);
  old[14] = crc & 255;
  old[15] = crc >> 8;
  std::memcpy(static_cast<void *>(&corrupt), old.data(), old.size());
  const auto migrated = decode_page_settings(corrupt);
  assert(migrated.order == p.order && migrated.page_mask == p.page_mask);
  assert(migrated.rotation_mask == p.rotation_mask && migrated.style == p.style);
  for (unsigned rank = 0; rank < page_wire::PERMUTATIONS; rank += 137)
    assert(page_wire::rank(page_wire::unrank(rank)) == rank);
}
''', ROOT / "components/cgdn1_display")


def test_conditional_visibility_policy(tmp_path):
    compile_cpp(tmp_path, r'''
#include <cassert>
#include "conditional_visibility.h"
using namespace esphome::cgdn1_display;

int main() {
  const SensorTarget target{10, 20, 2};
  const auto mode = VisibilityMode::OUTSIDE_TARGET;
  SensorVisibility state;
  assert(state.update(mode, target, 15, true, false, 0));
  assert(state.update(mode, target, 19, true, false, 60000));  // breaks the recovery dwell
  assert(state.update(mode, target, 18, true, false, 70000));
  assert(!state.update(mode, target, 12, true, false, 130000));
  assert(!state.update(mode, target, 20, true, false, 140000));
  assert(!state.update(mode, target, 21, true, false, 150000));
  assert(!state.update(mode, target, 21, true, false, 179999));
  assert(state.update(mode, target, 21, true, false, 180000));
  assert(state.update(mode, target, 15, true, false, 190000));
  assert(!state.update(mode, target, 15, true, false, 250000));
  assert(state.update(mode, target, 15, false, false, 251000));
  assert(state.update(mode, target, 15, true, true, 313000));
  assert(!state.update(VisibilityMode::HIDDEN, target, 15, true, false, 314000));
  assert(state.update(VisibilityMode::ALWAYS, target, 15, true, false, 315000));
  assert(state.update(mode, {10, 12, 2}, 11, true, false, 380000));
  SensorVisibility rollover;
  const auto before_wrap = UINT32_MAX - 2000;
  assert(rollover.update(mode, target, 15, true, false, before_wrap));
  assert(!rollover.update(mode, target, 15, true, false, before_wrap + 60000u));

  SensorVisibility interrupted;
  assert(interrupted.update(mode, target, 15, true, false, 0));
  assert(interrupted.update(mode, target, 15, false, false, 59000));
  assert(interrupted.update(mode, target, 15, true, false, 59999));
  assert(interrupted.update(mode, target, 15, true, false, 119998));
  assert(!interrupted.update(mode, target, 15, true, false, 119999));

  PageSettings configured;
  configured.home_page = PM25_PAGE;
  auto effective = effective_page_settings(configured, UINT16_MAX);
  assert(effective.home_page == CLOCK_PAGE);
  assert(!(effective.page_mask & CONDITIONAL_SENSOR_MASK));
  assert(!(effective.rotation_mask & CONDITIONAL_SENSOR_MASK));
  assert(visible_pages(configured).index_of(PM25_PAGE) >= 0);  // manual selection still available
  configured.page_mask = INFO_MASK | (1u << PM25_PAGE);
  configured.rotation_mask = 1u << PM25_PAGE;
  effective = effective_page_settings(configured, CONDITIONAL_SENSOR_MASK);
  assert(effective.home_page == INFO_PAGE && effective.page_mask == INFO_MASK && !effective.rotation_mask);
  assert(visible_pages(effective).next_rotation(0, effective.rotation_mask) == 0);
}
''', ROOT / "components/cgdn1_display")
