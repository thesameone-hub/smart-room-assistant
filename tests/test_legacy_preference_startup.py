"""Rehearse archived startup and recovery using historical YAML assignments and codecs."""
import subprocess

import pytest

from test_v030 import ROOT, compile_cpp


def historical(revision, path):
    result = subprocess.run(["git", "show", f"{revision}:{path}"], cwd=ROOT, capture_output=True)
    if result.returncode:
        pytest.skip(f"archived revision {revision} unavailable in this checkout")
    return result.stdout.decode("utf-8")


def through_assignment(yaml, marker, assignment):
    fragment = yaml.split(marker, 1)[1].split("- lambda: |-\n", 1)[1]
    return fragment[:fragment.index(assignment) + len(assignment)].replace("id(ui_prefs)", "prefs")


@pytest.mark.parametrize("revision,v035", [("98d7cd0", True), ("70bc3b6", False)])
def test_archived_startup_preference_recovery(tmp_path, revision, v035):
    root = "components/cgdn1_display/"
    headers = ["oled_protection.h"] + (["page_manager.h"] if v035 else [])
    for header in headers:
        (tmp_path / header).write_text(historical(revision, root + header), encoding="utf-8")
    yaml = historical(revision, "cgdn1_prod.yaml")
    assignment = "id(ui_prefs) = cgdn1_display::save_page_settings(p);" if v035 else "id(ui_prefs) = p;"
    preset = through_assignment(yaml, "id: oled_protect_mode\n", assignment)
    nav_options = "" if v035 else "".join(
        "{" + through_assignment(yaml, f"id: {name}\n", "id(ui_prefs) = p;") + "}"
        for name in ("nav_home_page", "nav_page_set")
    )
    after_load = "" if v035 else through_assignment(yaml, "- id: ui_prefs_restore\n", "id(ui_prefs) = p;")
    if not v035:
        home = through_assignment(yaml, "id: nav_home_page\n", "id(ui_prefs) = p;")
        mask = through_assignment(yaml, "id: nav_page_set\n", "id(ui_prefs) = p;")
        after_load += (
            "i = p.home_page == 1 ? 1 : (p.home_page == 3 ? 2 : (p.home_page == 5 ? 3 : 0));"
            f"{{{home}}}"
            "i = p.page_mask == PAGE_MASK_MINIMAL ? 3 : (p.page_mask == PAGE_MASK_COMPACT ? 2 "
            ": (p.page_mask == PAGE_MASK_ESSENTIAL ? 1 : 0));"
            f"{{{mask}}}"
        )
    original = (
        """
  PageSettings external;
  external.order = {9, 0, 1, 2, 3, 4, 5, 6, 7, 8};
  external.page_mask = 0x205;
  external.rotation_mask = 0x201;
  external.home_page = FORECAST_PAGE;
  external.style = AIR_CLOCK;
  external.clock_fields = 7;
  external.bottom_row = AQI_ROW;
  external.battery_icon = BATTERY_ALWAYS;
""" if v035 else "UiPrefs external; external.home_page = 3; external.page_mask = PAGE_MASK_COMPACT;"
    )
    encode = "save_page_settings" if v035 else "sanitize_ui_prefs"
    decode = "decode_page_settings" if v035 else "sanitize_ui_prefs"
    fields = (
        "assert(p.order == external.order && p.rotation_mask == external.rotation_mask);\n"
        "assert(p.style == external.style && p.clock_fields == external.clock_fields);\n"
        "assert(p.bottom_row == external.bottom_row && p.battery_icon == external.battery_icon);"
        if v035 else ""
    )
    legacy_only = "" if v035 else """
  // A 16-byte V2 is loaded by length and then sanitized to V1 defaults.
  UiPrefs v2;
  v2.version = 2;
  auto incompatible = bytes(v2);
  const auto v2_fallback = boot(incompatible, 1);
  assert(v2_fallback.version == 1 && !v2_fallback.clock_24h && incompatible == bytes(v2_fallback));
  // A V1 projection can still contain a custom mask / home unavailable in V0.3.3's selects.
  UiPrefs custom = external;
  custom.home_page = 8;
  custom.page_mask = 0x105;
  auto custom_flash = bytes(custom);
  const auto coercion = boot(custom_flash, 1);
  assert(coercion.home_page == 0 && coercion.page_mask == PAGE_MASK_ALL);
  assert(custom_flash == bytes(coercion));
"""
    compile_cpp(tmp_path, f'''
#include <cassert>
#include <cmath>
#include <cstring>
#include <vector>
#include "{headers[-1]}"
namespace cgdn1_display = esphome::cgdn1_display;
using namespace esphome::cgdn1_display;
using Flash = std::vector<uint8_t>;

static Flash bytes(const UiPrefs &prefs) {{
  const auto *start = reinterpret_cast<const uint8_t *>(&prefs);
  return Flash(start, start + sizeof(prefs));
}}

static UiPrefs boot(Flash &flash, int saved_protection_index) {{
  UiPrefs prefs;     // RestoringGlobalsComponent<T>::value_{{}}.
  int i = 0;         // Non-restored navigation selects publish their initial index.
  {nav_options}
  i = saved_protection_index;
  {{
    {preset}
  }}
  // Both generated configurations register these HARDWARE-priority selects before the global.
  // The ESPHome exact-length reader leaves the initialized value alone on rejection.
  if (flash.size() == sizeof(prefs)) std::memcpy(&prefs, flash.data(), sizeof(prefs));
  const auto last_checked = bytes(prefs);
  {{
    {after_load}
  }}
  if (bytes(prefs) != last_checked) flash = bytes(prefs);  // Poll, then the preference sync.
  return prefs;
}}

int main() {{
  {original}
  external.clock_24h = 1;
  external.shift_interval_s = 47;
  external.dim_ratio_pct = 43;
  external.home_return_min = 8;
  external.auto_rotate = 1;
  external.rotate_interval_s = 91;
  const Flash compatible = bytes({encode}(external));
  Flash expanded(61, 0);
  expanded[0] = 0x49; expanded[1] = 0x55; expanded[2] = 3;
  const auto before = expanded;
  for (int preset = 0; preset != 3; ++preset) {{
    for (int retry = 0; retry != 2; ++retry) {{
      const auto defaults = {decode}(boot(expanded, preset));
      const auto config = preset_config(static_cast<ProtectionMode>(preset));
      assert(!defaults.clock_24h && defaults.home_page == 0);
      assert(defaults.shift_interval_s == config.shift_interval_ms / 1000u);
      assert(defaults.dim_ratio_pct == lroundf(config.dim_ratio_pct));
      assert(expanded == before);
    }}
    auto planned = compatible;
    const auto p = {decode}(boot(planned, preset));
    assert(planned == compatible && p.clock_24h && p.home_page == external.home_page);
    assert(p.page_mask == external.page_mask && p.shift_interval_s == 47 && p.dim_ratio_pct == 43);
    assert(p.home_return_min == 8 && p.auto_rotate && p.rotate_interval_s == 91);
    {fields}
  }}
  // Unexpected rollback loads defaults. An explicit legacy preference restore replaces V3.
  expanded = compatible;
  const auto recovered = {decode}(boot(expanded, 1));
  assert(recovered.clock_24h && recovered.shift_interval_s == 47 && expanded == compatible);
  {"assert(recovered.clock_fields == external.clock_fields);" if v035 else ""}
  {legacy_only}
}}
''', tmp_path)
