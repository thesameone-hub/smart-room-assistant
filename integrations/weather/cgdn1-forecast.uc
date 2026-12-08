// Normalize Open-Meteo hourly/daily forecast data into bounded home/outdoor/forecast (<= 512 B).
import { readfile } from 'fs';

const WMO_CODES = [
    0, 1, 2, 3, 45, 48, 51, 53, 55, 56, 57, 61, 63, 65, 66, 67,
    71, 73, 75, 77, 80, 81, 82, 85, 86, 95, 96, 99
];

function bounded_num(value, lo, hi) {
    return (type(value) == 'int' || type(value) == 'double') && value >= lo && value <= hi;
}

function bounded_int(value, lo, hi) {
    return type(value) == 'int' && value >= lo && value <= hi;
}

function round_int(value) {
    return int(value >= 0 ? value + 0.5 : value - 0.5);
}

function extract_daily(daily, ts) {
    if (daily == null)
        return [null, null, null];
    if (type(daily) != 'object' || type(daily.time) != 'array' ||
        type(daily.temperature_2m_max) != 'array' || type(daily.temperature_2m_min) != 'array')
        return null;
    const m = length(daily.time);
    if (m < 1 || m > 7 || length(daily.temperature_2m_max) != m || length(daily.temperature_2m_min) != m)
        return null;
    let prev = -1;
    let chosen = null;
    for (let k = 0; k < m; k++) {
        const dt = daily.time[k];
        if (!bounded_int(dt, 1704067200, 4294967295) || dt <= prev)
            return null;
        prev = dt;
        if (dt <= ts)
            chosen = k;
    }
    if (chosen == null)
        chosen = 0;
    const raw_hi = daily.temperature_2m_max[chosen];
    const raw_lo = daily.temperature_2m_min[chosen];
    if (raw_hi == null && raw_lo == null)
        return [null, null, null];
    if (!bounded_num(raw_hi, -40, 60) || !bounded_num(raw_lo, -40, 60))
        return null;
    const hi = round_int(raw_hi);
    const lo = round_int(raw_lo);
    if (lo < -40 || hi > 60 || hi < lo)
        return null;
    const until = chosen + 1 < m ? daily.time[chosen + 1] : daily.time[chosen] + 86400;
    if (!bounded_int(until, ts + 1, ts + 90000))
        return null;
    return [until, hi, lo];
}

function normalize_forecast(doc, now) {
    if (type(doc) != 'object' || doc.error || type(doc.current) != 'object' || type(doc.hourly) != 'object')
        return null;
    const ts = doc.current.time;
    if (!bounded_int(ts, 1704067200, now) || now - ts >= 7200)
        return null;
    const base = int(ts / 3600 + 1) * 3600;
    if (!bounded_int(base, ts + 1, ts + 10800) || base > 4294967295 - 86400)
        return null;

    const h = doc.hourly;
    if (type(h.time) != 'array')
        return null;
    const n = length(h.time);
    if (n == 0 || n > 50)
        return null;
    for (let field in ['temperature_2m', 'weather_code', 'is_day', 'precipitation_probability']) {
        if (type(h[field]) != 'array' || length(h[field]) != n)
            return null;
    }
    const by_time = {};
    let prev_t = -1;
    for (let j = 0; j < n; j++) {
        const t = h.time[j];
        if (!bounded_int(t, 1704067200, 4294967295) || t % 3600 || t <= prev_t)
            return null;
        prev_t = t;
        by_time['' + t] = j;
    }

    let hourly = '';
    let supported = 0;
    for (let offset = 0; offset < 24; offset++) {
        const key = '' + (base + offset * 3600);
        if (!(key in by_time)) {
            hourly += '---------';
            continue;
        }
        const idx = by_time[key];
        const temp = h.temperature_2m[idx];
        const code = h.weather_code[idx];
        const daylight = h.is_day[idx];
        const rain = h.precipitation_probability[idx];
        if (!bounded_num(temp, -40, 60) || type(code) != 'int' || !(code in WMO_CODES) ||
            type(daylight) != 'int' || !(daylight in [0, 1])) {
            hourly += '---------';
            continue;
        }
        const deg = round_int(temp);
        if (deg < -40 || deg > 60) {
            hourly += '---------';
            continue;
        }
        const chance = bounded_num(rain, 0, 100) ? sprintf('%03d', round_int(rain)) : '---';
        hourly += sprintf('%03d%02d%d%s', deg + 40, code, daylight, chance);
        supported++;
    }
    if (!supported)
        return null;

    const daily_vals = ('daily' in doc) ? extract_daily(doc.daily, ts) : [null, null, null];
    if (daily_vals == null)
        return null;
    const out = {
        v: 1,
        ts,
        src: 'open-meteo',
        base,
        until: daily_vals[0],
        hi: daily_vals[1],
        lo: daily_vals[2],
        hourly
    };
    if (length(sprintf('%J', out)) > 512)
        return null;
    return out;
}

if (length(ARGV) == 2 && ARGV[0] != '--lib') {
    let out = null;
    try {
        const body = readfile(ARGV[0], 32769);
        if (body != null && length(body) <= 32768)
            out = normalize_forecast(json(body), int(ARGV[1]));
    } catch (error) {
        out = null;
    }
    if (out == null)
        exit(1);
    print(sprintf('%J', out));
}
