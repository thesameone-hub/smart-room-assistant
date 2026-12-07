"""Smart page dismissal, snooze, 04:00 router-restart safety, and page-ID stability tests."""
from __future__ import annotations

import shutil

from test_v030 import ROOT, compile_cpp

DISPLAY = ROOT / "components/cgdn1_display"

SOURCE = r'''
#include <cassert>
#include <cstdint>
#include <string>
#include "smart_pages.h"
#include "display_math.h"
#include "productivity.h"
using namespace esphome::cgdn1_display;

static SmartSettings make_settings() {
  SmartSettings s;
  s.page_mask = ALL_PAGES;
  s.rotation_mask = ALL_PAGES & ~INFO_MASK;
  s.infra_modes = {INFRA_ACTIVE_OR_ATTENTION, INFRA_ATTENTION, INFRA_ATTENTION, INFRA_ATTENTION};
  s.intel_modes = {OUTLOOK_ATTENTION, VENT_RELEVANT, ACTION_ACTIVE_OR_RECENT};
  s.smart_rotation = true;
  s.productivity_mode = 0;
  s.targets[CO2_PAGE - PM1_PAGE] = {0, 1000, 100};
  s.targets[PM25_PAGE - PM1_PAGE] = {0, 25, 5};
  s.targets[TEMP_PAGE - PM1_PAGE] = {170, 290, 10};
  s.targets[RH_PAGE - PM1_PAGE] = {280, 680, 50};
  s.conditional = 1u << (CO2_PAGE - PM1_PAGE);
  return s;
}
static bool in_rotation(const SmartNavigation &nav, int page) { return (nav.runtime_rotation() >> page) & 1u; }
static bool in_swipe(const SmartNavigation &nav, int page) { return nav.runtime_pages().index_of(page) >= 0; }

static void test_downloads_and_router_reboot_sequence() {
  const auto s = make_settings();
  std::array<PageSample, SENSOR_PAGES> samples{};
  SmartNavigation nav;
  NavigationContext ctx;
  ctx.infra_known = {true, true, true, true};
  ctx.infra_active[0] = true;
  ctx.infra_attention[0] = true;
  ctx.dl_avail = true;
  ctx.dl_failed = 1;
  ctx.dl_fid = 7;
  ctx.dl_jobs = 2;

  nav.refresh(s, samples, 1000, ctx);
  assert(in_rotation(nav, DOWNLOADS_PAGE) && in_swipe(nav, DOWNLOADS_PAGE));

  // Dismiss removes from rotation, MANUAL SWIPE, and attention; stored prefs untouched.
  assert(nav.leave_page(DOWNLOADS_PAGE, false, 2000));
  nav.refresh(s, samples, 2000, ctx);
  assert(!in_rotation(nav, DOWNLOADS_PAGE) && !in_swipe(nav, DOWNLOADS_PAGE));
  assert(!(nav.effective().page_mask & (1u << DOWNLOADS_PAGE)));
  assert(s.page_mask & (1u << DOWNLOADS_PAGE));
  assert(nav.attention_page(400000, true) == -1);

  // Repeated identical updates never resurface it.
  for (int i = 0; i < 30; ++i) nav.refresh(s, samples, 3000 + i * 1000, ctx);
  assert(nav.acknowledged(DOWNLOADS_PAGE) && !in_swipe(nav, DOWNLOADS_PAGE));

  // Mandatory 04:00 reboot sequence: unavailable (avail=false) -> failed=0 briefly -> same failed set (fid=7).
  auto unavail = ctx;
  unavail.dl_avail = false;
  unavail.dl_failed = 0;
  unavail.dl_fid = 0;
  unavail.dl_jobs = 0;
  nav.refresh(s, samples, 50000, unavail);
  nav.refresh(s, samples, 120000, unavail);
  assert(nav.acknowledged(DOWNLOADS_PAGE));  // avail=false freezes, never resurfaces

  auto brief_zero = ctx;
  brief_zero.dl_failed = 0;
  brief_zero.dl_fid = 0;
  brief_zero.dl_jobs = 0;
  nav.refresh(s, samples, 130000, brief_zero);
  nav.refresh(s, samples, 200000, brief_zero);  // 70 s < 180 s re-arm window
  assert(nav.acknowledged(DOWNLOADS_PAGE));
  nav.refresh(s, samples, 210000, ctx);  // Same failed set (fid=7, jobs=2) returns
  assert(nav.acknowledged(DOWNLOADS_PAGE));  // Must NOT resurface!

  // Completion alone (jobs 2 -> 1 -> 0) does NOT resurface, even after 180 s re-arm.
  auto done = ctx;
  done.dl_jobs = 0;
  nav.refresh(s, samples, 220000, done);
  nav.refresh(s, samples, 405000, done);  // >= 180 s -> jobs baseline lowered to 0
  assert(nav.acknowledged(DOWNLOADS_PAGE));
  // Subsequent NEW download (jobs 0 -> 1) DOES resurface!
  done.dl_jobs = 1;
  nav.refresh(s, samples, 406000, done);
  assert(!nav.acknowledged(DOWNLOADS_PAGE) && in_swipe(nav, DOWNLOADS_PAGE));

  // Different failed set (fid 7 -> 8) at same failed count (1) resurfaces immediately.
  assert(nav.acknowledge_page(DOWNLOADS_PAGE));
  done.dl_fid = 8;
  nav.refresh(s, samples, 407000, done);
  assert(!nav.acknowledged(DOWNLOADS_PAGE));

  // Sustained recovery (failed=0 for >= 180 s) re-arms WITHOUT resurfacing; recurrence then resurfaces.
  assert(nav.acknowledge_page(DOWNLOADS_PAGE));
  done.dl_failed = 0; done.dl_fid = 0;
  nav.refresh(s, samples, 410000, done);
  nav.refresh(s, samples, 591000, done);  // 181 s -> re-armed, still dismissed!
  assert(nav.acknowledged(DOWNLOADS_PAGE));
  done.dl_failed = 1; done.dl_fid = 8;
  nav.refresh(s, samples, 592000, done);
  assert(!nav.acknowledged(DOWNLOADS_PAGE));
}

static void test_network_180s_persistence_and_rollover() {
  const auto s = make_settings();
  std::array<PageSample, SENSOR_PAGES> samples{};
  SmartNavigation nav;
  NavigationContext ctx;
  ctx.infra_known = {true, true, true, true};
  ctx.rtr_known = true;
  ctx.net_known = true;
  ctx.rtr_down_bits = 1u;  // R1 down
  ctx.infra_attention[3] = true;

  // Test across 32-bit millis() wraparound (UINT32_MAX - 60000 -> wraps past 0).
  const uint32_t t0 = 0xFFFF0000u;
  nav.refresh(s, samples, t0, ctx);
  assert(nav.acknowledge_page(NETWORK_PAGE));  // adopts currently visible R1 down
  nav.refresh(s, samples, t0 + 200000u, ctx);  // >180 s later: still same R1 down -> stays dismissed!
  assert(nav.acknowledged(NETWORK_PAGE));

  // Routine 04:00 restart: brief MQTT loss (90 s) + brief WAN down (60 s) must NOT resurface.
  auto reboot = ctx;
  reboot.rtr_known = false;
  reboot.net_known = false;
  reboot.mqtt_outage = true;
  nav.refresh(s, samples, t0 + 210000u, reboot);
  nav.refresh(s, samples, t0 + 300000u, reboot);  // 90 s < 180 s
  assert(nav.acknowledged(NETWORK_PAGE));

  auto back = ctx;
  back.net_fault_bits = 2u;  // inet briefly down
  nav.refresh(s, samples, t0 + 301000u, back);
  nav.refresh(s, samples, t0 + 361000u, back);  // 60 s < 180 s
  assert(nav.acknowledged(NETWORK_PAGE));
  back.net_fault_bits = 0u;
  nav.refresh(s, samples, t0 + 362000u, back);
  assert(nav.acknowledged(NETWORK_PAGE));

  // New fault (R2 down) persisting continuously across millis() rollover for 180 s DOES resurface.
  const uint32_t wrap_start = 0xFFFE0000u;  // ~131 s before wrap
  SmartNavigation nav2;
  nav2.refresh(s, samples, wrap_start, ctx);
  assert(nav2.acknowledge_page(NETWORK_PAGE));
  auto r2 = ctx;
  r2.rtr_down_bits = 1u | 2u;  // R1 + R2 down
  nav2.refresh(s, samples, wrap_start + 1000u, r2);
  nav2.refresh(s, samples, wrap_start + 180999u, r2);  // 179.999 s -> NOT yet!
  assert(nav2.acknowledged(NETWORK_PAGE));
  nav2.refresh(s, samples, wrap_start + 181000u, r2);  // >= 180 s across wrap -> RESURFACES!
  assert(!nav2.acknowledged(NETWORK_PAGE));

  // Recovery of R2 for >= 180 s does NOT resurface, then re-arms for future R2 outage (180 s).
  assert(nav2.acknowledge_page(NETWORK_PAGE));
  nav2.refresh(s, samples, wrap_start + 200000u, ctx);  // R2 back up, only R1 down
  nav2.refresh(s, samples, wrap_start + 381000u, ctx);  // >= 180 s recovery -> re-armed, still dismissed
  assert(nav2.acknowledged(NETWORK_PAGE));
  nav2.refresh(s, samples, wrap_start + 382000u, r2);   // R2 down again
  nav2.refresh(s, samples, wrap_start + 562000u, r2);   // 180 s continuous -> resurfaces!
  assert(!nav2.acknowledged(NETWORK_PAGE));

  // Independent domain staleness: routers stale while net fresh does NOT clear R1 baseline.
  assert(nav2.acknowledge_page(NETWORK_PAGE));
  auto rtr_stale = r2;
  rtr_stale.rtr_known = false;
  rtr_stale.rtr_down_bits = 0;
  nav2.refresh(s, samples, wrap_start + 600000u, rtr_stale);
  nav2.refresh(s, samples, wrap_start + 800000u, rtr_stale);  // 200 s stale routers -> frozen
  nav2.refresh(s, samples, wrap_start + 801000u, r2);
  nav2.refresh(s, samples, wrap_start + 990000u, r2);         // same R1+R2 -> stays dismissed!
  assert(nav2.acknowledged(NETWORK_PAGE));
}

static void test_nas_backup_intel_productivity_info() {
  const auto s = make_settings();
  std::array<PageSample, SENSOR_PAGES> samples{};
  SmartNavigation nav;
  NavigationContext ctx;
  ctx.infra_known = {true, true, true, true};
  ctx.intel_known = {true, true, true};
  ctx.nas_smart_known = true;
  ctx.nas_used_pct = 86;  // tier 1
  ctx.bkp_known = true;
  ctx.bkp_problem_bits = 1u | 4u;  // FAILED + R1 fail
  ctx.info_known = true;
  ctx.info_nvs_ok = true;
  ctx.info_bat_ok = true;

  nav.refresh(s, samples, 1000, ctx);
  assert(nav.acknowledge_page(NAS_PAGE));
  assert(nav.acknowledge_page(BACKUP_PAGE));
  assert(nav.acknowledge_page(INFO_PAGE));
  assert(nav.acknowledge_page(OUTLOOK_PAGE));
  assert(nav.acknowledge_page(VENTILATION_PAGE));
  assert(nav.acknowledge_page(ACTION_PAGE));
  assert(nav.acknowledge_page(PRODUCTIVITY_PAGE));

  // NAS: 86 -> 84% (within 2% hyst) and capacity unavailable (-1) do NOT resurface or re-arm.
  ctx.nas_used_pct = 84;
  nav.refresh(s, samples, 2000, ctx);
  ctx.nas_used_pct = -1;
  nav.refresh(s, samples, 250000, ctx);
  ctx.nas_used_pct = 86;
  nav.refresh(s, samples, 251000, ctx);
  assert(nav.acknowledged(NAS_PAGE));
  // NAS escalates 86 -> 91% (tier 2) -> resurfaces!
  ctx.nas_used_pct = 91;
  nav.refresh(s, samples, 252000, ctx);
  assert(!nav.acknowledged(NAS_PAGE));

  // Backups: routine COMPLETED does NOT resurface, re-arms after 180 s, next FAILED resurfaces.
  ctx.bkp_problem_bits = 0;
  nav.refresh(s, samples, 260000, ctx);
  nav.refresh(s, samples, 441000, ctx);
  assert(nav.acknowledged(BACKUP_PAGE));
  ctx.bkp_problem_bits = 2u;  // OVERDUE
  nav.refresh(s, samples, 442000, ctx);
  assert(!nav.acknowledged(BACKUP_PAGE));

  // Outlook / Ventilation / Action: new actionable states resurface; recovery re-arms without resurfacing.
  ctx.outlook_bits = 2u;  // CO2 approaching
  nav.refresh(s, samples, 443000, ctx);
  assert(!nav.acknowledged(OUTLOOK_PAGE));
  assert(nav.acknowledge_page(OUTLOOK_PAGE));
  ctx.outlook_bits = 0u;
  nav.refresh(s, samples, 444000, ctx);
  assert(nav.acknowledged(OUTLOOK_PAGE));
  ctx.outlook_bits = 2u;
  nav.refresh(s, samples, 445000, ctx);
  assert(!nav.acknowledged(OUTLOOK_PAGE));

  ctx.vent_bits = 1u;  // FAVORABLE
  nav.refresh(s, samples, 446000, ctx);
  assert(!nav.acknowledged(VENTILATION_PAGE));
  assert(nav.acknowledge_page(VENTILATION_PAGE));
  ctx.vent_bits = 8u;  // CONFLICT_CO2_OUTDOOR_PM
  nav.refresh(s, samples, 447000, ctx);
  assert(!nav.acknowledged(VENTILATION_PAGE));

  ctx.action_id_hash = 0x1111u; ctx.action_bits = 1u;  // new action started
  nav.refresh(s, samples, 448000, ctx);
  assert(!nav.acknowledged(ACTION_PAGE));
  assert(nav.acknowledge_page(ACTION_PAGE));
  ctx.action_bits = 1u | 2u;  // WORSENING
  nav.refresh(s, samples, 449000, ctx);
  assert(!nav.acknowledged(ACTION_PAGE));

  // Productivity: new reminder resurfaces; removing one of two active reminders does NOT resurface.
  ctx.prod_active_rem = {0xAAu, 0xBBu, 0u, 0u};
  nav.refresh(s, samples, 450000, ctx);
  assert(!nav.acknowledged(PRODUCTIVITY_PAGE));
  assert(nav.acknowledge_page(PRODUCTIVITY_PAGE));
  ctx.prod_active_rem = {0xBBu, 0u, 0u, 0u};  // 0xAA expired
  nav.refresh(s, samples, 451000, ctx);
  assert(nav.acknowledged(PRODUCTIVITY_PAGE));
  ctx.prod_start_seq[0] = 1;  // timer 1 started elsewhere
  nav.refresh(s, samples, 452000, ctx);
  assert(!nav.acknowledged(PRODUCTIVITY_PAGE));
  assert(nav.acknowledge_page(PRODUCTIVITY_PAGE));
  ctx.prod_complete_mask = 1u;  // timer 1 finished
  nav.refresh(s, samples, 453000, ctx);
  assert(!nav.acknowledged(PRODUCTIVITY_PAGE));

  // Info: new low condition resurfaces; hysteresis prevents chatter.
  ctx.info_bat_low = true; ctx.info_bat_ok = false;
  nav.refresh(s, samples, 454000, ctx);
  assert(!nav.acknowledged(INFO_PAGE));
  assert(nav.acknowledge_page(INFO_PAGE));
  ctx.info_bat_low = false; ctx.info_bat_ok = false;  // 16% (in hysteresis band)
  nav.refresh(s, samples, 455000, ctx);
  ctx.info_bat_low = true;
  nav.refresh(s, samples, 456000, ctx);
  assert(nav.acknowledged(INFO_PAGE));  // no chatter!
  ctx.info_bat_low = false; ctx.info_bat_ok = true;   // 19% -> re-arms without resurfacing
  nav.refresh(s, samples, 457000, ctx);
  assert(nav.acknowledged(INFO_PAGE));
  ctx.info_bat_low = true; ctx.info_bat_ok = false;
  nav.refresh(s, samples, 458000, ctx);
  assert(!nav.acknowledged(INFO_PAGE));
}

static void test_sensors_tiers_opposite_side_and_custom_pages() {
  const auto s = make_settings();
  std::array<PageSample, SENSOR_PAGES> samples{};
  SmartNavigation nav;
  WidgetPage w_co2{}, w_passive{};
  assert(widget_page("CO2 Box", 0, "f", INFO_PAGE, true, true, false, w_co2));
  assert(widget_page("Clock Box", 1, "ab", INFO_PAGE, true, true, false, w_passive));
  assert(nav.configure_widget_page(PAGE_COUNT, w_co2));
  assert(nav.configure_widget_page(PAGE_COUNT + 1, w_passive));

  NavigationContext quiet;
  auto set_co2 = [&](float v, uint32_t t) { samples[CO2_PAGE - PM1_PAGE] = {v, t}; };
  auto set_temp = [&](float v, uint32_t t) { samples[TEMP_PAGE - PM1_PAGE] = {v, t}; };
  uint32_t t = 100000;

  // CO2 enters tier +1 (> 1000 ppm) after 30 s + 2 samples.
  set_co2(1200.0f, t); nav.refresh(s, samples, t, quiet);
  t += 31000; set_co2(1210.0f, t); nav.refresh(s, samples, t, quiet);
  assert(nav.sensor_tier(CO2_PAGE - PM1_PAGE) == 1);
  assert(nav.acknowledge_page(CO2_PAGE));
  assert(nav.acknowledge_page(PAGE_COUNT));      // custom CO2 page
  assert(nav.acknowledge_page(PAGE_COUNT + 1));  // passive custom page
  assert(!in_swipe(nav, PAGE_COUNT) && !in_swipe(nav, PAGE_COUNT + 1));

  // Noise inside tier +1 never resurfaces.
  for (int i = 0; i < 6; ++i) {
    t += 15000; set_co2(1180.0f + (i % 2) * 80.0f, t); nav.refresh(s, samples, t, quiet);
  }
  assert(nav.acknowledged(CO2_PAGE) && nav.acknowledged(PAGE_COUNT));

  // Escalation to tier +2 (> 1500 ppm, 30 s debounce) resurfaces BOTH CO2 and custom CO2 page, NOT passive page!
  t += 15000; set_co2(1580.0f, t); nav.refresh(s, samples, t, quiet);
  t += 31000; set_co2(1590.0f, t); nav.refresh(s, samples, t, quiet);
  assert(nav.sensor_tier(CO2_PAGE - PM1_PAGE) == 2);
  assert(!nav.acknowledged(CO2_PAGE) && !nav.acknowledged(PAGE_COUNT));
  assert(nav.acknowledged(PAGE_COUNT + 1));  // passive page stays dismissed until restore

  // Recovery to tier 0 (60 s debounce) re-arms WITHOUT resurfacing; recurrence then resurfaces.
  assert(nav.acknowledge_page(CO2_PAGE));
  t += 10000; set_co2(600.0f, t); nav.refresh(s, samples, t, quiet);
  t += 61000; set_co2(600.0f, t); nav.refresh(s, samples, t, quiet);
  assert(nav.sensor_tier(CO2_PAGE - PM1_PAGE) == 0);
  assert(nav.acknowledged(CO2_PAGE));  // recovery alone does NOT resurface!
  t += 10000; set_co2(1150.0f, t); nav.refresh(s, samples, t, quiet);
  t += 31000; set_co2(1160.0f, t); nav.refresh(s, samples, t, quiet);
  assert(!nav.acknowledged(CO2_PAGE));  // recurrence resurfaces!

  // Temp opposite-side crossing (+1 -> -1 directly) resurfaces!
  t += 10000; set_temp(30.5f, t); nav.refresh(s, samples, t, quiet);
  t += 31000; set_temp(30.6f, t); nav.refresh(s, samples, t, quiet);
  assert(nav.sensor_tier(TEMP_PAGE - PM1_PAGE) == 1);
  assert(nav.acknowledge_page(TEMP_PAGE));
  t += 10000; set_temp(15.5f, t); nav.refresh(s, samples, t, quiet);
  t += 31000; set_temp(15.4f, t); nav.refresh(s, samples, t, quiet);
  assert(nav.sensor_tier(TEMP_PAGE - PM1_PAGE) == -1);
  assert(!nav.acknowledged(TEMP_PAGE));
}

static void test_exempt_fallback_stability_lease_snooze_pinned() {
  SmartSettings s = make_settings();
  // Disable all 3 exempt pages (Clock, Assistant, Forecast); enable only Temp + Info.
  s.page_mask = (1u << TEMP_PAGE) | INFO_MASK;
  s.rotation_mask = (1u << TEMP_PAGE);
  s.home_page = TEMP_PAGE;
  s.productivity_mode = 4;
  std::array<PageSample, SENSOR_PAGES> samples{};
  NavigationContext ctx;
  SmartNavigation nav;
  nav.refresh(s, samples, 1000, ctx);

  // Exempt pages cannot be dismissed OR snoozed.
  assert(!nav.leave_page(CLOCK_PAGE, false, 1000) && !nav.leave_page(CLOCK_PAGE, true, 1000));
  assert(!nav.leave_page(ASSISTANT_PAGE, false, 1000) && !nav.leave_page(ASSISTANT_PAGE, true, 1000));
  assert(!nav.leave_page(FORECAST_PAGE, false, 1000) && !nav.leave_page(FORECAST_PAGE, true, 1000));

  // Pin Temp, dismiss Temp: allowed because Info remains; pin bit preserved; runtime_home falls back to Info.
  assert(nav.configure_dwell(TEMP_PAGE, 45, true));
  assert(nav.leave_page(TEMP_PAGE, false, 2000));
  nav.refresh(s, samples, 2000, ctx);
  assert(nav.pinned(TEMP_PAGE));
  assert(!in_swipe(nav, TEMP_PAGE) && in_swipe(nav, INFO_PAGE));
  assert(nav.runtime_home() == INFO_PAGE);

  // Last remaining page (Info) CANNOT be dismissed or snoozed (always has an eligible destination!).
  assert(!nav.leave_page(INFO_PAGE, false, 3000));
  assert(!nav.leave_page(INFO_PAGE, true, 3000));
  assert(nav.runtime_pages().size == 1 && nav.runtime_pages().ids[0] == INFO_PAGE);

  // Dashboard show_page lease makes dismissed Temp temporarily visible for 30 s without clearing acked_.
  assert(nav.show(s, TEMP_PAGE, 4000));
  nav.refresh(s, samples, 4000, ctx);
  assert(in_swipe(nav, TEMP_PAGE) && nav.acknowledged(TEMP_PAGE));
  nav.cancel_lease();  // swipe away cancels lease immediately
  nav.refresh(s, samples, 5000, ctx);
  assert(!in_swipe(nav, TEMP_PAGE) && nav.acknowledged(TEMP_PAGE));

  // Restore clears acked_ without modifying stored s.page_mask.
  const uint32_t stored_before = s.page_mask;
  nav.restore_dismissed();
  nav.refresh(s, samples, 6000, ctx);
  assert(s.page_mask == stored_before && in_swipe(nav, TEMP_PAGE) && nav.runtime_home() == TEMP_PAGE);

  // Snooze removes from swipe and rotation for 5 min, then expires cleanly.
  assert(nav.leave_page(TEMP_PAGE, true, 10000));
  nav.refresh(s, samples, 10000, ctx);
  assert(!in_swipe(nav, TEMP_PAGE) && !in_rotation(nav, TEMP_PAGE));
  nav.refresh(s, samples, 10000 + 300000u, ctx);
  assert(in_swipe(nav, TEMP_PAGE) && in_rotation(nav, TEMP_PAGE));

  // Page-ID stability when list shrinks/grows (resolve_stable_destination + PageSlider::rebind).
  VisiblePages a; a.ids = {CLOCK_PAGE, PM25_PAGE, CO2_PAGE, TEMP_PAGE, INFO_PAGE}; a.size = 5;
  VisiblePages b; b.ids = {CLOCK_PAGE, CO2_PAGE, TEMP_PAGE, INFO_PAGE}; b.size = 4;  // PM25 removed
  // Currently on CO2 (index 2 in a) -> stays on CO2 (index 1 in b).
  assert(resolve_stable_destination(a, 2, b, -1, CLOCK_PAGE) == 1);
  // Currently on PM25 (index 1 in a, which vanished) -> advances to next eligible page CO2 (index 1 in b)!
  assert(resolve_stable_destination(a, 1, b, -1, CLOCK_PAGE) == 1);
  PageSlider slider;
  slider.begin(5, 1000, 2);
  slider.rebind(4, 1, 2000, true);
  assert(slider.page() == 1 && slider.target_page() == 1 && !slider.animating());
}

int main() {
  test_downloads_and_router_reboot_sequence();
  test_network_180s_persistence_and_rollover();
  test_nas_backup_intel_productivity_info();
  test_sensors_tiers_opposite_side_and_custom_pages();
  test_exempt_fallback_stability_lease_snooze_pinned();
  return 0;
}
'''


def test_page_dismissal_matrix(tmp_path):
    compile_cpp(tmp_path, SOURCE, DISPLAY)


def test_advisor_notification_latches_independent_of_page_dismissal(tmp_path):
    components = tmp_path / "esphome/components"
    for name in ("cgdn1_advisor", "cgdn1_display"):
        shutil.copytree(ROOT / "components" / name, components / name, ignore=shutil.ignore_patterns("__pycache__"))
    compile_cpp(tmp_path, r'''
#include <cassert>
#include "esphome/components/cgdn1_advisor/advisor.h"
#include "esphome/components/cgdn1_display/smart_pages.h"
int main() {
  cgdn1_advisor::AdvisorEngine adv;
  cgdn1_advisor::AdvisorInputs in;
  in.co2 = 1600.0f; in.pm25 = 10.0f; in.temp = 23.0f; in.humi = 45.0f;
  adv.evaluate(in, 100000);
  assert(adv.current().severity == cgdn1_advisor::Severity::ALERT);
  assert(adv.should_popup());
  adv.mark_popped();
  assert(!adv.should_popup());
  esphome::cgdn1_display::SmartNavigation nav;
  assert(nav.acknowledge_page(esphome::cgdn1_display::CO2_PAGE));
  adv.evaluate(in, 110000);
  assert(!adv.should_popup());  // Dismissal does NOT cause the same alert to re-fire
  return 0;
}
''', tmp_path)


def test_firmware_wiring_signatures_stability_and_automation_show_page():
    prod = (ROOT / "cgdn1_prod.yaml").read_text(encoding="utf-8")
    for needle in (
        "context.dl_fid",
        "context.rtr_known",
        "context.net_known",
        "context.outlook_bits",
        "context.prod_start_seq",
        "context.info_nvs_low",
        "restore_dismissed",
        "resolve_stable_destination",
        "slider.rebind",
        "nav.effective_tap(pos)",
        "id(active_page_layout).index_of(p.param)",
    ):
        assert needle in prod, needle
    # Network dismissal must ignore net_st.restarted; Downloads must not mix in progress/bps.
    net_block_start = prod.index("context.net_fault_bits")
    net_block = prod[net_block_start:net_block_start + 500]
    assert "restarted" not in net_block
    dl_block_start = prod.index("context.dl_avail")
    dl_block = prod[dl_block_start:dl_block_start + 300]
    assert "progress" not in dl_block and "bps" not in dl_block
    # Automation SHOW_PAGE must translate page ID via index_of, never pass p.param directly.
    assert "goto_page(p.param" not in prod


def test_downloads_acknowledge_never_resurfaces_and_different_failure_does(tmp_path):
    """Verify G4 ack projection with merged update_downloads_events_ (smart_pages.h untouched)."""
    compile_cpp(tmp_path, r'''
#include <cassert>
#include <cstdint>
#include "smart_pages.h"
using namespace esphome::cgdn1_display;

static SmartSettings make_settings() {
  SmartSettings s;
  s.page_mask = ALL_PAGES;
  s.rotation_mask = ALL_PAGES & ~INFO_MASK;
  s.infra_modes = {INFRA_ACTIVE_OR_ATTENTION, INFRA_ATTENTION, INFRA_ATTENTION, INFRA_ATTENTION};
  s.smart_rotation = true;
  return s;
}

int main() {
  const auto s = make_settings();
  std::array<PageSample, SENSOR_PAGES> samples{};

  // 1. Two unacked failures {A, B} -> user dismisses Downloads -> dashboard acks A (failed: 2->1, fid: AB->B)
  //    Must NOT resurface immediately or after 180 s re-arm.
  SmartNavigation nav;
  NavigationContext ctx;
  ctx.infra_known = {true, true, true, true};
  ctx.infra_attention[0] = true;
  ctx.dl_avail = true;
  ctx.dl_failed = 2;
  ctx.dl_fid = 0x11111111u;
  ctx.dl_jobs = 0;

  nav.refresh(s, samples, 1000, ctx);
  assert(nav.leave_page(DOWNLOADS_PAGE, false, 2000));
  nav.refresh(s, samples, 2000, ctx);
  assert(nav.acknowledged(DOWNLOADS_PAGE));

  // Ack 1 of 2: count drops 2 -> 1, fid changes to hash(B).
  ctx.dl_failed = 1;
  ctx.dl_fid = 0x22222222u;
  nav.refresh(s, samples, 10000, ctx);
  assert(nav.acknowledged(DOWNLOADS_PAGE));
  nav.refresh(s, samples, 200000, ctx);  // > 180 s: lowers baseline to failed=1, fid=hash(B)
  assert(nav.acknowledged(DOWNLOADS_PAGE));

  // Different torrent C fails replacing B at unchanged count 1 (fid: hash(B) -> hash(C)): MUST resurface!
  ctx.dl_failed = 1;
  ctx.dl_fid = 0x33333333u;
  nav.refresh(s, samples, 201000, ctx);
  assert(!nav.acknowledged(DOWNLOADS_PAGE));

  // Same torrent escalates error 2 -> 3 (fid changes at count 1): MUST resurface!
  assert(nav.acknowledge_page(DOWNLOADS_PAGE));
  ctx.dl_fid = 0x44444444u;
  nav.refresh(s, samples, 202000, ctx);
  assert(!nav.acknowledged(DOWNLOADS_PAGE));

  // 2. Ack ALL failures (failed: 2 -> 0, fid: AB -> 0): must NEVER resurface dismissed page;
  //    then after 180 s re-arm, a brand new failure D (failed: 0 -> 1) MUST resurface.
  SmartNavigation nav2;
  NavigationContext ctx2;
  ctx2.infra_known = {true, true, true, true};
  ctx2.infra_attention[0] = true;
  ctx2.dl_avail = true;
  ctx2.dl_failed = 2;
  ctx2.dl_fid = 0xaaaa1111u;
  nav2.refresh(s, samples, 1000, ctx2);
  assert(nav2.leave_page(DOWNLOADS_PAGE, false, 2000));
  nav2.refresh(s, samples, 2000, ctx2);
  assert(nav2.acknowledged(DOWNLOADS_PAGE));

  ctx2.infra_attention[0] = false;
  ctx2.dl_failed = 0;
  ctx2.dl_fid = 0;
  nav2.refresh(s, samples, 5000, ctx2);
  assert(nav2.acknowledged(DOWNLOADS_PAGE));
  nav2.refresh(s, samples, 190000, ctx2);  // >= 180 s -> baseline lowered to 0, still dismissed
  assert(nav2.acknowledged(DOWNLOADS_PAGE));

  ctx2.infra_attention[0] = true;
  ctx2.dl_failed = 1;
  ctx2.dl_fid = 0xdddd4444u;
  nav2.refresh(s, samples, 191000, ctx2);
  assert(!nav2.acknowledged(DOWNLOADS_PAGE));
  return 0;
}
''', DISPLAY)
