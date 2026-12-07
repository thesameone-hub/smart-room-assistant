// Bounded read-only ICS parser -> retained home/calendar/events JSON (<= 512 B).
// Reads only a local ICS file path from UCI config; writes state only under /tmp/.
import { readfile, writefile, rename } from 'fs';

const TOPIC = 'home/calendar/events';
const MAX_ICS_BYTES = 131072;
const MAX_VEVENTS = 200;
const MAX_OUT_EVENTS = 5;
const HORIZON_S = 604800; // 7 days
const MAX_PAYLOAD = 512;
const MAX_LINE_LEN = 2048;
const MAX_TITLE_LEN = 24;
const MIN_EPOCH = 1704067200;
const DEFAULT_STATE_DIR = '/tmp/cgdn1-calendar';

const PRINTABLE = ' !"#$%&\'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~';
const HEX = '0123456789abcdef';
const UPPER_FROM = 'abcdefghijklmnopqrstuvwxyz';
const UPPER_TO = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';
const DAY_NAMES = ['SU', 'MO', 'TU', 'WE', 'TH', 'FR', 'SA'];

function upper_ascii(s) {
    let out = '';
    for (let i = 0; i < length(s); i++) {
        const ch = substr(s, i, 1);
        const pos = index(UPPER_FROM, ch);
        out += pos >= 0 ? substr(UPPER_TO, pos, 1) : ch;
    }
    return out;
}

function trim_ascii(s) {
    let a = 0, b = length(s);
    while (a < b && (substr(s, a, 1) == ' ' || substr(s, a, 1) == '\t' || substr(s, a, 1) == '\r' || substr(s, a, 1) == '\n'))
        a++;
    while (b > a && (substr(s, b - 1, 1) == ' ' || substr(s, b - 1, 1) == '\t' || substr(s, b - 1, 1) == '\r' || substr(s, b - 1, 1) == '\n'))
        b--;
    return substr(s, a, b - a);
}

function split_char(s, sep) {
    let out = [], start = 0;
    const n = length(s);
    for (let i = 0; i <= n; i++) {
        if (i == n || substr(s, i, 1) == sep) {
            push(out, substr(s, start, i - start));
            start = i + 1;
        }
    }
    return out;
}

function hex8(n) {
    let v = n % 4294967296;
    if (v < 0) v += 4294967296;
    let out = '';
    for (let i = 0; i < 8; i++) {
        out = substr(HEX, v % 16, 1) + out;
        v = int(v / 16);
    }
    return out;
}

function event_id(seed) {
    let h = 2166136261;
    for (let i = 0; i < length(seed); i++) {
        const idx = index(PRINTABLE, substr(seed, i, 1));
        const code = idx >= 0 ? idx + 32 : 63;
        h = (h * 131 + code) % 4294967296;
    }
    return hex8(h);
}

function sanitize_title(raw) {
    let unesc = '';
    for (let i = 0; i < length(raw); i++) {
        const ch = substr(raw, i, 1);
        if (ch == '\\' && i + 1 < length(raw)) {
            const nx = substr(raw, i + 1, 1);
            if (nx == 'n' || nx == 'N') {
                unesc += ' ';
                i++;
                continue;
            }
            if (nx == ',' || nx == ';' || nx == '\\') {
                unesc += nx;
                i++;
                continue;
            }
        }
        unesc += ch;
    }
    let clean = '', prev_sp = true;
    for (let i = 0; i < length(unesc); i++) {
        let ch = substr(unesc, i, 1);
        if (ch == '|') ch = '-';
        if (ch == '\t' || ch == '\r' || ch == '\n') ch = ' ';
        const idx = index(PRINTABLE, ch);
        if (idx < 0) continue;
        if (ch == ' ') {
            if (prev_sp) continue;
            prev_sp = true;
        } else {
            prev_sp = false;
        }
        clean += ch;
        if (length(clean) >= MAX_TITLE_LEN) break;
    }
    clean = trim_ascii(clean);
    return length(clean) > 0 ? clean : 'Event';
}

function is_leap(y) {
    return (y % 4 == 0 && y % 100 != 0) || (y % 400 == 0);
}

function days_in_month(y, m) {
    const dim = [0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
    if (m == 2 && is_leap(y)) return 29;
    return m >= 1 && m <= 12 ? dim[m] : 0;
}

function days_from_civil(y, m, d) {
    const yr = y - (m <= 2 ? 1 : 0);
    const era = int(yr / 400);
    const yoe = yr - era * 400;
    const doy = int((153 * (m + (m > 2 ? -3 : 9)) + 2) / 5) + d - 1;
    const doe = yoe * 365 + int(yoe / 4) - int(yoe / 100) + doy;
    return era * 146097 + doe - 719468;
}

function weekday_from_days(days) {
    const w = (days + 4) % 7;
    return w < 0 ? w + 7 : w; // 0=SU..6=SA
}

// Accepts only UTC/GMT and explicit fixed-offset TZIDs; rejects DST-dependent zones.
function parse_fixed_tzid(tzid) {
    const u = upper_ascii(trim_ascii(tzid));
    if (u == 'UTC' || u == 'GMT' || u == 'ETC/UTC' || u == 'ETC/GMT' || u == 'ETC/GMT+0' || u == 'ETC/GMT-0')
        return 0;
    let m = match(u, /^ETC\/GMT([+-])([0-9]{1,2})$/);
    if (m) {
        const hrs = int(m[2]);
        if (hrs > 14) return null;
        // POSIX Etc/GMT-5 is UTC+05:00.
        return (m[1] == '-' ? 1 : -1) * hrs * 3600;
    }
    m = match(u, /^(UTC|GMT)?([+-])([0-9]{2}):?([0-9]{2})$/);
    if (m) {
        const hh = int(m[3]), mm = int(m[4]);
        if (hh > 14 || mm > 59) return null;
        return (m[2] == '+' ? 1 : -1) * (hh * 3600 + mm * 60);
    }
    m = match(u, /^(UTC|GMT)([+-])([0-9]{1,2})$/);
    if (m) {
        const hh = int(m[3]);
        if (hh > 14) return null;
        return (m[2] == '+' ? 1 : -1) * hh * 3600;
    }
    return null;
}

function parse_ics_time(val, tzid, is_date_param, default_offset_s) {
    const s = trim_ascii(val);
    let offset_s = default_offset_s;
    if (tzid != null && length(tzid) > 0) {
        offset_s = parse_fixed_tzid(tzid);
        if (offset_s == null) return null;
    }
    let m = match(s, /^([0-9]{4})([0-9]{2})([0-9]{2})$/);
    if (m) {
        const y = int(m[1]), mo = int(m[2]), d = int(m[3]);
        if (y < 1970 || y > 2099 || mo < 1 || mo > 12 || d < 1 || d > days_in_month(y, mo)) return null;
        const days = days_from_civil(y, mo, d);
        return { epoch: days * 86400 - offset_s, all_day: true, offset_s };
    }
    if (is_date_param) return null;
    m = match(s, /^([0-9]{4})([0-9]{2})([0-9]{2})T([0-9]{2})([0-9]{2})([0-9]{2})(Z?)$/);
    if (!m) return null;
    const y = int(m[1]), mo = int(m[2]), d = int(m[3]);
    const hh = int(m[4]), mi = int(m[5]), ss = int(m[6]);
    if (y < 1970 || y > 2099 || mo < 1 || mo > 12 || d < 1 || d > days_in_month(y, mo) ||
        hh > 23 || mi > 59 || ss > 59) return null;
    const eff_off = m[7] == 'Z' ? 0 : offset_s;
    const days = days_from_civil(y, mo, d);
    return { epoch: days * 86400 + hh * 3600 + mi * 60 + ss - eff_off, all_day: false, offset_s: eff_off };
}

function is_binary_text(text) {
    if (index(text, '\0') >= 0) return true;
    const sample = length(text) > 512 ? 512 : length(text);
    let bad = 0;
    for (let i = 0; i < sample; i++) {
        const ch = substr(text, i, 1);
        if (ch == '\r' || ch == '\n' || ch == '\t') continue;
        if (index(PRINTABLE, ch) < 0) bad++;
    }
    return sample > 0 && bad * 20 > sample;
}

function unfold_lines(text) {
    let lines = [], cur = '';
    const n = length(text);
    let i = 0;
    while (i < n) {
        let end = i;
        while (end < n && substr(text, end, 1) != '\n') end++;
        let line_len = end - i;
        if (line_len > 0 && substr(text, i + line_len - 1, 1) == '\r') line_len--;
        const capped = line_len > MAX_LINE_LEN ? MAX_LINE_LEN : line_len;
        const raw = substr(text, i, capped);
        i = end < n ? end + 1 : n;
        if (length(raw) > 0 && (substr(raw, 0, 1) == ' ' || substr(raw, 0, 1) == '\t')) {
            if (length(cur) < MAX_LINE_LEN) {
                const room = MAX_LINE_LEN - length(cur);
                cur += substr(raw, 1, room);
            }
        } else {
            if (length(cur) > 0) push(lines, cur);
            cur = raw;
        }
    }
    if (length(cur) > 0) push(lines, cur);
    return lines;
}

function parse_prop_line(line) {
    // The first colon outside double quotes ends the name and parameters (TZID="UTC+05:30" is legal).
    let colon = -1, quoted = false;
    for (let i = 0; i < length(line); i++) {
        const ch = substr(line, i, 1);
        if (ch == '"') quoted = !quoted;
        else if (ch == ':' && !quoted) { colon = i; break; }
    }
    if (colon <= 0) return null;
    const left = substr(line, 0, colon);
    const val = substr(line, colon + 1);
    const parts = split_char(left, ';');
    const name = upper_ascii(trim_ascii(parts[0]));
    let tzid = null, is_date = false;
    for (let i = 1; i < length(parts); i++) {
        const p = parts[i];
        const eq = index(p, '=');
        if (eq <= 0) continue;
        const pk = upper_ascii(trim_ascii(substr(p, 0, eq)));
        let pv = trim_ascii(substr(p, eq + 1));
        if (length(pv) >= 2 && substr(pv, 0, 1) == '"' && substr(pv, length(pv) - 1, 1) == '"')
            pv = substr(pv, 1, length(pv) - 2);
        if (pk == 'TZID') tzid = pv;
        else if (pk == 'VALUE' && upper_ascii(pv) == 'DATE') is_date = true;
    }
    return { name, tzid, is_date, val };
}

function parse_rrule(val, default_offset_s) {
    const parts = split_char(trim_ascii(val), ';');
    let freq = null, interval = 1, count = 0, until = 0, byday_mask = 0;
    for (let i = 0; i < length(parts); i++) {
        const p = parts[i];
        const eq = index(p, '=');
        if (eq <= 0) continue;
        const k = upper_ascii(trim_ascii(substr(p, 0, eq)));
        const v = upper_ascii(trim_ascii(substr(p, eq + 1)));
        if (k == 'FREQ') {
            if (v != 'DAILY' && v != 'WEEKLY') return null;
            freq = v;
        } else if (k == 'INTERVAL') {
            if (!match(v, /^[0-9]{1,3}$/)) return null;
            interval = int(v);
            if (interval < 1 || interval > 365) return null;
        } else if (k == 'COUNT') {
            if (!match(v, /^[0-9]{1,5}$/)) return null;
            count = int(v);
            if (count < 1 || count > 10000) return null;
        } else if (k == 'UNTIL') {
            const t = parse_ics_time(v, null, false, default_offset_s);
            if (t == null) return null;
            until = t.all_day ? t.epoch + 86399 : t.epoch;
        } else if (k == 'BYDAY') {
            const days = split_char(v, ',');
            for (let j = 0; j < length(days); j++) {
                const dn = trim_ascii(days[j]);
                const di = index(DAY_NAMES, dn);
                if (di < 0) return null;
                byday_mask = byday_mask | (1 << di);
            }
        }
    }
    if (freq == null) return null;
    return { freq, interval, count, until, byday_mask };
}

function has_exdate(exdates, epoch) {
    for (let i = 0; i < length(exdates); i++) {
        if (exdates[i] == epoch) return true;
    }
    return false;
}

function emit_occ(out, ev, start) {
    const end = start + ev.dur;
    const seed = (length(ev.uid) > 0 ? ev.uid : ev.title) + '|' + start;
    push(out, {
        id: event_id(seed),
        start,
        end,
        all_day: ev.all_day,
        title: ev.title
    });
}

function expand_event(ev, now, horizon_end, out) {
    const r = ev.rrule;
    if (r == null) {
        if (ev.start <= horizon_end && ev.start + ev.dur > now && !has_exdate(ev.exdates, ev.start))
            emit_occ(out, ev, ev.start);
        return;
    }
    const local_start = ev.start + ev.offset_s;
    const tod = ((local_start % 86400) + 86400) % 86400;
    const start_day = int((local_start - tod) / 86400);
    const limit_end = (r.until > 0 && r.until < horizon_end) ? r.until : horizon_end;

    if (r.freq == 'DAILY') {
        const step = r.interval * 86400;
        let cur = ev.start;
        let produced = 0;
        if (r.count == 0 && r.byday_mask == 0 && cur + ev.dur <= now) {
            const skip = int((now - (cur + ev.dur)) / step);
            if (skip > 0) cur += skip * step;
        }
        for (let iter = 0; iter < 2048 && cur <= limit_end; iter++) {
            const day_num = int((cur + ev.offset_s - tod) / 86400);
            const wd = weekday_from_days(day_num);
            if (r.byday_mask == 0 || (r.byday_mask & (1 << wd))) {
                produced++;
                if (cur + ev.dur > now && !has_exdate(ev.exdates, cur))
                    emit_occ(out, ev, cur);
                if (r.count > 0 && produced >= r.count) break;
            }
            cur += step;
        }
        return;
    }

    // FREQ=WEEKLY (WKST=MO: Monday=0 offset within week)
    const start_wd = weekday_from_days(start_day);
    const mask = r.byday_mask != 0 ? r.byday_mask : (1 << start_wd);
    const mon_offset = (start_wd + 6) % 7;
    let week_mon = start_day - mon_offset;
    let produced = 0;
    if (r.count == 0 && ev.start + ev.dur <= now) {
        const now_day = int((now + ev.offset_s) / 86400);
        const weeks_diff = int((now_day - week_mon) / (7 * r.interval)) - 1;
        if (weeks_diff > 0) week_mon += weeks_diff * 7 * r.interval;
    }
    for (let w = 0; w < 1024; w++) {
        const base_epoch = week_mon * 86400 + tod - ev.offset_s;
        if (base_epoch > limit_end) break;
        for (let d = 0; d < 7; d++) {
            const day_num = week_mon + d;
            const wd = weekday_from_days(day_num);
            if (!(mask & (1 << wd))) continue;
            const cand = day_num * 86400 + tod - ev.offset_s;
            if (cand < ev.start) continue;
            if (cand > limit_end) return;
            produced++;
            if (cand + ev.dur > now && !has_exdate(ev.exdates, cand))
                emit_occ(out, ev, cand);
            if (r.count > 0 && produced >= r.count) return;
        }
        week_mon += 7 * r.interval;
    }
}

function parse_ics(text, now, default_offset_s) {
    if (type(text) != 'string' || length(text) == 0 || length(text) > MAX_ICS_BYTES) return null;
    if (type(now) != 'int' || now < MIN_EPOCH) return null;
    if (is_binary_text(text)) return null;
    const def_off = type(default_offset_s) == 'int' ? default_offset_s : 0;
    const lines = unfold_lines(text);
    let in_event = false, sub_depth = 0, seen = 0;
    let ev = null;
    let out = [];
    const horizon_end = now + HORIZON_S;

    for (let i = 0; i < length(lines); i++) {
        const prop = parse_prop_line(lines[i]);
        if (prop == null) continue;
        const nm = prop.name;
        const uv = upper_ascii(trim_ascii(prop.val));

        if (nm == 'BEGIN') {
            if (uv == 'VEVENT') {
                if (in_event) {
                    // Hostile nested BEGIN:VEVENT: abort current malformed event.
                    ev = null;
                    in_event = false;
                    sub_depth = 0;
                    continue;
                }
                if (seen >= MAX_VEVENTS) break;
                seen++;
                in_event = true;
                sub_depth = 0;
                ev = {
                    uid: '', title: 'Event', start: null, end: null,
                    all_day: false, offset_s: def_off, cancelled: false,
                    bad: false, rrule: null, exdates: []
                };
            } else if (in_event) {
                sub_depth++;
            }
            continue;
        }

        if (nm == 'END') {
            if (in_event && sub_depth > 0) {
                sub_depth--;
            } else if (in_event && uv == 'VEVENT') {
                if (!ev.bad && !ev.cancelled && ev.start != null) {
                    let dur = ev.end != null ? (ev.end - ev.start) : (ev.all_day ? 86400 : 3600);
                    if (dur > 0) {
                        ev.dur = dur;
                        expand_event(ev, now, horizon_end, out);
                    }
                }
                in_event = false;
                ev = null;
            }
            continue;
        }

        if (!in_event || sub_depth > 0 || ev.bad) continue;

        if (nm == 'STATUS' && uv == 'CANCELLED') {
            ev.cancelled = true;
        } else if (nm == 'UID') {
            ev.uid = trim_ascii(substr(prop.val, 0, 128));
        } else if (nm == 'SUMMARY') {
            ev.title = sanitize_title(prop.val);
        } else if (nm == 'DTSTART') {
            const t = parse_ics_time(prop.val, prop.tzid, prop.is_date, def_off);
            if (t == null) { ev.bad = true; }
            else { ev.start = t.epoch; ev.all_day = t.all_day; ev.offset_s = t.offset_s; }
        } else if (nm == 'DTEND') {
            const t = parse_ics_time(prop.val, prop.tzid, prop.is_date, def_off);
            if (t == null) { ev.bad = true; }
            else { ev.end = t.epoch; }
        } else if (nm == 'RRULE') {
            const r = parse_rrule(prop.val, def_off);
            if (r != null) ev.rrule = r;
        } else if (nm == 'EXDATE') {
            const items = split_char(prop.val, ',');
            for (let j = 0; j < length(items); j++) {
                const t = parse_ics_time(items[j], prop.tzid, prop.is_date, def_off);
                if (t != null) push(ev.exdates, t.epoch);
            }
        }
    }

    sort(out, (a, b) => (a.start - b.start) || (a.end - b.end) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
    return slice(out, 0, MAX_OUT_EVENTS);
}

function build_payload(events, now, src) {
    if (type(events) != 'array' || type(now) != 'int' || now < MIN_EPOCH) return null;
    const source = (type(src) == 'string' && length(src) > 0 && length(src) <= 24) ? src : 'ics';
    let list = slice(events, 0, MAX_OUT_EVENTS);
    while (true) {
        let obj = { v: 1, ts: now, src: source, n: length(list) };
        for (let i = 0; i < length(list); i++) {
            const e = list[i];
            obj['e' + i] = e.id + '|' + e.start + '|' + e.end + '|' + (e.all_day ? '1' : '0') + '|' + e.title;
        }
        const encoded = sprintf('%J', obj);
        if (length(encoded) <= MAX_PAYLOAD) return encoded;
        if (length(list) == 0) return null;
        list = slice(list, 0, length(list) - 1);
    }
}

function parse_uci_config(text) {
    let cfg = { ics_path: '', tz_offset_min: 0, state_dir: DEFAULT_STATE_DIR, src: 'ics', poll_seconds: 300 };
    if (type(text) != 'string') return cfg;
    const lines = split_char(text, '\n');
    for (let i = 0; i < length(lines); i++) {
        const line = trim_ascii(lines[i]);
        if (length(line) == 0 || substr(line, 0, 1) == '#') continue;
        const m = match(line, /^option[[:space:]]+([a-z0-9_]+)[[:space:]]+['"]?([^'"]*)['"]?$/);
        if (!m) continue;
        const k = m[1], v = trim_ascii(m[2]);
        if (k == 'ics_path') cfg.ics_path = v;
        else if (k == 'tz_offset_min' && match(v, /^-?[0-9]{1,4}$/)) {
            const off = int(v);
            if (off >= -720 && off <= 840) cfg.tz_offset_min = off;
        } else if (k == 'state_dir' && substr(v, 0, 5) == '/tmp/') cfg.state_dir = v;
        else if (k == 'src' && match(v, /^[a-z0-9_-]{1,24}$/)) cfg.src = v;
        else if (k == 'poll_seconds' && match(v, /^[0-9]{3,4}$/)) {
            const ps = int(v);
            if (ps >= 120 && ps <= 900) cfg.poll_seconds = ps;
        }
    }
    return cfg;
}

function run_once(cfg_path, now) {
    const cfg_text = readfile(cfg_path, 4096);
    if (cfg_text == null) return null;
    const cfg = parse_uci_config(cfg_text);
    if (length(cfg.ics_path) == 0) return null;
    const ics = readfile(cfg.ics_path, MAX_ICS_BYTES + 1);
    if (ics == null || length(ics) > MAX_ICS_BYTES) return null;
    const events = parse_ics(ics, now, cfg.tz_offset_min * 60);
    if (events == null) return null;
    const payload = build_payload(events, now, cfg.src);
    if (payload == null) return null;
    if (substr(cfg.state_dir, 0, 5) == '/tmp/') {
        const tmp = cfg.state_dir + '/events.json.new';
        const dst = cfg.state_dir + '/events.json';
        if (writefile(tmp, payload) != null) rename(tmp, dst);
    }
    return payload;
}

if (type(ARGV) == 'array' && ARGV[0] != '--lib') {
    const mode = ARGV[0];
    if (mode == '--once' && length(ARGV) == 2) {
        const now = time();
        if (now >= MIN_EPOCH) {
            const payload = run_once(ARGV[1], now);
            if (payload != null) print(payload + '\n');
        }
        exit(0);
    } else if (mode == '--fixture' && length(ARGV) == 4) {
        const ics_path = ARGV[1];
        const now = int(ARGV[2]);
        const tz_min = int(ARGV[3]);
        if (now < MIN_EPOCH || tz_min < -720 || tz_min > 840) exit(1);
        const ics = readfile(ics_path, MAX_ICS_BYTES + 1);
        if (ics == null || length(ics) > MAX_ICS_BYTES) exit(1);
        const events = parse_ics(ics, now, tz_min * 60);
        if (events == null) exit(1);
        const payload = build_payload(events, now, 'ics');
        if (payload == null) exit(1);
        print(payload + '\n');
        exit(0);
    } else {
        exit(2);
    }
}
