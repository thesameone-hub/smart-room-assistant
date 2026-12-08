"""Host C++ tests for environmental intelligence refinements (stale outdoor, step/cooking/window, rollover, action tracker)."""
from test_v030 import ROOT, compile_cpp


def test_advisor_refinements(tmp_path):
    compile_cpp(tmp_path, r'''
#include <cassert>
#include <cmath>
#include "trends.h"
#include "predictor.h"
#include "ventilation.h"
#include "action_tracker.h"
#include "advisor.h"

using namespace cgdn1_advisor;

int main() {
  // 1. Stale outdoor temp must not populate temp_delta_c when outdoor_fresh == false.
  {
    VentilationInputs vi{};
    vi.co2 = 900.0f; vi.co2_fresh = true;
    vi.temp = 24.0f; vi.temp_fresh = true;
    vi.outdoor_temp = 38.0f; vi.outdoor_pm25 = 12.0f;
    vi.outdoor_fresh = false;
    auto out = VentilationEngine::evaluate(vi);
    assert(out.state == VentState::UNAVAILABLE);
    assert(std::isnan(out.temp_delta_c));
  }

  // 2. (Predictor step-change tightening was evaluated and deliberately NOT applied: see docs/LIMITATIONS.md.)

  // 3. TrendTracker::clear() resets warming_up_ and TrendWindow survives 32-bit millis() wraparound.
  {
    TrendTracker tr;
    tr.sample(10000u, 500.0f, 10.0f, 12.0f, 23.0f, 45.0f, 8.0f, 10000u);  // warming_up_ = true
    tr.clear();
    uint32_t wrap_base = 0xFFFF0000u;
    for (int i = 0; i < 5; ++i) {
      uint32_t ts = wrap_base + static_cast<uint32_t>(i) * 60000u;  // wraps across 0
      tr.sample(ts, 500.0f + i * 20.0f, 10.0f, 12.0f, 23.0f, 45.0f, 8.0f, 120000u + i * 60000u);
    }
    auto snap = tr.snapshot(wrap_base + 4u * 60000u);
    assert(snap.co2_detail.fresh && snap.co2_detail.sample_count == 5);
  }

  // 4. Advisor outdoor_favorable agrees with Ventilation when indoor PM2.5 is very clean (5) and outdoor is clean (20).
  {
    AdvisorEngine adv;
    AdvisorInputs in{};
    in.co2 = 1200.0f; in.pm25 = 5.0f; in.temp = 24.0f; in.humi = 45.0f;
    in.outdoor_pm25 = 20.0f; in.uptime_ms = 300000u;
    auto rec = adv.evaluate(in, 300000u);
    assert(rec.code == AdviceCode::CO2_HIGH);
    assert(rec.outdoor_air == OutdoorAir::FAVORABLE);
  }

  // 5. ActionTracker: no premature TARGET_REACHED at 10s, and stale CO2 ring is not reused when only temp updated.
  {
    ActionTracker at;
    uint32_t s = 1700000000u;
    at.note_baseline_sample(s, {1200.0f, 10.0f, 12.0f, 24.0f, 45.0f});
    at.note_baseline_sample(s + 400, {NAN, 10.0f, 12.0f, 24.0f, 45.0f});  // CO2 stale > 300s
    at.start("stale_co2", ActionType::VENTILATION_START, s + 420);
    assert(std::isnan(at.snapshot().baseline.co2));

    at.start("noise_dip", ActionType::VENTILATION_START, s + 500, {905.0f, 10.0f, 12.0f, 24.0f, 45.0f});
    at.update(s + 510, {899.0f, 10.0f, 12.0f, 24.0f, 45.0f}, true, true, 900.0f, 20.0f);
    assert(at.snapshot().outcome == ActionOutcome::INCONCLUSIVE && !at.snapshot().target_reached);
    at.update(s + 630, {880.0f, 10.0f, 12.0f, 24.0f, 45.0f}, true, true, 900.0f, 20.0f);
    assert(at.snapshot().outcome == ActionOutcome::TARGET_REACHED && at.snapshot().target_reached);
  }

  return 0;
}
''', tmp_path, ROOT / "components/cgdn1_advisor")
