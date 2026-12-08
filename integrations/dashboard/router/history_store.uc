// Bounded Router-hosted history. One JSON file per UTC day holds 30-minute rollups and events.
// The live set stays in tmpfs. history_archive.uc copies it to disk under the persistence policy.
//
// Day file: {v:1, day, last, wlast, alast, dropped, rows:[...], events:[...]}
// Row:      [start, indoor_minutes, co2, pm25, temp, rh, heap_min, pm1, pm10, outdoor]
//           co2/pm25: [n, min, max, sum, above x4]; other metrics: [n, min, max, sum]
//           outdoor: null or [temp, rh, pm25, pm10, us_aqi] (modeled). All values in tenths.
// Event:    [ts, kind, [up to five scalar values]]
//
// The collector process is restarted by collector.sh about every 80 seconds, so everything the
// recorder needs between samples is persisted in <dir>/state.json.
import { readfile, writefile, rename, unlink, lsdir } from 'fs';

export const BUCKET = 1800;
export const MAX_RETENTION = 90;
// One HTTP request covers at most this many days so it stays within the uhttpd script limit.
export const PAGE_DAYS = 15;
export const CUTS_PATH = '/etc/cgdn1-history/deleted.json';
const MAX_FILE = 49152;
const MAX_EVENTS = 192;
const MAX_PER_KIND = 64;
const CATEGORY = {
    sev: 'environment', pred: 'environment', predeval: 'environment', action: 'environment',
    focus: 'productivity', session: 'productivity', agenda: 'productivity',
    rule: 'automation', profile: 'automation',
    nas: 'infrastructure', net: 'infrastructure', routers: 'infrastructure', backup: 'infrastructure',
    download: 'infrastructure',
    dev: 'device', fw: 'device', gap: 'device'
};
export const CATEGORIES = ['indoor', 'outdoor', 'environment', 'productivity', 'automation',
                           'infrastructure', 'device'];
// Retrospective threshold levels, in measurement units.
const CO2_LEVELS = [800, 1000, 1200, 1400];
const PM25_LEVELS = [15, 25, 35, 50];
const INDOOR_SLOTS = [2, 3, 4, 5, 7, 8];

function number(v) {
    return type(v) == 'int' || type(v) == 'double';
}

function tenths(v) {
    return int(v * 10 + (v < 0 ? -0.5 : 0.5));
}

export function retention_days(value) {
    return type(value) == 'int' && value >= 1 && value <= MAX_RETENTION ? value : MAX_RETENTION;
}

function day_file(dir, day) {
    return dir + '/day.' + day + '.json';
}

function valid_stat(s, size) {
    if (s == null) return true;
    if (type(s) != 'array' || length(s) != size) return false;
    for (let v in s)
        if (type(v) != 'int') return false;
    return s[0] >= 1 && s[0] <= 30 && s[1] <= s[2];
}

function valid_row(r, day) {
    if (!(type(r) == 'array' && length(r) == 10 && type(r[0]) == 'int' && r[0] % BUCKET == 0 &&
          int(r[0] / 86400) == day && type(r[1]) == 'int' && r[1] >= 0 && r[1] <= 30 &&
          valid_stat(r[2], 8) && valid_stat(r[3], 8) && valid_stat(r[4], 4) && valid_stat(r[5], 4) &&
          (r[6] == null || type(r[6]) == 'int') && valid_stat(r[7], 4) && valid_stat(r[8], 4)))
        return false;
    if (r[9] == null) return true;
    if (type(r[9]) != 'array' || length(r[9]) != 5) return false;
    for (let s in r[9])
        if (!valid_stat(s, 4)) return false;
    return true;
}

function valid_event(e, day) {
    if (type(e) != 'array' || length(e) != 3 || type(e[0]) != 'int' || int(e[0] / 86400) != day ||
        CATEGORY[e[1]] == null || type(e[2]) != 'array' || length(e[2]) > 5)
        return false;
    for (let v in e[2])
        if (!(v == null || number(v) || (type(v) == 'string' && length(v) <= 24))) return false;
    return true;
}

function empty_day(day) {
    return { v: 1, day, last: 0, wlast: 0, alast: 0, dropped: 0, rows: [], events: [] };
}

// Returns null for a missing, oversized, truncated or malformed file.
export function load_day(dir, day) {
    try {
        const text = readfile(day_file(dir, day), MAX_FILE);
        if (type(text) != 'string' || length(text) >= MAX_FILE) return null;
        const doc = json(text);
        if (type(doc) != 'object' || doc.v != 1 || doc.day != day || type(doc.last) != 'int' ||
            type(doc.wlast) != 'int' || type(doc.alast) != 'int' || type(doc.dropped) != 'int' ||
            type(doc.rows) != 'array' || length(doc.rows) > 48 ||
            type(doc.events) != 'array' || length(doc.events) > MAX_EVENTS)
            return null;
        let previous = -1;
        for (let row in doc.rows) {
            if (!valid_row(row, day) || row[0] <= previous) return null;
            previous = row[0];
        }
        for (let event in doc.events)
            if (!valid_event(event, day)) return null;
        return doc;
    } catch (error) {
        return null;
    }
}

// Write to a temporary name and rename, so an interrupted write leaves the previous file intact.
export function save_day(dir, doc) {
    const path = day_file(dir, doc.day);
    const body = sprintf('%J', doc);
    if (length(body) >= MAX_FILE) return false;
    if (writefile(path + '.new', body) != length(body) || !rename(path + '.new', path)) {
        unlink(path + '.new');
        return false;
    }
    return true;
}

export function list_days(dir) {
    const days = [];
    for (let name in (lsdir(dir) || [])) {
        const found = match(name, /^day\.([0-9]{5,6})\.json$/);
        if (found) push(days, int(found[1]));
    }
    return sort(days, (a, b) => a - b);
}

// Removes day files outside the retention window. Only names this module creates are touched.
export function prune(dir, now, keep) {
    const oldest = int(now / 86400) - retention_days(keep) + 1;
    let removed = 0;
    for (let day in list_days(dir))
        if (day < oldest && unlink(day_file(dir, day))) removed++;
    return removed;
}

// Operator deletions: data of a category recorded before the stored time is discarded everywhere.
export function load_cuts(path) {
    const out = {};
    try {
        const stored = json(readfile(path || CUTS_PATH, 1024));
        for (let name in CATEGORIES)
            if (type(stored[name]) == 'int' && stored[name] > 0) out[name] = stored[name];
    } catch (error) {
        // No deletions recorded.
    }
    return out;
}

export function apply_cuts(doc, cuts) {
    // Nothing deleted is the normal case; skip the comparison work.
    if (!doc || !length(keys(cuts))) return false;
    const before = sprintf('%J', doc);
    const rows = [];
    for (let row in doc.rows) {
        if (cuts.indoor && row[0] < cuts.indoor) {
            for (let slot in INDOOR_SLOTS) row[slot] = null;
            row[1] = 0;
        }
        if (cuts.outdoor && row[0] < cuts.outdoor) row[9] = null;
        if (cuts.device && row[0] < cuts.device) row[6] = null;
        let used = row[6] != null || row[9] != null;
        for (let slot in INDOOR_SLOTS)
            if (row[slot] != null) used = true;
        if (used || row[1] > 0) push(rows, row);
    }
    doc.rows = rows;
    const events = [];
    for (let event in doc.events)
        if (event[0] >= (cuts[CATEGORY[event[1]]] || 0)) push(events, event);
    doc.events = events;
    return sprintf('%J', doc) != before;
}

function accumulate(stat, value, levels, strict) {
    if (!number(value) || (stat && stat[0] >= 30)) return stat;
    const v = tenths(value);
    if (!stat) {
        stat = [0, v, v, 0];
        if (levels) for (let level in levels) push(stat, 0);
    }
    stat[0]++;
    if (v < stat[1]) stat[1] = v;
    if (v > stat[2]) stat[2] = v;
    stat[3] += v;
    if (levels)
        for (let i = 0; i < length(levels); i++)
            if (strict ? v > levels[i] * 10 : v >= levels[i] * 10) stat[4 + i]++;
    return stat;
}

function row_for(doc, start) {
    for (let row in doc.rows)
        if (row[0] == start) return row;
    const row = [start, 0, null, null, null, null, null, null, null, null];
    push(doc.rows, row);
    sort(doc.rows, (a, b) => a[0] - b[0]);
    return row;
}

// Adds one indoor sample. Only the first sample of each minute counts.
export function add_sample(doc, ts, value) {
    const minute = int(ts / 60) * 60;
    if (int(minute / 86400) != doc.day || minute <= doc.last) return false;
    const row = row_for(doc, int(minute / BUCKET) * BUCKET);
    if (row[1] >= 30) return false;
    row[1]++;
    row[2] = accumulate(row[2], value.co2, CO2_LEVELS, false);
    row[3] = accumulate(row[3], value.pm25, PM25_LEVELS, true);
    row[4] = accumulate(row[4], value.temp, null, false);
    row[5] = accumulate(row[5], value.rh, null, false);
    row[7] = accumulate(row[7], value.pm1, null, false);
    row[8] = accumulate(row[8], value.pm10, null, false);
    if (type(value.heap) == 'int' && (row[6] == null || value.heap < row[6])) row[6] = value.heap;
    doc.last = minute;
    return true;
}

// Modeled outdoor values. Retained messages replay on every reconnect and are counted once.
export function add_outdoor(doc, name, ts, value) {
    const mark = name == 'weather' ? 'wlast' : 'alast';
    if (int(ts / 86400) != doc.day || ts <= doc[mark]) return false;
    const row = row_for(doc, int(ts / BUCKET) * BUCKET);
    const out = row[9] || [null, null, null, null, null];
    if (name == 'weather') {
        out[0] = accumulate(out[0], value.temp_c, null, false);
        out[1] = accumulate(out[1], value.rh, null, false);
    } else {
        out[2] = accumulate(out[2], value.pm25, null, false);
        out[3] = accumulate(out[3], value.pm10, null, false);
        out[4] = accumulate(out[4], value.us_aqi, null, false);
    }
    row[9] = out;
    doc[mark] = ts;
    return true;
}

// Device records carry [.., sequence, boot]; those two identify them across restarts and merges.
function identity(event) {
    return (event[1] == 'rule' || event[1] == 'profile') && length(event[2]) == 5
        ? sprintf('%J', [event[1], event[2][3], event[2][4]]) : sprintf('%J', event);
}

// Events are stored in one canonical order so that merging identical copies changes nothing.
function ordered(events) {
    return sort(events, (x, y) => {
        if (x[0] != y[0]) return x[0] - y[0];
        const a = sprintf('%J', x), b = sprintf('%J', y);
        return a < b ? -1 : (a > b ? 1 : 0);
    });
}

// Returns true when the document changed, including when only the dropped counter advanced.
export function add_event(doc, ts, kind, values) {
    const event = [ts, kind, values];
    if (!valid_event(event, doc.day)) return false;
    const key = identity(event);
    let same = 0;
    for (let e in doc.events) {
        if (identity(e) == key) return false;
        if (e[1] == kind) same++;
    }
    if (length(doc.events) >= MAX_EVENTS || same >= MAX_PER_KIND) {
        doc.dropped++;
        return true;
    }
    push(doc.events, event);
    ordered(doc.events);
    return true;
}

// Recovery merge. Each metric keeps the record with more samples, so nothing counts twice.
export function merge_days(a, b) {
    if (!a) return b;
    if (!b) return a;
    const fuller = (x, y) => !x ? y : (!y || x[0] >= y[0] ? x : y);
    const rows = {};
    for (let doc in [a, b])
        for (let row in doc.rows) {
            const known = rows['' + row[0]];
            if (!known) {
                rows['' + row[0]] = slice(row);
                continue;
            }
            if (row[1] > known[1]) known[1] = row[1];
            if (row[6] != null && (known[6] == null || row[6] < known[6])) known[6] = row[6];
            for (let slot in INDOOR_SLOTS) known[slot] = fuller(known[slot], row[slot]);
            if (row[9]) {
                const out = known[9] ? slice(known[9]) : [null, null, null, null, null];
                for (let i = 0; i < 5; i++) out[i] = fuller(out[i], row[9][i]);
                known[9] = out;
            }
        }
    const out = empty_day(a.day);
    for (let mark in ['last', 'wlast', 'alast', 'dropped'])
        out[mark] = a[mark] > b[mark] ? a[mark] : b[mark];
    for (let start in sort(keys(rows), (x, y) => int(x) - int(y)))
        push(out.rows, rows[start]);
    const seen = {};
    const events = [];
    for (let doc in [a, b])
        for (let event in doc.events) {
            const key = identity(event);
            if (!seen[key]) {
                seen[key] = true;
                push(events, event);
            }
        }
    ordered(events);
    out.events = length(events) > MAX_EVENTS ? slice(events, length(events) - MAX_EVENTS) : events;
    return out;
}

// Merged view over one or more directories (live data first, restored data second), covering
// `days` days that end `skip` days before today.
export function query(dirs, now, days, keep, cuts, skip) {
    const limit = retention_days(keep);
    const back = skip || 0;
    const span = days < limit - back ? days : (limit > back ? limit - back : 0);
    const today = int(now / 86400);
    const out = { v: 1, generated_at: now, bucket: BUCKET, retention_days: limit, days: span,
                  stored_days: 0, dropped: 0, rows: [], events: [] };
    for (let day = today - back - span + 1; day <= today - back; day++) {
        let doc = null, first = null;
        for (let dir in dirs) {
            // An identical second copy (the usual case after a flush) is not parsed or merged.
            const text = readfile(day_file(dir, day), MAX_FILE);
            if (type(text) != 'string' || text == first) continue;
            if (first == null) first = text;
            doc = merge_days(doc, load_day(dir, day));
        }
        if (!doc) continue;
        apply_cuts(doc, cuts || {});
        out.stored_days++;
        out.dropped += doc.dropped;
        for (let row in doc.rows) push(out.rows, row);
        for (let event in doc.events) push(out.events, event);
    }
    return out;
}

export function load_state(dir) {
    try {
        const text = readfile(dir + '/state.json', 8192);
        const state = text ? json(text) : null;
        if (type(state) == 'object' && type(state.last) == 'object') return state;
    } catch (error) {
        // A damaged state file restarts transition detection.
    }
    return { last: {}, prediction: null, action: null, feed: null };
}

// Collector-side observer. Turns validated broker samples into rollups and transition events.
export function recorder(dir, keep, cuts_path) {
    const state = load_state(dir);
    let stored_state = sprintf('%J', state);
    const cuts = load_cuts(cuts_path);
    const days = {};
    const dirty = {};

    const open_day = ts => {
        const day = int(ts / 86400);
        if (!days['' + day]) {
            days['' + day] = load_day(dir, day) || empty_day(day);
            prune(dir, ts, keep);
        }
        return days['' + day];
    };
    const touch = (doc, changed) => {
        if (changed) dirty['' + doc.day] = true;
        return changed;
    };
    const event = (ts, kind, values) => {
        if (ts < (cuts[CATEGORY[kind]] || 0)) return false;
        const doc = open_day(ts);
        return touch(doc, add_event(doc, ts, kind, values));
    };
    // Emits only on a change from a previously observed value.
    const transition = (ts, kind, values) => {
        const key = sprintf('%J', values);
        const known = state.last[kind];
        state.last[kind] = key;
        if (known != null && known != key) event(ts, kind, values);
    };

    const score = (ts, value) => {
        const p = state.prediction;
        if (!p) return;
        const reading = p.metric == 1 ? value.co2 : value.pm25;
        const minute = int(ts / 60);
        if (number(reading) && ts > p.ts && minute != p.minute) {
            p.minute = minute;
            p.samples++;
        }
        let result = null;
        if (number(reading) && ts <= p.deadline && reading >= p.target) result = 'hit';
        else if (ts > p.deadline)
            result = p.samples * 60 >= (p.deadline - p.ts) * 0.7 ? 'miss' : 'unscored';
        if (!result) return;
        event(ts, 'predeval', [p.metric, result, int((ts - p.ts) / 60), p.intervened ? 1 : 0]);
        state.prediction = null;
    };

    const intel = (ts, v) => {
        if (v.pred == 'approaching' && state.last.predstate != 'approaching' && !state.prediction &&
            (v.pm == 1 || v.pm == 2) && number(v.pt) && number(v.phi) && v.phi >= 1 && v.phi <= 60) {
            state.prediction = { metric: v.pm, target: v.pt, ts, deadline: ts + int(v.phi + 5) * 60,
                                 samples: 0, minute: 0, intervened: false };
            event(ts, 'pred', [v.pm, v.pt, v.plo, v.phi]);
        }
        state.last.predstate = v.pred;
        if (type(v.act_id) == 'string' && length(v.act_id) && length(v.act_id) <= 12 && type(v.act_e) == 'int') {
            const action = state.action;
            if (v.act_st == 'Tracking' && state.prediction) state.prediction.intervened = true;
            if (!action || action.id != v.act_id) {
                state.action = { id: v.act_id, elapsed: v.act_e, recorded: false, seen: false };
            } else if (!action.recorded && v.act_e == action.elapsed && action.seen &&
                       type(v.act_st) == 'string' && v.act_st != 'Idle' && v.act_st != 'Tracking') {
                // A frozen elapsed time after it advanced marks a finished device-side action.
                event(ts, 'action', [substr(v.act_st, 0, 24), v.act_b, v.act_c, v.act_e]);
                action.recorded = true;
            } else if (v.act_e != action.elapsed) {
                action.elapsed = v.act_e;
                action.seen = true;
            }
        }
    };

    // Device history feed: a ring of recent records repeated every minute.
    // r = [[sequence, kind(1 rule, 2 profile), a, b, c, age_seconds], ...], oldest first.
    const feed = (ts, v) => {
        let known = state.feed;
        if (known && known.boot != v.boot) {
            event(ts, 'dev', ['restart']);
            // Records not yet published when the device restarted cannot be counted.
            event(ts, 'gap', ['restart', null]);
            known = { boot: v.boot, seq: 0 };
        }
        let seq = known ? known.seq : null;
        for (let r in v.r) {
            if (seq != null && r[0] <= seq) continue;
            const expected = (seq == null ? 0 : seq) + 1;
            if (r[0] > expected) event(ts, 'gap', [seq == null ? 'unreceived' : 'overflow', r[0] - expected]);
            event(ts - r[5], r[1] == 1 ? 'rule' : 'profile', [r[2], r[3], r[4], r[0], v.boot]);
            seq = r[0];
        }
        // Records that never fitted into any payload still advance the device counter.
        const newest = v.next - 1;
        if (newest > (seq || 0)) {
            if (seq != null) event(ts, 'gap', ['overflow', newest - seq]);
            seq = newest;
        }
        state.feed = { boot: v.boot, seq: seq || 0, ts, night: v.night };
    };

    const sessions = (ts, v) => {
        // An idle engine rests at the first phase, so a reset or restart is not a phase change.
        // Row 4 is the focus session: Running, Paused or Waiting.
        const focus = v.sessions[4];
        if (focus && (focus[0] == 1 || focus[0] == 2 || focus[0] == 5))
            transition(ts, 'focus', [v.phase, v.cycle]);
        const before = state.last.sessions;
        const now_states = [];
        for (let i = 0; i < length(v.sessions); i++) {
            const row = v.sessions[i];
            push(now_states, row[0]);
            // Running(1) or Paused(2) ending as Idle(0), Complete(3) or Cancelled(4).
            if (before && (before[i] == 1 || before[i] == 2) && (row[0] == 0 || row[0] == 3 || row[0] == 4))
                event(ts, 'session', [i, row[0], row[1], row[2]]);
        }
        state.last.sessions = now_states;
    };

    const agenda = (ts, v) => {
        const before = state.last.agenda;
        const current = {};
        for (let row in v.events) {
            // Row: [id, due, disposition, category]
            current[row[0]] = row[2];
            if (before && row[2] != 0 && before[row[0]] != row[2])
                event(ts, 'agenda', [row[3], row[2]]);
        }
        state.last.agenda = current;
    };

    return (name, ts, value) => {
        if (type(ts) != 'int' || type(value) != 'object') return;
        if (name == 'indoor') {
            const doc = open_day(ts);
            if (ts >= (cuts.indoor || 0)) touch(doc, add_sample(doc, ts, value));
            transition(ts, 'sev', [value.sev]);
            score(ts, value);
        } else if (name == 'weather' || name == 'aqi') {
            const doc = open_day(ts);
            if (ts >= (cuts.outdoor || 0)) touch(doc, add_outdoor(doc, name, ts, value));
        } else if (name == 'status') {
            transition(ts, 'dev', [value.state]);
            transition(ts, 'fw', [substr(value.fw, 0, 24)]);
        } else if (name == 'intel') {
            intel(ts, value);
        } else if (name == 'history_log') {
            feed(ts, value);
        } else if (name == 'productivity_sessions') {
            sessions(ts, value);
        } else if (name == 'productivity_events') {
            agenda(ts, value);
        } else if (name == 'nas') {
            transition(ts, 'nas', [value.mounted ? 1 : 0, value.disk_ok ? 1 : 0, value.smart]);
        } else if (name == 'network') {
            transition(ts, 'net', [value.gw, value.inet, value.dns, value.svc_down]);
        } else if (name == 'routers') {
            transition(ts, 'routers', [value.online, value.total]);
        } else if (name == 'backup') {
            transition(ts, 'backup', [value.state]);
        } else if (name == 'transmission' && value.last_event != null) {
            transition(ts, 'download', [value.last_event, value.last_event_ts]);
        }
        // Day files are saved before the state that marks their input as consumed.
        for (let key in keys(dirty)) {
            apply_cuts(days[key], cuts);
            if (save_day(dir, days[key])) delete dirty[key];
        }
        const encoded = sprintf('%J', state);
        if (encoded != stored_state && writefile(dir + '/state.json.new', encoded) == length(encoded) &&
            rename(dir + '/state.json.new', dir + '/state.json'))
            stored_state = encoded;
    };
}

// Physically removes deleted data from a directory's day files.
export function scrub(dir, cuts) {
    let changed = 0;
    for (let day in list_days(dir)) {
        const doc = load_day(dir, day);
        if (doc && apply_cuts(doc, cuts) && save_day(dir, doc)) changed++;
    }
    return changed;
}
