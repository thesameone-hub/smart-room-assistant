// Host RAM-only environmental trend, prediction, ventilation & action-tracking engine.
import { readfile, writefile } from 'fs';

const STALE_S = 180;
const GAP_RESET_S = 300;
const RECENT_ACTION_TTL_S = 1800;

const BOUNDS = {
    co2: [250, 40000, 40], pm25: [0, 1000, 5], pm10: [0, 1000, 5],
    temp: [-40, 85, 0.4], rh: [0, 100, 2], pm1: [0, 1000, 5]
};

export const ACTION_LABELS = {
    vent_start: 'Ventilation started', vent_end: 'Ventilation ended',
    purifier_start: 'Purifier started', purifier_end: 'Purifier stopped',
    source_reduced: 'Source reduced', other: 'Other action'
};

function uabs(x) { return x < 0 ? -x : x; }
function umin(a, b) { return a < b ? a : b; }
function umax(a, b) { return a > b ? a : b; }
function uround(x) { return x >= 0 ? int(x + 0.5) : -int(-x + 0.5); }
function ufloor(x) { const i = int(x); return x < i ? i - 1 : i; }
function uceil(x) { const i = int(x); return x > i ? i + 1 : i; }

function median3(a, b, c) {
    if (a > b) { const t = a; a = b; b = t; }
    if (b > c) { const t = b; b = c; c = t; }
    if (a > b) { const t = a; a = b; b = t; }
    return b;
}

function fit_window(pts, window_s, min_pts) {
    if (length(pts) < min_pts) return [null, 0];
    const newest_t = pts[length(pts) - 1][0];
    const cutoff = newest_t - window_s;
    let start = 0;
    while (start + 1 < length(pts) && pts[start][0] < cutoff) start++;
    const n = length(pts) - start;
    if (n < min_pts || newest_t <= pts[start][0]) return [null, 0];
    const t0 = pts[start][0];
    const times = [], vals = [];
    for (let i = 0; i < n; i++) {
        const raw_i = start + i;
        push(times, (pts[raw_i][0] - t0) / 60.0);
        if (length(pts) >= 5 && raw_i > 0 && raw_i + 1 < length(pts))
            push(vals, median3(pts[raw_i - 1][1], pts[raw_i][1], pts[raw_i + 1][1]));
        else
            push(vals, pts[raw_i][1]);
    }
    if (n >= 5) {
        const tail_med = median3(vals[n - 3], vals[n - 2], vals[n - 1]);
        const step = vals[n - 2] - vals[n - 3];
        if (uabs(vals[n - 1] - vals[n - 2]) > 2.5 * umax(1.0, uabs(step)))
            vals[n - 1] = tail_med;
    }
    let sx = 0, sy = 0;
    for (let i = 0; i < n; i++) { sx += times[i]; sy += vals[i]; }
    const mx = sx / n, my = sy / n;
    let sxx = 0, sxy = 0, syy = 0;
    for (let i = 0; i < n; i++) {
        const dx = times[i] - mx, dy = vals[i] - my;
        sxx += dx * dx; sxy += dx * dy; syy += dy * dy;
    }
    if (sxx <= 1e-6) return [null, 0];
    const slope = sxy / sxx;
    const r2 = syy <= 1e-6 ? 1.0 : umax(0.0, umin(1.0, (sxy * sxy) / (sxx * syy)));
    return [slope, r2];
}

function win_delta(pts, window_s, min_span_s) {
    if (length(pts) < 3) return null;
    const newest_t = pts[length(pts) - 1][0];
    const cutoff = newest_t - window_s;
    let first = 0;
    while (first + 1 < length(pts) && pts[first][0] < cutoff) first++;
    if (length(pts) - first < 3 || newest_t - pts[first][0] < min_span_s) return null;
    return uround((pts[length(pts) - 1][1] - pts[first][1]) * 100) / 100.0;
}

function analyze_series(metric, points, now) {
    const [lo, hi, deadband] = BOUNDS[metric];
    let clean = [];
    for (let pt in points) {
        const ts = pt[0], v = pt[1];
        if (type(ts) != 'int' || (type(v) != 'int' && type(v) != 'double')) continue;
        if (v < lo || v > hi) continue;
        if (length(clean) > 0 && ts <= clean[length(clean) - 1][0]) continue;
        if (length(clean) > 0 && ts - clean[length(clean) - 1][0] > GAP_RESET_S) clean = [];
        push(clean, [ts, 0.0 + v]);
    }
    const base = {
        metric, current: null, fresh: false, ready: false,
        direction: 'unknown', confidence: 'none', coverage_pct: 0,
        sample_count: 0, span_s: 0, rate_per_min: null,
        short_rate_per_min: null, long_rate_per_min: null, r2: 0.0,
        delta_5m: null, delta_15m: null, delta_30m: null
    };
    if (length(clean) == 0 || clean[length(clean) - 1][0] > now || now - clean[length(clean) - 1][0] > STALE_S)
        return base;
    const start = umax(0, length(clean) - 32);
    const recent = slice(clean, start);
    const n = length(recent);
    const span_s = recent[n - 1][0] - recent[0][0];
    const ready = n >= 3;
    const cov = ready && span_s > 0 ? int(uround(umin(100.0, 100.0 * n / umax(3.0, span_s / 60.0 + 1.0)))) : 0;
    const [sr] = fit_window(recent, 360, 3);
    const [lr] = fit_window(recent, 1860, 5);
    let [rate, r2] = fit_window(recent, 960, 3);
    if (rate == null) [rate, r2] = fit_window(recent, 1860, 3);
    let direction = 'unknown', confidence = 'none';
    if (ready) {
        const ref_delta = (rate != null && span_s >= 120) ? (rate * umin(15.0, span_s / 60.0)) : win_delta(recent, 900, 120);
        const eff_db = deadband * umax(0.35, umin(1.0, (span_s / 60.0) / 15.0));
        if (ref_delta != null)
            direction = ref_delta >= eff_db ? 'rising' : (ref_delta <= -eff_db ? 'falling' : 'stable');
        if (span_s >= 600 && n >= 8 && cov >= 75 && (direction == 'stable' || r2 >= 0.80)) confidence = 'high';
        else if (span_s >= 300 && n >= 5 && cov >= 65 && (direction == 'stable' || r2 >= 0.60)) confidence = 'medium';
        else confidence = 'low';
    }
    return {
        ...base,
        current: uround(recent[n - 1][1] * 100) / 100.0,
        fresh: true, ready, direction, confidence, coverage_pct: cov,
        sample_count: n, span_s,
        rate_per_min: rate != null ? uround(rate * 100) / 100.0 : null,
        short_rate_per_min: sr != null ? uround(sr * 100) / 100.0 : null,
        long_rate_per_min: lr != null ? uround(lr * 100) / 100.0 : null,
        r2: uround(r2 * 1000) / 1000.0,
        delta_5m: win_delta(recent, 300, 120),
        delta_15m: win_delta(recent, 900, 120),
        delta_30m: win_delta(recent, 1800, 900)
    };
}

function predict_threshold(tr, label, target, min_rate, horizon) {
    horizon = umax(5, umin(30, int(horizon || 15)));
    const min_samples = horizon <= 5 ? 4 : 6;
    const min_span = horizon <= 5 ? 180 : 360;
    const res = {
        metric: tr.metric, label, state: 'none', current: tr.current, target,
        rate_per_min: tr.rate_per_min, eta_min: null, eta_low_min: null, eta_high_min: null,
        horizon_min: horizon, confidence: 'none', summary: label + ' stable or below target'
    };
    if (!tr.fresh || tr.current == null) return { ...res, state: 'insufficient', summary: 'Insufficient fresh readings' };
    if (tr.current >= target) return { ...res, state: 'exceeded', confidence: tr.confidence, summary: label + ' already at target' };
    if (tr.sample_count < min_samples || tr.span_s < min_span || tr.coverage_pct < 70 || tr.rate_per_min == null)
        return { ...res, state: 'insufficient', summary: 'Insufficient observation history' };
    if (tr.rate_per_min < min_rate) return { ...res, confidence: tr.confidence };
    if (tr.r2 < 0.65 || (tr.short_rate_per_min != null && tr.short_rate_per_min <= min_rate * 0.15))
        return { ...res, state: 'unstable', confidence: 'low', summary: label + ' trend unstable' };
    const eta = (target - tr.current) / tr.rate_per_min;
    if (eta < 1.0 || eta > horizon) return { ...res, confidence: tr.confidence, summary: label + ' outside ' + horizon + 'm window' };
    const spread = umax(1.5, eta * 0.22);
    const lo = umax(1, int(ufloor(eta - spread)));
    const hi = umin(45, umax(lo + 2, int(uceil(eta + spread))));
    const conf = (tr.r2 >= 0.85 && tr.span_s >= 600 && tr.sample_count >= 8) ? 'high' : 'medium';
    return { ...res, state: 'approaching', eta_min: uround(eta * 10) / 10.0, eta_low_min: lo, eta_high_min: hi, confidence: conf,
             summary: label + ' rising; target may be reached in ' + lo + '–' + hi + ' min' };
}

function parse_aqi_forecast(fc) {
    if (type(fc) != 'object' || type(fc.base) != 'int' || type(fc.hourly) != 'string' || length(fc.hourly) != 216) return [];
    const out = [];
    for (let i = 0; i < 24; i++) {
        const s = substr(fc.hourly, i * 9, 9);
        const s25 = substr(s, 0, 3), s10 = substr(s, 3, 3), saq = substr(s, 6, 3);
        push(out, {
            ts: fc.base + i * 3600,
            pm25: s25 == '---' ? null : int(s25),
            pm10: s10 == '---' ? null : int(s10),
            us_aqi: saq == '---' ? null : int(saq)
        });
    }
    return out;
}

function load_json(path, max_b) {
    try { const t = readfile(path, max_b || 8192); return t ? json(t) : null; }
    catch (e) { return null; }
}

function load_indoor_history(cache_dir, now) {
    const start = now - 3600;
    const cols = { co2: 1, pm25: 2, temp: 3, rh: 4, pm10: 5, pm1: 6 };
    const out = { co2: [], pm25: [], temp: [], rh: [], pm10: [], pm1: [] };
    for (let hour = int(start / 3600); hour <= int(now / 3600); hour++) {
        const chunk = load_json(cache_dir + '/hour.indoor.' + (hour % 25), 8192);
        if (!chunk || chunk.hour != hour || type(chunk.points) != 'array') continue;
        for (let pt in chunk.points) {
            if (pt[0] < start || pt[0] > now) continue;
            for (let k in cols) {
                const idx = cols[k];
                if (idx < length(pt) && pt[idx] != null) push(out[k], [pt[0], pt[idx]]);
            }
        }
    }
    return out;
}

export function build_intel_snapshot(cache_dir, control_dir, ov) {
    const now = ov.generated_at || time();
    const indoor = ov.indoor?.data;
    const weather = ov.weather?.data;
    const aqi = ov.aqi?.data;
    const dev_intel_raw = load_json(cache_dir + '/intel', 700);
    const dev_intel = (dev_intel_raw && now - dev_intel_raw.ts < 180 && ov.status?.data?.state == 'online') ? dev_intel_raw.value : null;
    const aqi_fc_raw = load_json(cache_dir + '/aqi_forecast', 700);
    const aqi_fc = (aqi_fc_raw && now - aqi_fc_raw.ts < 7200) ? aqi_fc_raw.value : null;
    const aqi_hours = parse_aqi_forecast(aqi_fc);

    const ctrl_state = load_json(control_dir + '/state', 600);
    const fw = ov.status?.data?.fw || '';
    const v05_fw = match(fw, /^0\.([5-9]|[1-9][0-9]+)\./) != null;

    const hist = load_indoor_history(cache_dir, now);
    const trends = {};
    for (let m in BOUNDS) trends[m] = analyze_series(m, hist[m], now);

    const co2_tgt = (ctrl_state?.settings?.co2_thresh >= 800 && ctrl_state?.settings?.co2_thresh <= 1400)
        ? ctrl_state.settings.co2_thresh : 1000;
    const pm25_tgt = (ctrl_state?.settings?.pm25_thresh >= 15 && ctrl_state?.settings?.pm25_thresh <= 50)
        ? ctrl_state.settings.pm25_thresh : 25;
    const co2_pred = predict_threshold(trends.co2, 'CO2', co2_tgt, 4.0, 15);
    const pm25_pred = predict_threshold(trends.pm25, 'PM2.5', pm25_tgt, 0.8, 15);
    const prediction = co2_pred.state == 'approaching' ? co2_pred : (pm25_pred.state == 'approaching' ? pm25_pred : co2_pred);

    const in_co2 = indoor ? indoor.co2 : null;
    const in_pm25 = indoor ? indoor.pm25 : null;
    const in_temp = indoor ? indoor.temp : null;
    const out_pm25 = aqi ? aqi.pm25 : null;
    const out_aqi = aqi ? aqi.us_aqi : null;
    const out_temp = weather ? weather.temp_c : null;
    const temp_delta = (in_temp != null && out_temp != null) ? uround((out_temp - in_temp) * 10) / 10.0 : null;
    const pm25_diff = (in_pm25 != null && out_pm25 != null) ? uround((in_pm25 - out_pm25) * 10) / 10.0 : null;

    let out_trend = 'unknown', opp_hours = null;
    if (length(aqi_hours) > 0 && out_pm25 != null) {
        let s = 0, c = 0;
        for (let i = 0; i < umin(6, length(aqi_hours)); i++) {
            if (aqi_hours[i].pm25 != null) { s += aqi_hours[i].pm25; c++; }
        }
        if (c >= 3) {
            const avg = s / c;
            out_trend = avg <= out_pm25 - 8 ? 'improving' : (avg >= out_pm25 + 8 ? 'worsening' : 'stable');
        }
        for (let i = 1; i < umin(13, length(aqi_hours)); i++) {
            if (aqi_hours[i].pm25 != null && aqi_hours[i].pm25 <= 25) { opp_hours = i; break; }
        }
    }

    const co2_issue = in_co2 != null && (in_co2 >= co2_tgt * 0.85 || co2_pred.state == 'approaching');
    const pm_issue = in_pm25 != null && in_pm25 >= pm25_tgt;
    const out_high = out_pm25 != null && (out_pm25 >= 55 || (out_aqi != null && out_aqi >= 151));
    const out_low = out_pm25 != null && out_pm25 <= 25;
    if (out_low && ((in_co2 != null && in_co2 >= 750) || co2_issue || pm_issue)) opp_hours = 0;

    let vent = {
        state: 'unavailable', conflict: false, favorable: false, temp_delta_c: temp_delta,
        pm25_diff, outdoor_trend: out_trend, opportunity_in_hours: opp_hours,
        headline: 'Outdoor data unavailable',
        guidance: 'Outdoor modeled air quality is unavailable or stale; check outside conditions directly.'
    };
    if (out_pm25 != null && (in_co2 != null || in_pm25 != null)) {
        if (co2_issue && out_high) {
            vent = { ...vent, state: 'conflict_co2_pm', conflict: true, headline: 'Tradeoff: CO2 high vs outdoor PM2.5',
                     guidance: 'Indoor CO2 needs dilution while outdoor modeled PM2.5 is high. Prefer brief cross-ventilation or filtered fresh air; purifiers do not remove CO2.' };
        } else if (pm_issue && out_high) {
            vent = { ...vent, state: 'both_pm', conflict: true, headline: 'Indoor and outdoor PM2.5 both elevated',
                     guidance: 'Prefer indoor filtration now; ventilate briefly only if CO2 rises.' };
        } else if (pm_issue && out_low && out_pm25 + 10 < in_pm25) {
            vent = { ...vent, state: 'favorable', favorable: true, headline: 'Outdoor modeled PM2.5 is lower',
                     guidance: 'Outdoor modeled PM2.5 is lower than indoors. Ventilation may help if thermal comfort allows.' };
        } else if (co2_issue && out_low) {
            vent = { ...vent, state: 'favorable', favorable: true, headline: 'Ventilation looks favorable for CO2',
                     guidance: 'Outdoor modeled PM2.5 is relatively low; opening windows may help lower CO2.' };
        } else if (co2_issue) {
            vent = { ...vent, state: 'caution', headline: 'Moderate outdoor PM2.5',
                     guidance: 'Outdoor modeled PM2.5 warrants caution; use brief airing or filtered fresh air.' };
        } else if (out_low && in_co2 != null && in_co2 >= 750) {
            vent = { ...vent, state: 'opportunity', favorable: true, headline: 'Comparatively favorable air window',
                     guidance: 'Outdoor modeled PM2.5 is lower and CO2 is creeping upward.' };
        } else {
            vent = { ...vent, state: 'not_needed', headline: 'Indoor air within targets',
                     guidance: 'Current indoor CO2 and PM2.5 are within targets; ventilation is optional.' };
        }
    }

    let action = load_json(control_dir + '/action.json', 2048);
    if (!action || (!action.active && action.ended_ts && now - action.ended_ts >= RECENT_ACTION_TTL_S)) {
        action = { active: false, recent_visible: false, outcome: 'Idle', summary: 'No tracked action' };
    } else {
        const atype = action.type;
        const targets_co2 = !(atype in ['purifier_start', 'purifier_end', 'source_reduced']);
        const mkey = targets_co2 ? 'co2' : 'pm25';
        const base_v = action.baseline ? action.baseline[mkey] : null;
        const cur_v = action.active ? (indoor ? indoor[mkey] : null) : (action.end_readings ? action.end_readings[mkey] : null);
        const elapsed = umax(0, (action.ended_ts || now) - action.start_ts);
        let outcome = action.outcome == 'Cancelled' ? 'Cancelled' : 'Inconclusive';
        let delta = null, rate = null, pct = null, target_reached = false, mixed = false;
        const cov = umin(100, int(uround(100 * length(hist[mkey]) / umax(1.0, elapsed / 60.0 + 1.0))));
        if (outcome != 'Cancelled' && base_v != null && cur_v != null) {
            delta = uround((cur_v - base_v) * 100) / 100.0;
            rate = elapsed >= 60 ? uround((delta / umax(1.0, elapsed / 60.0)) * 100) / 100.0 : null;
            const clear_t = targets_co2 ? 900 : 20;
            const imp = targets_co2 ? 50 : umax(5, base_v * 0.15);
            const wrs = targets_co2 ? 50 : 5;
            if (cur_v <= clear_t && delta < 0 && (base_v > clear_t || -delta >= imp * 0.5)) { outcome = 'Target reached'; target_reached = true; }
            else if (elapsed < 120 || cov < 40) outcome = 'Inconclusive';
            else if (delta <= -imp) outcome = 'Improving';
            else if (delta >= wrs) outcome = 'Worsening';
            else if (elapsed >= 300) outcome = 'No change';
            if ((targets_co2 ? base_v >= 450 : base_v >= 10) && (outcome in ['Improving', 'Target reached', 'Worsening']))
                pct = uround((delta / base_v) * 1000) / 10.0;
        }
        action = {
            ...action, targets_co2, primary_metric: mkey, primary_unit: targets_co2 ? 'ppm' : 'ug/m3',
            primary_baseline: base_v, primary_current: cur_v, elapsed_s: elapsed,
            current: action.active ? (indoor || {}) : (action.end_readings || {}),
            outcome, confidence: cov >= 75 && elapsed >= 300 ? 'high' : 'medium', coverage_pct: cov,
            delta, rate_per_min: rate, pct_change: pct, target_reached, mixed_changes: mixed,
            recent_visible: true,
            summary: (ACTION_LABELS[atype] || 'Action') + ': ' + outcome + ' (' + int(elapsed / 60) + 'm)'
        };
    }

    const online = ov.status?.data?.state == 'online';
    const sev = online && indoor ? indoor.sev : 'WAIT';
    let source = 'router3_offline', predictive = false, tier = 6, conf = trends.co2.confidence;
    let headline = online && indoor ? (indoor.act || sev) : 'Device offline', reason = online && indoor ? (indoor.rsn || '') : 'Waiting for telemetry';
    if (dev_intel) {
        source = 'device_v05';
        tier = dev_intel.tier || 6;
        conf = dev_intel.conf || conf;
        predictive = dev_intel.pred == 'approaching' && tier == 4;
    } else if (online && indoor) {
        source = 'router3_v04_compat';
        if (sev == 'OK' && prediction.state == 'approaching') { predictive = true; headline = 'CO2 approaching high'; reason = prediction.summary; }
        else if (sev == 'OK' && action.active) { headline = ACTION_LABELS[action.type] || 'Action tracked'; reason = action.summary; }
    }

    return {
        generated_at: now,
        source,
        firmware: { version: fw || null, v05_capable: v05_fw, oled_state: indoor?.oled || null, display_level: indoor?.lvl ?? null },
        summary: { severity: sev, tier, predictive, confidence: conf, headline, reason, snoozed: !!indoor?.snoozed },
        trends,
        prediction,
        ventilation: vent,
        action,
        aqi_forecast: { available: length(aqi_hours) > 0, hours: aqi_hours }
    };
}
