"""RAM-only environmental trend, prediction, ventilation, and action-effectiveness intelligence."""
from __future__ import annotations

import math
import re
import uuid

METRIC_BOUNDS = {
    "co2": (250.0, 40000.0, 40.0),
    "pm25": (0.0, 1000.0, 5.0),
    "pm10": (0.0, 1000.0, 5.0),
    "temp": (-40.0, 85.0, 0.4),
    "rh": (0.0, 100.0, 2.0),
    "pm1": (0.0, 1000.0, 5.0),
}

ACTION_LABELS = {
    "vent_start": "Ventilation started",
    "vent_end": "Ventilation ended",
    "purifier_start": "Purifier started",
    "purifier_end": "Purifier stopped",
    "source_reduced": "Source reduced",
    "other": "Other action",
}

STALE_S = 180
GAP_RESET_S = 300
RECENT_ACTION_TTL_S = 1800


def _median3(a: float, b: float, c: float) -> float:
    return sorted((a, b, c))[1]


def _fit_window(pts: list[tuple[int, float]], window_s: int, min_pts: int):
    if len(pts) < min_pts:
        return None, 0.0
    newest_t = pts[-1][0]
    cutoff = newest_t - window_s
    start = 0
    while start + 1 < len(pts) and pts[start][0] < cutoff:
        start += 1
    n = len(pts) - start
    if n < min_pts or newest_t <= pts[start][0]:
        return None, 0.0
    t0 = pts[start][0]
    times = []
    vals = []
    for i in range(n):
        raw_i = start + i
        times.append((pts[raw_i][0] - t0) / 60.0)
        if len(pts) >= 5 and 0 < raw_i < len(pts) - 1:
            vals.append(_median3(pts[raw_i - 1][1], pts[raw_i][1], pts[raw_i + 1][1]))
        else:
            vals.append(pts[raw_i][1])
    if n >= 5:
        tail_med = _median3(vals[-3], vals[-2], vals[-1])
        if abs(vals[-1] - vals[-2]) > 2.5 * max(1.0, abs(vals[-2] - vals[-3])):
            vals[-1] = tail_med
    mx = sum(times) / n
    my = sum(vals) / n
    sxx = sum((t - mx) ** 2 for t in times)
    if sxx <= 1e-6:
        return None, 0.0
    sxy = sum((t - mx) * (v - my) for t, v in zip(times, vals))
    syy = sum((v - my) ** 2 for v in vals)
    slope = sxy / sxx
    r2 = 1.0 if syy <= 1e-6 else max(0.0, min(1.0, (sxy * sxy) / (sxx * syy)))
    return slope, r2


def _window_delta(pts: list[tuple[int, float]], window_s: int, min_span_s: int):
    if len(pts) < 3:
        return None
    newest_t = pts[-1][0]
    cutoff = newest_t - window_s
    first = 0
    while first + 1 < len(pts) and pts[first][0] < cutoff:
        first += 1
    if len(pts) - first < 3 or newest_t - pts[first][0] < min_span_s:
        return None
    return round(pts[-1][1] - pts[first][1], 2)


def analyze_series(metric: str, points: list[tuple[int, float]], now: int) -> dict:
    lo, hi, deadband = METRIC_BOUNDS[metric]
    clean = []
    for ts, val in points:
        if type(ts) is not int or type(val) not in (int, float) or not math.isfinite(val):
            continue
        if val < lo or val > hi:
            continue
        if clean and ts <= clean[-1][0]:
            continue
        if clean and ts - clean[-1][0] > GAP_RESET_S:
            clean = []
        clean.append((ts, float(val)))

    base = {
        "metric": metric, "current": None, "fresh": False, "ready": False,
        "direction": "unknown", "confidence": "none", "coverage_pct": 0,
        "sample_count": 0, "span_s": 0, "rate_per_min": None,
        "short_rate_per_min": None, "long_rate_per_min": None, "r2": 0.0,
        "delta_5m": None, "delta_15m": None, "delta_30m": None,
    }
    if not clean or clean[-1][0] > now or now - clean[-1][0] > STALE_S:
        return base

    recent = clean[-32:]
    span_s = recent[-1][0] - recent[0][0]
    n = len(recent)
    ready = n >= 3
    cov = int(round(min(100.0, 100.0 * n / max(3.0, span_s / 60.0 + 1.0)))) if ready and span_s > 0 else 0
    short_r, _ = _fit_window(recent, 360, 3)
    long_r, _ = _fit_window(recent, 1860, 5)
    rate, r2 = _fit_window(recent, 960, 3)
    if rate is None:
        rate, r2 = _fit_window(recent, 1860, 3)

    direction = "unknown"
    conf = "none"
    if ready:
        ref_delta = (rate * min(15.0, span_s / 60.0)) if (rate is not None and span_s >= 120) else _window_delta(recent, 900, 120)
        eff_db = deadband * max(0.35, min(1.0, (span_s / 60.0) / 15.0))
        if ref_delta is not None:
            direction = "rising" if ref_delta >= eff_db else ("falling" if ref_delta <= -eff_db else "stable")
        if span_s >= 600 and n >= 8 and cov >= 75 and (direction == "stable" or r2 >= 0.80):
            conf = "high"
        elif span_s >= 300 and n >= 5 and cov >= 65 and (direction == "stable" or r2 >= 0.60):
            conf = "medium"
        else:
            conf = "low"

    return {
        **base,
        "current": round(recent[-1][1], 2),
        "fresh": True,
        "ready": ready,
        "direction": direction,
        "confidence": conf,
        "coverage_pct": cov,
        "sample_count": n,
        "span_s": span_s,
        "rate_per_min": round(rate, 2) if rate is not None else None,
        "short_rate_per_min": round(short_r, 2) if short_r is not None else None,
        "long_rate_per_min": round(long_r, 2) if long_r is not None else None,
        "r2": round(r2, 3),
        "delta_5m": _window_delta(recent, 300, 120),
        "delta_15m": _window_delta(recent, 900, 120),
        "delta_30m": _window_delta(recent, 1800, 900),
    }


def predict_threshold(trend: dict, metric_label: str, target: float, min_rate: float, horizon_min: int = 15) -> dict:
    horizon = max(5, min(30, int(horizon_min)))
    min_samples = 4 if horizon <= 5 else 6
    min_span = 180 if horizon <= 5 else 360
    res = {
        "metric": trend["metric"], "label": metric_label, "state": "none",
        "current": trend["current"], "target": target,
        "rate_per_min": trend["rate_per_min"], "eta_min": None,
        "eta_low_min": None, "eta_high_min": None, "horizon_min": horizon,
        "confidence": "none", "summary": f"{metric_label} stable or below target",
    }
    if not trend["fresh"] or trend["current"] is None:
        res.update(state="insufficient", summary="Insufficient fresh readings")
        return res
    if trend["current"] >= target:
        res.update(state="exceeded", confidence=trend["confidence"], summary=f"{metric_label} already at target")
        return res
    rate = trend["rate_per_min"]
    if trend["sample_count"] < min_samples or trend["span_s"] < min_span or trend["coverage_pct"] < 70 or rate is None:
        res.update(state="insufficient", summary="Insufficient observation history")
        return res
    if rate < min_rate:
        res.update(confidence=trend["confidence"])
        return res
    sr = trend["short_rate_per_min"]
    if trend["r2"] < 0.65 or (sr is not None and sr <= min_rate * 0.15):
        res.update(state="unstable", confidence="low", summary=f"{metric_label} trend unstable")
        return res
    eta = (target - trend["current"]) / rate
    if eta < 1.0 or eta > horizon:
        res.update(confidence=trend["confidence"], summary=f"{metric_label} outside {horizon}m window")
        return res
    spread = max(1.5, eta * 0.22)
    lo = max(1, int(math.floor(eta - spread)))
    hi = min(45, max(lo + 2, int(math.ceil(eta + spread))))
    conf = "high" if (trend["r2"] >= 0.85 and trend["span_s"] >= 600 and trend["sample_count"] >= 8) else "medium"
    res.update(
        state="approaching",
        eta_min=round(eta, 1),
        eta_low_min=lo,
        eta_high_min=hi,
        confidence=conf,
        summary=f"{metric_label} rising; target may be reached in {lo}–{hi} min",
    )
    return res


def parse_aqi_forecast(fc: dict | None, now: int) -> list[dict]:
    if not isinstance(fc, dict) or type(fc.get("base")) is not int or type(fc.get("hourly")) is not str:
        return []
    raw = fc["hourly"]
    if len(raw) != 216:
        return []
    out = []
    for i in range(24):
        slot = raw[i * 9:(i + 1) * 9]
        p25 = None if slot[:3] == "---" else int(slot[:3])
        p10 = None if slot[3:6] == "---" else int(slot[3:6])
        aqi = None if slot[6:9] == "---" else int(slot[6:9])
        out.append({"ts": fc["base"] + i * 3600, "pm25": p25, "pm10": p10, "us_aqi": aqi})
    return out


def evaluate_ventilation(indoor: dict | None, weather: dict | None, aqi: dict | None,
                         aqi_hours: list[dict], co2_target: float, pm25_target: float,
                         co2_rising_soon: bool) -> dict:
    in_co2 = indoor.get("co2") if indoor else None
    in_pm25 = indoor.get("pm25") if indoor else None
    in_temp = indoor.get("temp") if indoor else None
    out_pm25 = aqi.get("pm25") if aqi else None
    out_aqi = aqi.get("us_aqi") if aqi else None
    out_temp = weather.get("temp_c") if weather else None
    temp_delta = round(out_temp - in_temp, 1) if (in_temp is not None and out_temp is not None) else None
    pm25_diff = round(in_pm25 - out_pm25, 1) if (in_pm25 is not None and out_pm25 is not None) else None

    out_trend = "unknown"
    opp_hours = None
    if aqi_hours and out_pm25 is not None:
        early = [h["pm25"] for h in aqi_hours[:6] if h["pm25"] is not None]
        if len(early) >= 3:
            avg = sum(early) / len(early)
            out_trend = "improving" if avg <= out_pm25 - 8 else ("worsening" if avg >= out_pm25 + 8 else "stable")
        for idx in range(1, min(13, len(aqi_hours))):
            if aqi_hours[idx]["pm25"] is not None and aqi_hours[idx]["pm25"] <= 25:
                opp_hours = idx
                break

    base = {
        "state": "unavailable", "conflict": False, "favorable": False,
        "temp_delta_c": temp_delta, "pm25_diff": pm25_diff,
        "outdoor_trend": out_trend, "opportunity_in_hours": opp_hours,
        "headline": "Outdoor data unavailable",
        "guidance": "Outdoor modeled air quality is unavailable or stale; check outside conditions directly.",
    }
    if out_pm25 is None:
        return base
    if in_co2 is None and in_pm25 is None:
        base.update(headline="Indoor sensors waiting", guidance="Waiting for fresh indoor CO₂ and PM2.5 readings.")
        return base

    co2_issue = in_co2 is not None and (in_co2 >= co2_target * 0.85 or co2_rising_soon)
    pm_issue = in_pm25 is not None and in_pm25 >= pm25_target
    out_high = out_pm25 >= 55 or (out_aqi is not None and out_aqi >= 151)
    out_low = out_pm25 <= min(25.0, pm25_target)
    thermal_ext = out_temp is not None and (out_temp >= 34.0 or out_temp <= 8.0)

    if out_low and ((in_co2 is not None and in_co2 >= 750) or co2_issue or pm_issue):
        opp_hours = 0

    if co2_issue and out_high:
        extra = f" Cleaner outdoor window modeled in ~{opp_hours}h." if opp_hours else ""
        return {**base, "state": "conflict_co2_pm", "conflict": True, "opportunity_in_hours": opp_hours,
                "headline": "Tradeoff: CO₂ high vs outdoor PM2.5",
                "guidance": f"Indoor CO₂ needs dilution while outdoor modeled PM2.5 is high. Prefer brief cross-ventilation or filtered fresh air; particulate purifiers do not remove CO₂.{extra}"}
    if pm_issue and out_high:
        return {**base, "state": "both_pm", "conflict": True, "opportunity_in_hours": opp_hours,
                "headline": "Indoor and outdoor PM2.5 both elevated",
                "guidance": "Prefer indoor filtration now; ventilate briefly only if CO₂ climbs above target."}
    if pm_issue and out_low and out_pm25 + 10.0 < in_pm25:
        return {**base, "state": "favorable", "favorable": True, "opportunity_in_hours": 0,
                "headline": "Outdoor modeled PM2.5 is lower",
                "guidance": "Outdoor modeled PM2.5 is lower than indoors. Ventilation may help if thermal comfort allows (not a medical safety guarantee)."}
    if co2_issue and thermal_ext and not out_high:
        which = "hot" if out_temp >= 34.0 else "cold"
        return {**base, "state": "conflict_thermal", "conflict": True, "opportunity_in_hours": opp_hours,
                "headline": "Brief airing advised (outdoor thermal tradeoff)",
                "guidance": f"Outdoor air is {which}; short cross-ventilation reduces CO₂ while limiting indoor temperature drift."}
    if co2_issue:
        if out_low:
            return {**base, "state": "favorable", "favorable": True, "opportunity_in_hours": 0,
                    "headline": "Ventilation looks favorable for CO₂",
                    "guidance": "Outdoor modeled PM2.5 is relatively low; opening windows may help lower CO₂."}
        return {**base, "state": "caution", "opportunity_in_hours": opp_hours,
                "headline": "Moderate outdoor PM2.5",
                "guidance": "Outdoor modeled PM2.5 warrants caution; use brief airing or filtered fresh air to manage CO₂."}
    if out_low and in_co2 is not None and in_co2 >= 750:
        return {**base, "state": "opportunity", "favorable": True, "opportunity_in_hours": 0,
                "headline": "Comparatively favorable air window",
                "guidance": "Outdoor modeled PM2.5 is lower and CO₂ is creeping upward — a good window for fresh air."}
    return {**base, "state": "not_needed", "opportunity_in_hours": opp_hours,
            "headline": "Indoor air within targets",
            "guidance": "Current indoor CO₂ and PM2.5 are within targets; ventilation is optional."}


def robust_baseline(points_by_metric: dict[str, list[tuple[int, float]]], now: int) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for key in ("co2", "pm25", "pm10", "temp", "rh"):
        pts = [(ts, v) for ts, v in points_by_metric.get(key, []) if now - ts <= 300 and v is not None]
        if not pts:
            out[key] = None
        else:
            vals = sorted(v for _, v in pts[-3:])
            out[key] = round(vals[len(vals) // 2], 2)
    return out


def compute_action_status(action: dict | None, cur: dict | None, now: int,
                          co2_clear: float = 900.0, pm25_clear: float = 20.0,
                          recent_sample_count: int = 1) -> dict:
    if not action or action.get("outcome") == "idle":
        return {"active": False, "recent_visible": False, "outcome": "Idle", "summary": "No tracked action"}
    if not action.get("active") and action.get("ended_ts") and now - action["ended_ts"] >= RECENT_ACTION_TTL_S:
        return {"active": False, "recent_visible": False, "outcome": "Idle", "summary": "No tracked action"}

    atype = action["type"]
    targets_co2 = atype not in ("purifier_start", "purifier_end", "source_reduced")
    mkey = "co2" if targets_co2 else "pm25"
    unit = "ppm" if targets_co2 else "ug/m3"
    base_val = action.get("baseline", {}).get(mkey)
    now_val = (action.get("end_readings") or {}).get(mkey) if not action.get("active") else (cur.get(mkey) if cur else None)
    elapsed = max(0, (action.get("ended_ts") or now) - action["start_ts"])

    out = dict(action)
    out["targets_co2"] = targets_co2
    out["primary_metric"] = mkey
    out["primary_unit"] = unit
    out["primary_baseline"] = base_val
    out["primary_current"] = now_val
    out["elapsed_s"] = elapsed
    out["current"] = (action.get("end_readings") if not action.get("active") else cur) or {}

    if action.get("outcome") == "Cancelled":
        out["recent_visible"] = True
        out["summary"] = f"{ACTION_LABELS.get(atype, 'Action')} cancelled after {elapsed // 60}m"
        return out

    if base_val is None or now_val is None:
        out["outcome"] = "Inconclusive"
        out["confidence"] = "low"
        out["delta"] = None
        out["rate_per_min"] = None
        out["pct_change"] = None
        out["target_reached"] = False
        out["mixed_changes"] = False
        out["summary"] = "Missing baseline or current reading; outcome inconclusive."
        return out

    delta = round(now_val - base_val, 2)
    mins = max(1.0, elapsed / 60.0)
    rate = round(delta / mins, 2) if elapsed >= 60 else None
    cov = int(min(100, round(100 * recent_sample_count / max(1.0, elapsed / 60.0 + 1.0))))
    clear_tgt = co2_clear if targets_co2 else pm25_clear
    improve_step = 50.0 if targets_co2 else max(5.0, base_val * 0.15)
    worsen_step = 50.0 if targets_co2 else 5.0
    min_base_pct = base_val >= 450.0 if targets_co2 else base_val >= 10.0

    mixed = False
    b_co2 = action.get("baseline", {}).get("co2")
    n_co2 = out["current"].get("co2")
    b_pm = action.get("baseline", {}).get("pm25")
    n_pm = out["current"].get("pm25")
    if None not in (b_co2, n_co2, b_pm, n_pm):
        if (n_co2 - b_co2 <= -50 and n_pm - b_pm >= 5) or (n_pm - b_pm <= -5 and n_co2 - b_co2 >= 50):
            mixed = True

    if now_val <= clear_tgt and delta < 0 and (base_val > clear_tgt or -delta >= improve_step * 0.5):
        outcome, target_reached = "Target reached", True
    elif elapsed < 120 or cov < 40:
        outcome, target_reached = "Inconclusive", False
    elif delta <= -improve_step:
        outcome, target_reached = "Improving", False
    elif delta >= worsen_step:
        outcome, target_reached = "Worsening", False
    elif elapsed >= 300:
        outcome, target_reached = "No change", False
    else:
        outcome, target_reached = "Inconclusive", False

    conf = "high" if (cov >= 75 and elapsed >= 300) else ("medium" if cov >= 50 and elapsed >= 120 else "low")
    pct = round((delta / base_val) * 100.0, 1) if (min_base_pct and outcome in ("Improving", "Target reached", "Worsening")) else None

    mname = "CO2" if targets_co2 else "PM2.5"
    out.update(
        outcome=outcome, confidence=conf, coverage_pct=cov,
        delta=delta, rate_per_min=rate, pct_change=pct,
        target_reached=target_reached, mixed_changes=mixed,
        recent_visible=True,
        summary=f"{mname} changed from {base_val:.0f} to {now_val:.0f} {unit} over {max(1, elapsed // 60)}m ({outcome}). Correlation observed, not proof of causation.",
    )
    return out


def validate_action_command(payload) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("invalid action body")
    cmd = payload.get("cmd")
    if cmd == "start":
        atype = payload.get("type")
        if atype not in ACTION_LABELS or set(payload.keys()) - {"cmd", "type", "csrf"}:
            raise ValueError("invalid action start")
        return {"cmd": "start", "type": atype, "origin": "manual"}
    if cmd in ("finish", "cancel"):
        if set(payload.keys()) - {"cmd", "csrf"}:
            raise ValueError("invalid action end")
        return {"cmd": cmd, "origin": "manual"}
    raise ValueError("unsupported action command")


def build_action_mqtt_packet(action: dict, now: int) -> dict:
    cmd = "start" if action.get("active") else ("cancel" if action.get("outcome") == "Cancelled" else "finish")
    base = action.get("baseline") or {}
    pkt = {
        "v": 1, "ts": now, "id": action["id"][:32], "cmd": cmd,
        "type": action["type"], "origin": action.get("origin", "manual"),
        "start_ts": action["start_ts"],
    }
    if cmd != "start" and action.get("ended_ts"):
        pkt["end_ts"] = action["ended_ts"]
    if base.get("co2") is not None:
        pkt["base_co2"] = base["co2"]
    if base.get("pm25") is not None:
        pkt["base_pm25"] = base["pm25"]
    if base.get("pm10") is not None:
        pkt["base_pm10"] = base["pm10"]
    if base.get("temp") is not None:
        pkt["base_temp"] = base["temp"]
    if base.get("rh") is not None:
        pkt["base_rh"] = base["rh"]
    return pkt
