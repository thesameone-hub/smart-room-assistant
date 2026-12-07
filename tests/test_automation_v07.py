from test_v030 import ROOT, compile_cpp


def test_automation_engine(tmp_path):
    compile_cpp(tmp_path, r'''
#include <cassert>
#include "automation.h"
using namespace cgdn1_advisor::automation;

static Inputs in_at(uint32_t t, float co2, uint32_t age = 1000) {
  Inputs in;
  in.now_s = t;
  in.known[size_t(Metric::CO2)] = true;
  in.value[size_t(Metric::CO2)] = co2;
  in.age_ms[size_t(Metric::CO2)] = age;
  return in;
}

static Rule co2_rule() {
  Rule r = template_rule(0, 1);  // 1200 ppm, hysteresis 100, 300 s, 1800 s cooldown
  return r;
}

int main() {
  // Validation: every template is valid; hostile definitions are rejected.
  for (uint8_t i = 0; i < TEMPLATE_COUNT; i++) assert(valid_rule(template_rule(i, 1 + i)));
  Rule bad = co2_rule(); bad.id = 0; assert(!valid_rule(bad));
  bad = co2_rule(); bad.id = MAX_RULES + 1; assert(!valid_rule(bad));
  bad = co2_rule(); bad.threshold = 100; assert(!valid_rule(bad));
  bad = co2_rule(); bad.threshold = NAN; assert(!valid_rule(bad));
  bad = co2_rule(); bad.hysteresis = -1; assert(!valid_rule(bad));
  bad = co2_rule(); bad.cooldown_s = 10; assert(!valid_rule(bad));
  bad = co2_rule(); bad.duration_s = MAX_DURATION_S + 1; assert(!valid_rule(bad));
  bad = co2_rule(); bad.window_end = 1440; assert(!valid_rule(bad));
  bad = co2_rule(); bad.action = Action::NOTIFY; bad.param = 8; assert(!valid_rule(bad));
  bad = co2_rule(); bad.action = Action::SHOW_PAGE; bad.param = 18; assert(!valid_rule(bad));
  bad = co2_rule(); bad.action = static_cast<Action>(9); assert(!valid_rule(bad));

  Engine e;
  assert(!e.set_rule(bad));
  assert(e.set_rule(co2_rule()));

  // Duration: must hold 300 s continuously; a dip resets the clock.
  e.evaluate(in_at(0, 1500));
  assert(e.status(1).last == Outcome::WAITING_DURATION);
  e.evaluate(in_at(200, 900));
  e.evaluate(in_at(210, 1500));
  e.evaluate(in_at(450, 1500));
  assert(e.queued() == 0 && e.status(1).last == Outcome::WAITING_DURATION);
  e.evaluate(in_at(510, 1500));
  assert(e.queued() == 1 && e.status(1).last == Outcome::FIRED && e.status(1).fired == 1);
  Pending p;
  assert(e.pop(p) && p.rule == 1 && p.action == Action::NOTIFY && !e.pop(p));

  // Duplicate prevention + hysteresis: staying high, or hovering inside the band, never re-fires.
  e.evaluate(in_at(600, 1500));
  assert(e.queued() == 0 && e.status(1).last == Outcome::DUPLICATE);
  e.evaluate(in_at(700, 1150));  // inside band (1100..1200): still latched
  assert(e.queued() == 0);
  e.evaluate(in_at(710, 1300));
  assert(e.queued() == 0);

  // Clears below 1100; a new episode inside the 1800 s cooldown is held back.
  e.evaluate(in_at(800, 1000));
  e.evaluate(in_at(900, 1500));
  e.evaluate(in_at(1300, 1500));
  assert(e.queued() == 0 && e.status(1).last == Outcome::COOLDOWN);
  e.evaluate(in_at(2400, 1500));  // 510 + 1800 = 2310 elapsed
  assert(e.queued() == 1);
  assert(e.pop(p));

  // Freshness: stale or unknown samples never fire and reset the duration clock.
  Engine f;
  assert(f.set_rule(co2_rule()));
  f.evaluate(in_at(0, 1500));
  f.evaluate(in_at(400, 1500, MAX_SAMPLE_AGE_MS + 1));
  assert(f.status(1).last == Outcome::STALE && f.queued() == 0);
  f.evaluate(in_at(410, 1500));
  f.evaluate(in_at(500, 1500));
  assert(f.queued() == 0);
  Inputs unknown = in_at(900, 1500); unknown.known[size_t(Metric::CO2)] = false;
  f.evaluate(unknown);
  assert(f.status(1).last == Outcome::STALE);

  // Dry-run on a copy reports the outcome without mutating the live engine.
  Engine g;
  Rule instant = co2_rule(); instant.duration_s = 0;
  assert(g.set_rule(instant));
  Engine preview = g;
  preview.evaluate(in_at(0, 1500), true);
  assert(preview.status(1).last == Outcome::DRY_RUN_WOULD_FIRE && preview.queued() == 0);
  assert(g.status(1).last == Outcome::NONE && g.queued() == 0);
  g.evaluate(in_at(0, 1500));
  assert(g.queued() == 1);

  // Time windows: wrap past midnight, and never match without synchronised time.
  Engine w;
  Rule night = instant; night.window_start = 22 * 60; night.window_end = 7 * 60;
  assert(w.set_rule(night));
  Inputs a = in_at(0, 1500); a.time_valid = true; a.minute_of_day = 12 * 60;
  w.evaluate(a);
  assert(w.status(1).last == Outcome::OUTSIDE_WINDOW && w.queued() == 0);
  a.minute_of_day = 23 * 60 + 30; a.now_s = 10;
  w.evaluate(a);
  assert(w.queued() == 1);
  Engine w2; assert(w2.set_rule(night));
  Inputs b = in_at(0, 1500); b.time_valid = false; b.minute_of_day = 23 * 60;
  w2.evaluate(b);
  assert(w2.queued() == 0);

  // Bounded queue and hourly budget (loop prevention): many rules cannot flood the actions.
  Engine q;
  for (uint8_t i = 1; i <= MAX_RULES; i++) {
    Rule r = instant; r.id = i; assert(q.set_rule(r));
  }
  q.evaluate(in_at(0, 1500));
  assert(q.queued() == QUEUE_SIZE);
  uint8_t full = 0;
  for (uint8_t i = 1; i <= MAX_RULES; i++) full += q.status(i).last == Outcome::QUEUE_FULL;
  assert(full == MAX_RULES - QUEUE_SIZE);
  while (q.pop(p)) {}
  Engine budget;
  Rule rapid = instant; rapid.cooldown_s = MIN_COOLDOWN_S;
  assert(budget.set_rule(rapid));
  uint32_t t = 0, fires = 0;
  for (int i = 0; i < 30; i++, t += 100) {
    budget.evaluate(in_at(t, 1500));
    budget.evaluate(in_at(t + 50, 1000));  // clear between episodes
    while (budget.pop(p)) fires++;
  }
  budget.evaluate(in_at(t, 1500));
  assert(fires == HOURLY_BUDGET && budget.status(1).last == Outcome::RATE_LIMITED);
  budget.evaluate(in_at(t + 4000, 1500));  // budget rolls after an hour
  assert(budget.queued() == 1);

  // Disabling or clearing a rule removes pending behaviour.
  Rule off = instant; off.enabled = false;
  Engine d; assert(d.set_rule(off));
  d.evaluate(in_at(0, 1500));
  assert(d.status(1).last == Outcome::DISABLED && d.queued() == 0);
  assert(d.clear_rule(1) && d.rule(1).id == 0 && !d.clear_rule(0));

  // Boolean productivity trigger.
  Engine bt; Rule timer = template_rule(4, 2); assert(bt.set_rule(timer));
  Inputs tin; tin.now_s = 5; tin.known[size_t(Metric::TIMER_DONE)] = true;
  tin.value[size_t(Metric::TIMER_DONE)] = 1; tin.age_ms[size_t(Metric::TIMER_DONE)] = 0;
  bt.evaluate(tin);
  assert(bt.pop(p) && p.action == Action::WAKE_OLED);
  // Execution records: one per outcome transition, usable for V0.8 history.
  assert(bt.record_seq() == 1 && bt.record(0).seq == 1 && bt.record(0).rule == 2 &&
         bt.record(0).outcome == Outcome::FIRED && bt.record(0).action == Action::WAKE_OLED);
  bt.evaluate(tin);  // same outcome class persists: duplicate episode, one new transition only
  assert(bt.record_seq() == 2 && bt.record(1).outcome == Outcome::DUPLICATE);
  bt.evaluate(tin);
  assert(bt.record_seq() == 2);
  return 0;
}
''', tmp_path, ROOT / "components/cgdn1_advisor")


def test_rule_editor_contract():
    import shutil, subprocess
    node = shutil.which("node")
    if node is None:
        import pytest
        pytest.skip("node unavailable")
    out = subprocess.run([node, str(ROOT / "tests/fixtures/v070-rules.js"), str(ROOT / "integrations/dashboard/dashboard-pages.js")],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr


def test_page_layout_save_contract():
    import shutil, subprocess
    node = shutil.which("node")
    if node is None:
        import pytest
        pytest.skip("node unavailable")
    out = subprocess.run([node, str(ROOT / "tests/fixtures/v070-page-save.cjs")], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
