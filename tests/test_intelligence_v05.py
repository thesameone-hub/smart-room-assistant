"""Host C++ unit tests for V0.5.1-V0.5.5 intelligence engines and KI-16A conditional recovery."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _cxx():
    cxx = shutil.which("g++") or shutil.which("clang++") or shutil.which("c++")
    if not cxx:
        pytest.skip("no host C++ compiler on PATH")
    return cxx


def test_v05_cpp_engines_and_ki16a(tmp_path):
    cxx = _cxx()
    harness = tmp_path / "test_v05_intel.cpp"
    harness.write_text(
        r"""
#include <cassert>
#include <cmath>
#include <cstdint>
#include <string>
#include "cgdn1_advisor/trends.h"
#include "cgdn1_advisor/predictor.h"
#include "cgdn1_advisor/ventilation.h"
#include "cgdn1_advisor/action_tracker.h"
#include "cgdn1_advisor/advisor.h"
#include "cgdn1_display/conditional_visibility.h"

int main() {
  using namespace cgdn1_advisor;
  using namespace esphome::cgdn1_display;

  // --- KI-16A: One-sided sensor recovery when low == 0 + two-sided T/RH preservation ---
  {
    SensorTarget pm_target{0.0f, 25.0f, 5.0f, true};
    assert(pm_target.valid());
    SensorVisibility vis;
    uint32_t t = 100000u;
    // Exceeds 25 -> wait 30s with second timestamp -> becomes visible with attention
    assert(vis.update(VisibilityMode::OUTSIDE_TARGET, pm_target, 32.0f, true, false, t, 1, true));
    assert(vis.update(VisibilityMode::OUTSIDE_TARGET, pm_target, 34.0f, true, false, t + 31000u, 2, true));
    assert(vis.attention());
    // Drops to 22 (above high-hysteresis=20) -> stays visible
    assert(vis.update(VisibilityMode::OUTSIDE_TARGET, pm_target, 22.0f, true, false, t + 100000u, 3, true));
    // Drops to 0.0 and near-zero 0.4 -> MUST RECOVER (no dead-zone at low == 0!)
    assert(vis.update(VisibilityMode::OUTSIDE_TARGET, pm_target, 0.0f, true, false, t + 110000u, 4, true));
    assert(vis.pending());
    bool shown = vis.update(VisibilityMode::OUTSIDE_TARGET, pm_target, 0.4f, true, false, t + 175000u, 5, true);
    assert(!shown && !vis.attention());

    // Two-sided temperature target 20-26C hyst 1C must NOT allow values < 21C to count as recovered
    SensorTarget temp_target{20.0f, 26.0f, 1.0f, false};
    assert(temp_target.valid());
    SensorVisibility tvis;
    tvis.update(VisibilityMode::OUTSIDE_TARGET, temp_target, 18.0f, true, false, t, 10, true);
    tvis.update(VisibilityMode::OUTSIDE_TARGET, temp_target, 18.0f, true, false, t + 31000u, 11, true);
    assert(tvis.attention());
    tvis.update(VisibilityMode::OUTSIDE_TARGET, temp_target, 20.5f, true, false, t + 40000u, 12, true);
    assert(tvis.update(VisibilityMode::OUTSIDE_TARGET, temp_target, 20.5f, true, false, t + 105000u, 13, true));
    tvis.update(VisibilityMode::OUTSIDE_TARGET, temp_target, 21.5f, true, false, t + 110000u, 14, true);
    assert(!tvis.update(VisibilityMode::OUTSIDE_TARGET, temp_target, 21.5f, true, false, t + 175000u, 15, true));
  }

  // --- V0.5.1: Trend Engine ---
  {
    TrendTracker tr;
    // Warmup ignored (< 65s)
    tr.sample(20000u, 500.0f, 12.0f, 15.0f, 23.0f, 45.0f, 8.0f, 20000u);
    assert(!tr.snapshot(20000u).co2_detail.fresh);

    // Invalid NaN & implausible rejected
    tr.sample(70000u, NAN, -5.0f, 2000.0f, 23.0f, 45.0f, 8.0f, 70000u);
    assert(!tr.snapshot(70000u).co2_detail.fresh);

    // Stable readings over 15 min
    uint32_t base = 100000u;
    for (int i = 0; i <= 15; ++i) {
      float jitter = (i % 2 == 0) ? 4.0f : -4.0f;
      tr.sample(base + i * 60000u, 550.0f + jitter, 12.0f, 18.0f, 23.0f, 46.0f, 8.0f, base + i * 60000u);
    }
    auto st = tr.snapshot(base + 15 * 60000u);
    assert(st.co2_detail.fresh && st.co2_detail.ready);
    assert(st.co2_detail.direction == TrendDir::STABLE);
    assert(st.co2_detail.confidence >= TrendConfidence::MEDIUM);

    // Stale check (> 180s after last sample)
    auto stale = tr.snapshot(base + 15 * 60000u + 200000u);
    assert(!stale.co2_detail.fresh && stale.co2_detail.direction == TrendDir::UNKNOWN);
    assert(stale.co2_detail.confidence == TrendConfidence::NONE);

    // Gap reset (> 5 min gap clears prior history cleanly)
    tr.sample(base + 22 * 60000u, 600.0f, 12.0f, 18.0f, 23.0f, 46.0f, 8.0f, base + 22 * 60000u);
    auto post_gap = tr.snapshot(base + 22 * 60000u);
    assert(post_gap.co2_detail.sample_count == 1 && !post_gap.co2_detail.ready);

    // Isolated spike suppression during gradual steady rise
    TrendTracker tr_rise;
    uint32_t t0 = 500000u;
    for (int i = 0; i < 12; ++i) {
      uint32_t ts = t0 + i * 60000u + (i % 3 == 0 ? 5000u : 0u);  // Irregular intervals
      float co2_v = 560.0f + i * 20.0f;  // +20 ppm/min -> at i=11 CO2=780 (220 ppm below 1000 -> ~11 min ETA)
      if (i == 5) co2_v = 1150.0f;       // Interior isolated spike
      tr_rise.sample(ts, co2_v, 14.0f, 20.0f, 24.0f, 48.0f, 9.0f, ts);
    }
    auto srise = tr_rise.snapshot(t0 + 11 * 60000u);
    assert(srise.co2_detail.direction == TrendDir::RISING);
    assert(srise.co2_detail.rate_per_min > 15.0f && srise.co2_detail.rate_per_min < 25.0f);
    assert(srise.co2_detail.confidence == TrendConfidence::HIGH);

    // V0.5.2: Valid approaching prediction
    PredictionConfig pcfg{true, 15};
    auto pred = Predictor::evaluate(srise, 1000.0f, 25.0f, 29.0f, 68.0f, pcfg);
    assert(pred.state == PredictionState::APPROACHING);
    assert(pred.metric == PredMetric::CO2);
    assert(pred.confidence == TrendConfidence::HIGH);
    assert(pred.eta_low_min >= 7 && pred.eta_high_min <= 16 && pred.eta_low_min < pred.eta_high_min);

    // Already exceeded -> ALREADY_EXCEEDED
    auto p_exc = Predictor::evaluate_metric(PredMetric::CO2, srise.co2_detail, 750.0f, 15, 4.0f, true);
    assert(p_exc.state == PredictionState::ALREADY_EXCEEDED);

    // Beyond 5m horizon -> NONE
    auto p_far = Predictor::evaluate_metric(PredMetric::CO2, srise.co2_detail, 1000.0f, 5, 4.0f, true);
    assert(p_far.state == PredictionState::NONE);

    // Unstable short-vs-medium divergence (sudden drop on last 4 samples)
    for (int i = 12; i < 16; ++i) {
      uint32_t ts = t0 + i * 60000u;
      tr_rise.sample(ts, 780.0f - (i - 11) * 30.0f, 14.0f, 20.0f, 24.0f, 48.0f, 9.0f, ts);
    }
    auto sdiv = tr_rise.snapshot(t0 + 15 * 60000u);
    auto p_uns = Predictor::evaluate_metric(PredMetric::CO2, sdiv.co2_detail, 1000.0f, 30, 4.0f, true);
    assert(p_uns.state == PredictionState::UNSTABLE || p_uns.state == PredictionState::NONE);
  }

  // --- V0.5.3: Ventilation Intelligence ---
  {
    VentilationInputs vi{};
    vi.co2 = 1050.0f; vi.pm25 = 14.0f; vi.temp = 24.0f; vi.humi = 48.0f;
    vi.co2_fresh = vi.pm25_fresh = vi.temp_fresh = true;
    vi.outdoor_fresh = false;
    auto v_unavail = VentilationEngine::evaluate(vi);
    assert(v_unavail.state == VentState::UNAVAILABLE);

    // Conflict: CO2 high + Outdoor PM high + upcoming modeled cleaner hour in 3h
    vi.outdoor_fresh = true;
    vi.outdoor_pm25 = 85.0f;
    vi.outdoor_temp = 26.0f;
    vi.aqi_forecast_valid = true;
    vi.forecast_pm25.fill(75);
    vi.forecast_pm25[3] = 18;
    auto v_conf = VentilationEngine::evaluate(vi);
    assert(v_conf.state == VentState::CONFLICT_CO2_OUTDOOR_PM && v_conf.conflict);
    assert(v_conf.opportunity_in_hours == 3);
    assert(v_conf.guidance.find("purifiers do not remove CO2") != std::string::npos);

    // Both indoor & outdoor PM high
    vi.co2 = 620.0f; vi.pm25 = 68.0f; vi.co2_rising_soon = false;
    auto v_both = VentilationEngine::evaluate(vi);
    assert(v_both.state == VentState::BOTH_ELEVATED_PM);

    // Cleaner outdoor for indoor PM
    vi.outdoor_pm25 = 12.0f;
    auto v_fav = VentilationEngine::evaluate(vi);
    assert(v_fav.state == VentState::FAVORABLE && v_fav.favorable);

    // Opportunity when CO2 mildly drifting (780 ppm) & outdoor PM low
    vi.pm25 = 10.0f; vi.co2 = 790.0f;
    auto v_opp = VentilationEngine::evaluate(vi);
    assert(v_opp.state == VentState::OPPORTUNITY && v_opp.favorable);
  }

  // --- V0.5.4: Action Effectiveness Tracker ---
  {
    ActionTracker at;
    uint32_t s = 1700000000u;
    // Missing baseline -> INCONCLUSIVE
    at.start("act1", ActionType::VENTILATION_START, s);
    at.update(s + 300, {900.0f, 15.0f, NAN, 24.0f, 48.0f}, true, true);
    assert(at.snapshot().outcome == ActionOutcome::INCONCLUSIVE);
    assert(std::isnan(at.snapshot().pct_change));
    at.cancel(s + 320);
    assert(!at.snapshot().active && at.snapshot().outcome == ActionOutcome::CANCELLED);

    // Robust 3-sample baseline + improvement + simultaneous PM rise + target reached
    at.note_baseline_sample(s + 400, {1360.0f, 12.0f, 15.0f, 24.0f, 48.0f});
    at.note_baseline_sample(s + 460, {1400.0f, 12.0f, 15.0f, 24.0f, 48.0f});
    at.note_baseline_sample(s + 520, {1380.0f, 12.0f, 15.0f, 24.0f, 48.0f});  // median = 1380
    at.start("act2", ActionType::VENTILATION_START, s + 540);
    for (int m = 1; m <= 10; ++m) {
      at.update(s + 540 + m * 60, {1380.0f - m * 40.0f, 12.0f + m * 1.0f, NAN, 23.0f, 46.0f},
                true, true, 900.0f, 20.0f);
    }
    auto as1 = at.snapshot();
    assert(as1.active && as1.baseline.co2 == 1380.0f);
    assert(as1.outcome == ActionOutcome::IMPROVING);
    assert(as1.mixed_changes);  // CO2 fell while PM2.5 rose >= 5
    at.update(s + 540 + 15 * 60, {880.0f, 20.0f, NAN, 22.8f, 45.0f}, true, true, 900.0f, 20.0f);
    assert(at.snapshot().outcome == ActionOutcome::TARGET_REACHED && at.snapshot().target_reached);
    at.finish(s + 540 + 15 * 60);
    assert(!at.snapshot().active && at.snapshot().recent_visible);
    // Expires after RECENT_RESULT_TTL_S (1800s)
    at.update(s + 540 + 15 * 60 + 1900u, {700.0f, 15.0f, NAN, 23.0f, 45.0f}, true, true);
    assert(!at.snapshot().recent_visible);
  }

  // --- V0.5.5: Authoritative 6-Tier Air Assistant Hierarchy ---
  {
    AdvisorEngine adv;
    AdvisorInputs in{};
    in.co2 = 780.0f; in.pm25 = 12.0f; in.temp = 24.0f; in.humi = 48.0f;
    in.uptime_ms = 600000u;
    in.prediction.state = PredictionState::APPROACHING;
    in.prediction.metric = PredMetric::CO2;
    in.prediction.eta_low_min = 9;
    in.prediction.eta_high_min = 14;
    in.prediction.target = 1000.0f;
    in.prediction.confidence = TrendConfidence::HIGH;

    // Tier 4: Predictive warning when room is currently normal
    auto r4 = adv.evaluate(in, 600000u);
    assert(r4.tier == 4 && r4.predictive && r4.code == AdviceCode::PRED_CO2_APPROACHING);
    assert(adv.should_notify_prediction(600000u));
    adv.mark_prediction_notified(600000u);
    assert(!adv.should_notify_prediction(650000u));

    // Tier 3 (active action) supersedes Tier 4 (prediction)
    in.action.active = true;
    in.action.type = ActionType::VENTILATION_START;
    in.action.outcome = ActionOutcome::IMPROVING;
    in.action.summary = "CO2 900->780 ppm (Improving)";
    auto r3 = adv.evaluate(in, 660000u);
    assert(r3.tier == 3 && r3.code == AdviceCode::ACTION_IN_PROGRESS);

    // Tier 2 (conflicting outdoor PM) supersedes Tier 3 (active action)
    in.ventilation.conflict = true;
    in.ventilation.state = VentState::CONFLICT_CO2_OUTDOOR_PM;
    in.ventilation.headline = "Tradeoff: CO2 vs out PM";
    in.ventilation.guidance = "Short airing or filtered fresh air";
    auto r2 = adv.evaluate(in, 670000u);
    assert(r2.tier == 2 && r2.code == AdviceCode::CONFLICT_CO2_OUTDOOR_PM);

    // Tier 1 (actual CO2_HIGH) supersedes Tier 2/3/4
    in.co2 = 1150.0f;
    auto r1 = adv.evaluate(in, 680000u);
    assert(r1.tier == 1 && r1.severity == Severity::ADVISORY && r1.code == AdviceCode::CO2_HIGH);
    assert(r1.action.active);  // Action context still attached cleanly
  }

  return 0;
}
""".lstrip(),
        encoding="utf-8",
    )
    exe = tmp_path / ("test_v05_intel.exe" if (ROOT / ".venv").exists() else "test_v05_intel")
    subprocess.run(
        [cxx, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT / "components"), str(harness), "-o", str(exe)],
        check=True,
    )
    subprocess.run([str(exe)], check=True)
