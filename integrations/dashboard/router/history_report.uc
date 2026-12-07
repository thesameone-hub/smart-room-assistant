// Router-side scheduled reports and the canonical reporting windows. Runs without a browser.
import { readfile, writefile, rename } from 'fs';
import { query, load_state, load_cuts, scrub } from './history_store.uc';

// Used until the device night schedule is known. The browser uses the same fallback.
const DEFAULTS = { day: [0, 0], night: [1320, 420] };
const METRIC_SLOTS = { co2: 2, pm25: 3, temp: 4, rh: 5, pm1: 7, pm10: 8 };
const OUTDOOR = ['out_temp', 'out_rh', 'out_pm25', 'out_pm10', 'out_aqi'];

export function valid_window(w) {
    return type(w) == 'array' && length(w) == 2 && type(w[0]) == 'int' && type(w[1]) == 'int' &&
        w[0] >= 0 && w[0] < 1440 && w[1] >= 0 && w[1] < 1440 && w[0] % 30 == 0 && w[1] % 30 == 0;
}

// Device night hours may have any minute; report windows use half-hour rollups.
function half_hour(minutes) {
    return int((minutes + 15) / 30) * 30 % 1440;
}

// mode "device": night is the device night schedule and day is the rest of the 24 hours.
// mode "custom": both windows come from the Router configuration.
export function effective_windows(config, device_night) {
    const mode = config?.mode == 'custom' ? 'custom' : 'device';
    if (mode == 'custom' && valid_window(config.day) && valid_window(config.night))
        return { mode, source: 'custom', day: config.day, night: config.night };
    if (type(device_night) == 'array' && length(device_night) == 2 && type(device_night[0]) == 'int' &&
        type(device_night[1]) == 'int') {
        const start = half_hour(device_night[0]), end = half_hour(device_night[1]);
        return { mode: 'device', source: 'device', day: [end, start], night: [start, end] };
    }
    return { mode: 'device', source: 'default', day: DEFAULTS.day, night: DEFAULTS.night };
}

function at(date, offset, minutes) {
    return timelocal({ year: date.year, mon: date.mon, mday: date.mday + offset,
                       hour: int(minutes / 60), min: minutes % 60, sec: 0 });
}

// Most recent window in Router local time that has already ended, `back` days earlier.
export function ended_window(now, window, back) {
    const today = localtime(now);
    let offset = at(today, 0, window[1]) > now ? -1 : 0;
    offset -= back;
    const end = at(today, offset, window[1]);
    let start = at(today, offset, window[0]);
    if (start >= end) start = at(today, offset - 1, window[0]);
    return [start, end];
}

function merge_stat(total, stat) {
    if (!stat) return total;
    if (!total) return [stat[0], stat[1], stat[2], stat[3]];
    total[0] += stat[0];
    if (stat[1] < total[1]) total[1] = stat[1];
    if (stat[2] > total[2]) total[2] = stat[2];
    total[3] += stat[3];
    return total;
}

// Missing minutes stay missing: coverage is reported next to every statistic.
export function summarise(rows, kind, start, end) {
    const out = { kind, start, end, minutes: int((end - start) / 60), observed: 0, samples: 0, stats: {} };
    for (let row in rows) {
        if (row[0] < start || row[0] >= end) continue;
        out.observed += row[1];
        for (let name in keys(METRIC_SLOTS)) {
            const merged = merge_stat(out.stats[name], row[METRIC_SLOTS[name]]);
            if (merged) out.stats[name] = merged;
        }
        if (row[9])
            for (let i = 0; i < 5; i++) {
                const merged = merge_stat(out.stats[OUTDOOR[i]], row[9][i]);
                if (merged) out.stats[OUTDOOR[i]] = merged;
            }
    }
    for (let name in keys(out.stats)) out.samples += out.stats[name][0];
    return out;
}

export function scheduled_reports(rows, now, windows) {
    const out = [];
    for (let back = 0; back < 7; back++)
        for (let kind in ['day', 'night']) {
            const [start, end] = ended_window(now, windows[kind], back);
            push(out, summarise(rows, kind, start, end));
        }
    // Seven complete local days ending at the most recent midnight, and the seven before them.
    for (let back = 0; back < 2; back++) {
        const [, end] = ended_window(now, [0, 0], back * 7);
        const [start] = ended_window(now, [0, 0], back * 7 + 6);
        push(out, summarise(rows, 'week', start, end));
    }
    const recorded = [];
    for (let report in out)
        if (report.samples > 0) push(recorded, report);
    return recorded;
}

function read_json(path, limit) {
    try { return json(readfile(path, limit)); }
    catch (error) { return null; }
}

export function run(history, restored, config_dir, now) {
    const cuts = load_cuts(config_dir + '/deleted.json');
    const marker = history + '/cuts.applied';
    const encoded = sprintf('%J', cuts);
    if (readfile(marker, 1024) != encoded) {
        scrub(history, cuts);
        writefile(marker, encoded);
    }
    const windows = effective_windows(read_json(config_dir + '/report.json', 512),
                                      load_state(history).feed?.night);
    const data = query([history, restored], now, 15, 90, cuts);
    const body = sprintf('%J', { v: 1, generated_at: now, windows, reports: scheduled_reports(data.rows, now, windows) });
    const path = history + '/reports.json';
    if (writefile(path + '.new', body) == length(body)) rename(path + '.new', path);
}
