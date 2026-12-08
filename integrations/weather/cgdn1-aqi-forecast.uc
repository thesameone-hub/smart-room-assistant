// Normalize Open-Meteo hourly air-quality data into bounded home/outdoor/aqi_forecast (<= 512 B).
import { readfile } from 'fs';

function bounded_num(value, lo, hi) {
    return (type(value) == 'int' || type(value) == 'double') && value >= lo && value <= hi;
}

function bounded_int(value, lo, hi) {
    return type(value) == 'int' && value >= lo && value <= hi;
}

function normalize_aqi_forecast(doc, now) {
    if (type(doc) != 'object' || doc.error || type(doc.current) != 'object' || type(doc.hourly) != 'object')
        return null;
    const ts = doc.current.time;
    if (!bounded_int(ts, 1704067200, now) || now - ts >= 7200)
        return null;
    const h = doc.hourly;
    if (type(h.time) != 'array')
        return null;
    const n = length(h.time);
    for (let name in ['pm2_5', 'pm10', 'us_aqi']) {
        if (type(h[name]) != 'array' || length(h[name]) != n || n > 50)
            return null;
    }
    let start = 0;
    while (start < n && bounded_int(h.time[start], 1704067200, now - 1800))
        start++;
    if (start >= n)
        return null;
    const base = h.time[start];
    if (!bounded_int(base, ts - 3600, ts + 10800))
        return null;

    let hourly = '', supported = 0;
    for (let i = 0; i < 24; i++) {
        const j = start + i;
        if (j >= n || !bounded_int(h.time[j], base + i * 3600, base + i * 3600))
            return null;
        const p25 = h.pm2_5[j], p10 = h.pm10[j], aqi = h.us_aqi[j];
        if (!bounded_num(p25, 0, 999)) {
            hourly += '---------';
            continue;
        }
        const s25 = sprintf('%03d', int(p25 + 0.5));
        const s10 = bounded_num(p10, 0, 999) ? sprintf('%03d', int(p10 + 0.5)) : '---';
        const saq = bounded_num(aqi, 0, 500) ? sprintf('%03d', int(aqi + 0.5)) : '---';
        hourly += s25 + s10 + saq;
        supported++;
    }
    if (!supported)
        return null;
    return { v: 1, ts, src: 'open-meteo', base, hourly };
}

if (length(ARGV) == 2) {
    let out = null;
    try {
        const body = readfile(ARGV[0], 32769);
        if (body != null && length(body) <= 32768)
            out = normalize_aqi_forecast(json(body), int(ARGV[1]));
    } catch (error) {
        out = null;
    }
    if (out == null)
        exit(1);
    print(sprintf('%J', out));
}
