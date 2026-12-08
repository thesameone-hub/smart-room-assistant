"""Host unit tests for BATCH G1: activity auto-focus, display hold, and user-action wake."""
from __future__ import annotations

from test_v030 import ROOT, compile_cpp

DISPLAY = ROOT / "components/cgdn1_display"

CPP_SOURCE = r'''
#include <cassert>
#include <cstdint>
#include <string>
#include "display_math.h"
#include "oled_protection.h"
#include "productivity.h"
#include "smart_pages.h"

using namespace esphome::cgdn1_display;
using namespace esphome::cgdn1_productivity;

static void test_start_view_selection_and_focus_request() {
  Engine eng;
  assert(!eng.holding());
  assert(eng.focused_slot() == -1);
  assert(!eng.take_focus_request());

  // Timer 0 start -> selects Timer 0, holds, raises focus request once.
  assert(eng.start_timer(0, 1000, 60000, "Tea"));
  assert(eng.holding());
  assert(eng.focused_slot() == 0);
  assert(eng.selected_view() == View::Timer && eng.selected_timer() == 0);
  assert(eng.take_focus_request());
  assert(!eng.take_focus_request());

  // Timer 2 start while Timer 0 is running -> focuses Timer 2 (most recent explicit start).
  assert(eng.start_timer(2, 2000, 120000, "Pasta"));
  assert(eng.holding());
  assert(eng.focused_slot() == 2);
  assert(eng.selected_view() == View::Timer && eng.selected_timer() == 2);
  assert(eng.take_focus_request());

  // Stopwatch start -> focuses Stopwatch.
  assert(eng.start_stopwatch(3000));
  assert(eng.holding() && eng.focused_slot() == 3);
  assert(eng.selected_view() == View::Stopwatch);
  assert(eng.take_focus_request());

  // Focus start -> focuses Focus.
  FocusSettings fs;
  fs.work = 60000;
  fs.rest = 60000;
  fs.long_rest = 60000;
  fs.cycles = 2;
  assert(eng.start_focus(4000, fs));
  assert(eng.holding() && eng.focused_slot() == 4);
  assert(eng.selected_view() == View::Focus);
  assert(eng.take_focus_request());

  // view select does NOT raise focus_request; selecting Agenda or another slot releases hold.
  assert(apply_command(eng, "view select 3 0", 4500, 0));  // View::Focus still matches slot 4
  assert(eng.holding() && !eng.take_focus_request());
  assert(apply_command(eng, "view select 4 0", 4600, 0));  // View::Agenda -> releases hold
  assert(!eng.holding() && !eng.take_focus_request());

  // Restart Timer 0 -> re-focuses Timer 0 and holds.
  assert(eng.command(eng.timers[0], Action::Restart, 5000));
  assert(eng.holding() && eng.focused_slot() == 0);
  assert(eng.selected_view() == View::Timer && eng.selected_timer() == 0);
  assert(eng.take_focus_request());

  // Selecting another timer slot via view select releases hold.
  assert(apply_command(eng, "view select 1 2", 5100, 0));
  assert(!eng.holding() && !eng.take_focus_request());
}

static void test_pause_resume_cancel_reset_extend_skip() {
  Engine eng;
  assert(eng.start_timer(0, 1000, 60000, "T0"));
  assert(eng.take_focus_request());
  assert(eng.start_timer(1, 2000, 60000, "T1"));
  assert(eng.take_focus_request());
  assert(eng.focused_slot() == 1 && eng.holding());

  // Pausing non-focused Timer 0 does NOT release Timer 1's hold.
  assert(eng.command(eng.timers[0], Action::Pause, 3000));
  assert(eng.holding() && eng.focused_slot() == 1);
  assert(!eng.take_focus_request());

  // Extending Timer 1 preserves hold without yanking if previously released.
  assert(eng.command(eng.timers[1], Action::Extend, 3500, 30000));
  assert(eng.holding() && !eng.take_focus_request());
  eng.release_hold();
  assert(!eng.holding());
  assert(eng.command(eng.timers[1], Action::Extend, 3600, 30000));
  assert(!eng.holding() && !eng.take_focus_request());

  // Resuming Timer 0 focuses Timer 0 and re-engages hold.
  assert(eng.command(eng.timers[0], Action::Resume, 4000));
  assert(eng.holding() && eng.focused_slot() == 0);
  assert(eng.selected_view() == View::Timer && eng.selected_timer() == 0);
  assert(eng.take_focus_request());

  // Pausing focused Timer 0 releases hold even while Timer 1 is still running.
  assert(eng.command(eng.timers[0], Action::Pause, 5000));
  assert(!eng.holding() && eng.running());
  assert(!eng.take_focus_request());

  // Resuming Timer 0 re-focuses and holds again.
  assert(eng.command(eng.timers[0], Action::Resume, 6000));
  assert(eng.holding() && eng.focused_slot() == 0 && eng.take_focus_request());

  // Cancelling focused Timer 0 releases hold.
  assert(eng.command(eng.timers[0], Action::Cancel, 7000));
  assert(!eng.holding());

  // Reset on focused Stopwatch releases hold.
  assert(eng.start_stopwatch(8000));
  assert(eng.take_focus_request() && eng.holding());
  assert(eng.command(eng.stopwatch, Action::Reset, 9000));
  assert(!eng.holding());

  // Focus Skip: manual mode -> Waiting releases hold; automatic mode -> preserves hold without yanking.
  FocusSettings manual_fs;
  manual_fs.work = manual_fs.rest = manual_fs.long_rest = 60000;
  manual_fs.cycles = 2;
  manual_fs.automatic = false;
  assert(eng.start_focus(10000, manual_fs));
  assert(eng.take_focus_request() && eng.holding());
  assert(eng.command(eng.focus, Action::Skip, 11000));
  assert(eng.focus.state == State::Waiting && !eng.holding() && !eng.take_focus_request());
  assert(eng.command(eng.focus, Action::Resume, 12000));
  assert(eng.holding() && eng.take_focus_request());
  assert(eng.command(eng.focus, Action::Cancel, 12500));
  assert(!eng.holding());

  FocusSettings auto_fs = manual_fs;
  auto_fs.automatic = true;
  assert(eng.start_focus(13000, auto_fs));
  assert(eng.take_focus_request() && eng.holding());
  assert(eng.command(eng.focus, Action::Skip, 14000));  // Focus -> ShortBreak (Running)
  assert(eng.focus.state == State::Running && eng.holding() && !eng.take_focus_request());
  eng.release_hold();  // User swiped away
  assert(eng.command(eng.focus, Action::Skip, 15000));  // ShortBreak -> Focus (Running)
  assert(eng.focus.state == State::Running && !eng.holding() && !eng.take_focus_request());
  assert(eng.command(eng.focus, Action::Skip, 16000));  // Focus -> LongBreak (Running)
  assert(eng.command(eng.focus, Action::Skip, 17000));  // LongBreak -> Complete
  assert(eng.focus.state == State::Complete && !eng.holding());
}

static void test_completion_and_automatic_focus_transitions() {
  Engine eng;
  unsigned completed = 0;
  auto notify = [&](Category, size_t, const char *, const char *, const char *) { ++completed; };

  // Timer 0 (120 s) and focused Timer 1 (60 s): when Timer 1 completes, hold releases,
  // completion callback fires, and view stays pinned on Timer 1 (NO auto-switch to Timer 0).
  assert(eng.start_timer(0, 1000, 120000, "Long"));
  assert(eng.take_focus_request());
  assert(eng.start_timer(1, 2000, 60000, "Short"));
  assert(eng.take_focus_request());
  assert(eng.holding() && eng.focused_slot() == 1);

  eng.tick(62000, 0, notify);
  assert(completed == 1);
  assert(eng.timers[1].state == State::Complete);
  assert(eng.timers[0].state == State::Running);
  assert(!eng.holding());
  assert(!eng.take_focus_request());
  assert(eng.selected_view() == View::Timer && eng.selected_timer() == 1);

  // Automatic Focus: stays held across Focus -> ShortBreak if user stayed;
  // does NOT re-enable hold or yank after release_hold() (swipe away).
  FocusSettings auto_fs;
  auto_fs.work = auto_fs.rest = auto_fs.long_rest = 60000;
  auto_fs.cycles = 2;
  auto_fs.automatic = true;
  assert(eng.start_focus(70000, auto_fs));
  assert(eng.take_focus_request() && eng.holding());
  eng.tick(130000, 0, notify);  // Focus -> ShortBreak (automatic, still Running)
  assert(eng.phase == Phase::ShortBreak && eng.focus.state == State::Running);
  assert(eng.holding() && !eng.take_focus_request());

  eng.release_hold();  // User swiped away
  eng.tick(190000, 0, notify);  // ShortBreak -> Focus cycle 2 (automatic)
  assert(eng.phase == Phase::Focus && eng.cycle == 2 && eng.focus.state == State::Running);
  assert(!eng.holding() && !eng.take_focus_request());

  // Manual Focus: entering State::Waiting releases hold; Resume re-focuses & holds.
  assert(eng.command(eng.focus, Action::Cancel, 195000));
  FocusSettings man_fs = auto_fs;
  man_fs.automatic = false;
  assert(eng.start_focus(200000, man_fs));
  assert(eng.take_focus_request() && eng.holding());
  eng.tick(260000, 0, notify);  // Focus -> ShortBreak (Waiting)
  assert(eng.focus.state == State::Waiting && !eng.holding() && !eng.take_focus_request());
  assert(eng.command(eng.focus, Action::Resume, 265000));
  assert(eng.focus.state == State::Running && eng.holding() && eng.take_focus_request());
}

static void test_smart_navigation_resurface_and_modes() {
  SmartSettings s;
  s.page_mask = ALL_PAGES;
  s.rotation_mask = ALL_PAGES;
  s.home_page = CLOCK_PAGE;
  s.productivity_mode = 0;

  std::array<PageSample, SENSOR_PAGES> samples{};
  SmartNavigation nav;
  NavigationContext ctx;
  nav.refresh(s, samples, 1000, ctx);

  // Dismiss both CO2 and Productivity; resurface_page(PRODUCTIVITY_PAGE) clears ONLY Productivity.
  assert(nav.leave_page(CO2_PAGE, false, 2000));
  assert(nav.leave_page(PRODUCTIVITY_PAGE, false, 2000));
  nav.refresh(s, samples, 2000, ctx);
  assert(nav.acknowledged(CO2_PAGE) && nav.acknowledged(PRODUCTIVITY_PAGE));
  assert(nav.runtime_pages().index_of(PRODUCTIVITY_PAGE) < 0);

  nav.resurface_page(PRODUCTIVITY_PAGE);
  ctx.productivity_active = true;
  ctx.productivity_hold = true;
  nav.refresh(s, samples, 3000, ctx);
  assert(nav.acknowledged(CO2_PAGE));
  assert(!nav.acknowledged(PRODUCTIVITY_PAGE));
  assert(nav.runtime_pages().index_of(PRODUCTIVITY_PAGE) >= 0);

  // Snoozed Productivity also resurfaces via resurface_page (e.g. on explicit Resume),
  // leaving another snoozed page intact and stored SmartSettings untouched.
  assert(nav.leave_page(PM25_PAGE, true, 4000));
  assert(nav.leave_page(PRODUCTIVITY_PAGE, true, 4000));
  ctx.productivity_hold = false;
  nav.refresh(s, samples, 4000, ctx);
  assert((nav.snoozed_mask() & (1u << PM25_PAGE)) != 0);
  assert((nav.snoozed_mask() & (1u << PRODUCTIVITY_PAGE)) != 0);
  assert(nav.runtime_pages().index_of(PRODUCTIVITY_PAGE) < 0);

  nav.resurface_page(PRODUCTIVITY_PAGE);
  ctx.productivity_hold = true;
  nav.refresh(s, samples, 5000, ctx);
  assert((nav.snoozed_mask() & (1u << PM25_PAGE)) != 0);
  assert((nav.snoozed_mask() & (1u << PRODUCTIVITY_PAGE)) == 0);
  assert(nav.runtime_pages().index_of(PRODUCTIVITY_PAGE) >= 0);
  assert(s.page_mask == ALL_PAGES);

  // Dismiss/Snooze of Productivity releases hold without cancelling running timer.
  Engine eng;
  assert(eng.start_timer(0, 6000, 60000, "Work"));
  assert(eng.take_focus_request() && eng.holding());
  assert(nav.leave_page(PRODUCTIVITY_PAGE, false, 6500));
  eng.release_hold();
  assert(!eng.holding() && eng.timers[0].state == State::Running);

  // productivity_mode == 4 (page disabled): NEVER shows Productivity even if productivity_hold == true.
  SmartSettings disabled = s;
  disabled.productivity_mode = 4;
  nav.resurface_page(PRODUCTIVITY_PAGE);
  ctx.productivity_active = true;
  ctx.productivity_attention = true;
  ctx.productivity_hold = true;
  nav.refresh(disabled, samples, 7000, ctx);
  assert((nav.effective().page_mask & PRODUCTIVITY_MASK) == 0);
  assert(nav.runtime_pages().index_of(PRODUCTIVITY_PAGE) < 0);

  // productivity_mode == 2 (Attention): shows Productivity while productivity_hold == true,
  // drops it once released, and resolve_stable_destination advances cleanly when swiped away.
  SmartSettings attn_mode = s;
  attn_mode.productivity_mode = 2;
  ctx.productivity_active = true;
  ctx.productivity_attention = false;
  ctx.productivity_hold = true;
  nav.refresh(attn_mode, samples, 8000, ctx);
  const auto held_layout = nav.runtime_pages();
  const int prod_idx = held_layout.index_of(PRODUCTIVITY_PAGE);
  assert(prod_idx >= 0);
  assert(resolve_stable_destination(held_layout, 0, held_layout, PRODUCTIVITY_PAGE, CLOCK_PAGE) == prod_idx);

  // Simulate swipe left from Productivity to next page in held_layout, then release hold.
  const int swipe_target_idx = (prod_idx + 1) % held_layout.size;
  const int swipe_target_id = held_layout.ids[swipe_target_idx];
  ctx.productivity_hold = false;
  nav.refresh(attn_mode, samples, 9000, ctx);
  const auto released_layout = nav.runtime_pages();
  assert(released_layout.index_of(PRODUCTIVITY_PAGE) < 0);
  const int dest = resolve_stable_destination(held_layout, swipe_target_idx, released_layout, -1, CLOCK_PAGE);
  assert(released_layout.ids[dest] == swipe_target_id);
}

static void test_oled_protection_hold_and_user_action_wake() {
  // 1. Held Productivity page: no auto-rotate or home return; pixel shift, dimming, sleep, and counting continue.
  {
    OledProtectionEngine prot;
    auto cfg = preset_config(ProtectionMode::BALANCED);
    cfg.auto_rotate = false;  // held
    cfg.home_return_ms = 0u;  // held
    cfg.home_page = 0;
    prot.set_config(cfg);

    Engine eng;
    assert(eng.start_timer(0, 1000, 1200000, "20m"));
    assert(eng.take_focus_request() && eng.holding());

    OledProtectionInputs in;
    in.configured_brightness_pct = 80.0f;
    in.pages_begun = true;
    in.current_page = 2;

    in.now_ms = 1000u;
    auto d = prot.tick(in);
    assert(d.state == OledPowerState::ON_ACTIVE && d.panel_on);
    assert(!d.request_page_advance && !d.request_home_return);

    // 20 s: pixel shift advances, no rotation/home return.
    in.now_ms = 21000u;
    d = prot.tick(in);
    assert((d.shift_x != 0 || d.shift_y != 0) && !d.request_page_advance && !d.request_home_return);

    // 2 min: dims normally, still no rotation/home return.
    in.now_ms = 121000u;
    d = prot.tick(in);
    assert(d.state == OledPowerState::ON_DIMMED && d.panel_on);
    assert(!d.request_page_advance && !d.request_home_return);

    // 15 min: sleeps normally while timer keeps counting accurately.
    in.now_ms = 901000u;
    d = prot.tick(in);
    assert(d.state == OledPowerState::OFF_SLEEP && !d.panel_on);
    eng.tick(901000u, 0, [](auto, auto, auto, auto, auto) {});
    assert(eng.timers[0].state == State::Running && eng.timers[0].remaining() == 300000u);
    assert(eng.holding());
  }

  // 2. Activity start wake from OFF_SLEEP / ON_DIMMED: capped at 15 s, does NOT reset inactivity,
  //    does NOT extend while active, and does NOT consume notification cooldown or rolling budget!
  {
    OledProtectionEngine prot;
    auto cfg = preset_config(ProtectionMode::BALANCED);
    prot.set_config(cfg);

    OledProtectionInputs in;
    in.configured_brightness_pct = 100.0f;
    in.pages_begun = true;
    in.now_ms = 1000u;
    prot.tick(in);

    // Reach OFF_SLEEP at 15 min (t = 901,000 ms).
    in.now_ms = 901000u;
    auto d = prot.tick(in);
    assert(d.state == OledPowerState::OFF_SLEEP && !d.panel_on);

    // Activity start requests 30 s wake -> capped at 15 s!
    assert(prot.request_user_action_wake(901000u, 30000u, false));
    // Repeated call while active does NOT extend.
    assert(!prot.request_user_action_wake(905000u, 15000u, false));

    // At +10 s: still awake, idle_ms NOT reset!
    in.now_ms = 911000u;
    d = prot.tick(in);
    assert(d.state == OledPowerState::ON_NOTIFY_WAKE && d.panel_on);
    assert(prot.idle_ms(in.now_ms) == 910000u);

    // clear_notify_wake() does NOT clobber user-action wake!
    prot.clear_notify_wake();
    in.now_ms = 915999u;
    d = prot.tick(in);
    assert(d.state == OledPowerState::ON_NOTIFY_WAKE && d.panel_on);

    // At +15 s (original expiry, NOT extended by the +4 s call): returns to OFF_SLEEP!
    in.now_ms = 916000u;
    d = prot.tick(in);
    assert(d.state == OledPowerState::OFF_SLEEP && !d.panel_on);

    // CRITICAL: 1-minute timer completes 60 s after start (well within 120 s notification cooldown).
    // Even after 3 more activity wakes, non-urgent notification wake MUST still succeed!
    for (uint32_t k = 0; k < 3; ++k) {
      const uint32_t t = 920000u + k * 20000u;
      assert(prot.request_user_action_wake(t, 10000u, false));
      in.now_ms = t + 10000u;
      d = prot.tick(in);
      assert(d.state == OledPowerState::OFF_SLEEP);
    }

    const uint32_t complete_t = 961000u;  // 60 s after initial timer start, 1 s after last user-action wake!
    assert(prot.request_notify_wake(complete_t, 15000u, false, false));
    in.now_ms = complete_t;
    in.notify_active = true;
    d = prot.tick(in);
    assert(d.state == OledPowerState::ON_NOTIFY_WAKE && d.panel_on);

    // Notification clears -> returns to OFF_SLEEP (and held activity stays on underlying page).
    in.notify_active = false;
    prot.clear_notify_wake();
    in.now_ms = complete_t + 5000u;
    d = prot.tick(in);
    assert(d.state == OledPowerState::OFF_SLEEP && !d.panel_on);
  }

  // 3. Rollover-safe expiry across UINT32_MAX -> 0 (including start + dur == 0 exact wrap!).
  {
    OledProtectionEngine prot;
    OledProtectionInputs in;
    in.pages_begun = true;
    in.now_ms = 0xFF000000u;
    prot.tick(in);
    in.now_ms = 0xFFFFC569u;  // exact 14999 ms before wrap -> start + 15000 == 0!
    assert(prot.tick(in).state == OledPowerState::OFF_SLEEP);
    assert(prot.request_user_action_wake(in.now_ms, 15000u, false));
    assert(!prot.request_user_action_wake(0xFFFFD000u, 15000u, false));  // no extend across near-wrap
    in.now_ms = 0xFFFFFFFFu;
    assert(prot.tick(in).state == OledPowerState::ON_NOTIFY_WAKE);
    in.now_ms = 0u;  // 0 - 0xFFFFC569 == 14999 < 15000? Wait: 0x100000000 - 0xFFFFC569 = 0x3A97 = 14999
    assert(prot.tick(in).state == OledPowerState::ON_NOTIFY_WAKE);
    in.now_ms = 1u;  // elapsed == 15000 -> expired!
    assert(prot.tick(in).state == OledPowerState::OFF_SLEEP);
  }

  // 4. Respects manual_off, quiet_night, OTA, power-down; cleared by touch and manual display actions.
  {
    OledProtectionEngine prot;
    OledProtectionInputs in;
    in.pages_begun = true;
    in.now_ms = 1000u;
    prot.tick(in);
    in.now_ms = 901000u;
    assert(prot.tick(in).state == OledPowerState::OFF_SLEEP);

    // Quiet night blocks wake; non-quiet night allows wake then returns to OFF_NIGHT.
    assert(!prot.request_user_action_wake(901000u, 15000u, true));
    in.night_dark = true;
    assert(prot.tick(in).state == OledPowerState::OFF_NIGHT);
    assert(prot.request_user_action_wake(902000u, 15000u, false));
    in.now_ms = 902000u;
    assert(prot.tick(in).state == OledPowerState::ON_NOTIFY_WAKE);
    in.now_ms = 917000u;
    assert(prot.tick(in).state == OledPowerState::OFF_NIGHT);
    in.night_dark = false;

    // Manual off blocks wake and clears active wake.
    assert(prot.request_user_action_wake(920000u, 15000u, false));
    prot.set_manual_off(true, 921000u);
    assert(!prot.request_user_action_wake(921000u, 15000u, false));
    in.now_ms = 921000u;
    assert(prot.tick(in).state == OledPowerState::OFF_MANUAL);

    // Manual display ON clears wake and returns to ON_ACTIVE.
    prot.set_manual_off(false, 922000u);
    in.now_ms = 922000u;
    assert(prot.tick(in).state == OledPowerState::ON_ACTIVE);

    // Touch clears active user-action wake and transitions to ON_ACTIVE.
    in.now_ms = 922000u + 900000u;
    assert(prot.tick(in).state == OledPowerState::OFF_SLEEP);
    assert(prot.request_user_action_wake(in.now_ms, 15000u, false));
    assert(prot.tick(in).state == OledPowerState::ON_NOTIFY_WAKE);
    assert(!prot.on_touch(in.now_ms + 1000u, true));  // already on in notify wake -> user can interact
    in.now_ms += 1000u;
    assert(prot.tick(in).state == OledPowerState::ON_ACTIVE);

    // OTA and power-down block wake and clear any active user-action wake.
    in.now_ms += 900000u;
    assert(prot.tick(in).state == OledPowerState::OFF_SLEEP);
    assert(prot.request_user_action_wake(in.now_ms, 15000u, false));
    in.ota_active = true;
    assert(prot.tick(in).state == OledPowerState::ON_OTA);
    assert(!prot.request_user_action_wake(in.now_ms + 100u, 15000u, false));
    in.ota_active = false;
    in.now_ms += 200u;
    assert(prot.tick(in).state == OledPowerState::OFF_SLEEP);  // was cleared during OTA

    assert(prot.request_user_action_wake(in.now_ms, 15000u, false));
    in.powering_off = true;
    assert(prot.tick(in).state == OledPowerState::OFF_POWERING_DOWN);
    assert(!prot.request_user_action_wake(in.now_ms + 100u, 15000u, false));
  }
}

int main() {
  test_start_view_selection_and_focus_request();
  test_pause_resume_cancel_reset_extend_skip();
  test_completion_and_automatic_focus_transitions();
  test_smart_navigation_resurface_and_modes();
  test_oled_protection_hold_and_user_action_wake();
  return 0;
}
'''


def test_activity_focus_and_wake_cpp(tmp_path):
    compile_cpp(tmp_path, CPP_SOURCE, DISPLAY)


def test_activity_focus_yaml_wiring():
    prod = (ROOT / "cgdn1_prod.yaml").read_text(encoding="utf-8")
    mqtt = (ROOT / "packages/prod_mqtt.yaml").read_text(encoding="utf-8")

    for needle in (
        "- id: productivity_apply_focus",
        "nav.resurface_page(PRODUCTIVITY_PAGE)",
        "nav.cancel_lease()",
        "request_user_action_wake",
        "context.productivity_hold = id(productivity).holding();",
        "!context.productivity_hold",
        "shown == PRODUCTIVITY_PAGE && id(productivity).holding()",
        "id(productivity).release_hold()",
        "pin.notify_active = id(notify_q).active();",
    ):
        assert needle in prod, f"missing in cgdn1_prod.yaml: {needle}"

    # Verify productivity_apply_focus does NOT reuse request_notify_wake.
    focus_start = prod.index("- id: productivity_apply_focus")
    focus_end = prod.index("- id: productivity_control_local", focus_start)
    focus_block = prod[focus_start:focus_end]
    assert "request_notify_wake" not in focus_block
    assert "request_user_action_wake" in focus_block

    # Verify notify_sync retains unconditional clear_notify_wake when !nq.active().
    ns_start = prod.index("- id: notify_sync")
    ns_end = prod.index("- id: oled_protect_sync", ns_start)
    ns_block = prod[ns_start:ns_end]
    assert "if (!nq.active()) {" in ns_block
    assert "id(oled_protect).clear_notify_wake();" in ns_block

    # Verify MQTT control path calls productivity_apply_focus and releases hold on SHOW_PAGE away.
    assert "id(productivity_apply_focus).execute();" in mqtt
    assert "if (page != PRODUCTIVITY_PAGE) id(productivity).release_hold();" in mqtt
