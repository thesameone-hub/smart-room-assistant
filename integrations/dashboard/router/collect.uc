import { display_text } from './productivity_schedule.uc';
import { recorder, retention_days, CUTS_PATH } from './history_store.uc';
import { open, readfile, rename, unlink } from 'fs';

const directory = ARGV[0];
const topics = {
    'cgdn1/status': ['status', null],
    'cgdn1/telemetry/summary': ['indoor', 180],
    'cgdn1/telemetry/intel': ['intel', 180],
    'cgdn1/telemetry/history': ['history_log', 180],
    'cgdn1/productivity/sessions': ['productivity_sessions', 45],
    'cgdn1/productivity/events': ['productivity_events', 45],
    'home/outdoor/weather': ['weather', 7200],
    'home/outdoor/aqi': ['aqi', 7200],
    'home/outdoor/forecast': ['forecast', 7200],
    'home/outdoor/aqi_forecast': ['aqi_forecast', 7200],
    'home/infra/transmission/status': ['transmission', 180],
    'home/infra/nas/status': ['nas', 180],
    'home/infra/backup/status': ['backup', 7200],
    'home/infra/network/status': ['network', 600],
    'home/infra/routers/status': ['routers', 600]
};
const wmo = [0, 1, 2, 3, 45, 48, 51, 53, 55, 56, 57, 61, 63, 65, 66, 67,
              71, 73, 75, 77, 80, 81, 82, 85, 86, 95, 96, 99];

function numeric(value, low, high) {
    return (type(value) == 'int' || type(value) == 'double') && value >= low && value <= high;
}

function utf8_text(v, min, max) {
    if (type(v) != 'string' || length(v) < min || length(v) > max)
        return false;
    const n = length(v);
    let i = 0, nonblank = false;
    while (i < n) {
        const b0 = ord(v, i);
        if (b0 < 0x80) {
            if (b0 < 0x20 || b0 == 0x7F) return false;
            if (b0 != 0x20) nonblank = true;
            i += 1;
        } else if (b0 >= 0xC2 && b0 <= 0xDF && i + 1 < n) {
            const b1 = ord(v, i + 1);
            if ((b1 & 0xC0) != 0x80) return false;
            const cp = ((b0 & 0x1F) << 6) | (b1 & 0x3F);
            if (cp >= 0x80 && cp <= 0x9F) return false;
            nonblank = true;
            i += 2;
        } else if (b0 >= 0xE0 && b0 <= 0xEF && i + 2 < n) {
            const b1 = ord(v, i + 1), b2 = ord(v, i + 2);
            if ((b1 & 0xC0) != 0x80 || (b2 & 0xC0) != 0x80 || (b0 == 0xE0 && b1 < 0xA0) || (b0 == 0xED && b1 >= 0xA0))
                return false;
            nonblank = true;
            i += 3;
        } else if (b0 >= 0xF0 && b0 <= 0xF4 && i + 3 < n) {
            const b1 = ord(v, i + 1), b2 = ord(v, i + 2), b3 = ord(v, i + 3);
            if ((b1 & 0xC0) != 0x80 || (b2 & 0xC0) != 0x80 || (b3 & 0xC0) != 0x80 ||
                (b0 == 0xF0 && b1 < 0x90) || (b0 == 0xF4 && b1 > 0x8F))
                return false;
            nonblank = true;
            i += 4;
        } else {
            return false;
        }
    }
    return min == 0 || nonblank;
}

function check(name, v, now, age) {
    if (type(v) != 'object' || type(v.v) != 'int' || v.v != 1)
        return false;
    if (name == 'status')
        return length(keys(v)) == 4 + (('custom_schema' in v) ? 1 : 0) + (('custom_types' in v) ? 1 : 0) &&
            (!('custom_types' in v) || (v.custom_schema === 1 && (v.custom_types === 1 || v.custom_types === 3 || v.custom_types === 7 || v.custom_types === 15 || v.custom_types === 31 || v.custom_types === 63 || v.custom_types === 127))) &&
            (!('custom_schema' in v) || (type(v.custom_schema) == 'int' && v.custom_schema == 1)) &&
            'ts' in v && v.ts == null &&
            (v.state == 'online' || v.state == 'offline') &&
            type(v.fw) == 'string' && match(v.fw, /^[0-9]+\.[0-9]+\.[0-9]+([+-][a-zA-Z0-9.-]+)?$/);
    if (type(v.ts) != 'int' || v.ts < 1704067200 || v.ts > now || now - v.ts >= age)
        return false;
    if (name == 'productivity_sessions') {
        if (type(v.rev) != 'int' || !numeric(v.phase, 0, 2) || !numeric(v.cycle, 1, 12) ||
            type(v.sessions) != 'array' || length(v.sessions) != 5 || type(v.policy) != 'array' || length(v.policy) != 7)
            return false;
        for (let row in v.sessions)
            if (type(row) != 'array' || length(row) != 4 || !numeric(row[0], 0, 5) ||
                !numeric(row[1], 0, 86400) || !numeric(row[2], 0, 86400) || !display_text(row[3], 0, 24)) return false;
        if ('laps_ms' in v) {
            if (type(v.laps_ms) != 'array' || length(v.laps_ms) > 4) return false;
            let last = 0;
            for (let lap in v.laps_ms) {
                if (type(lap) != 'int' || lap <= last || lap > 86400000) return false;
                last = lap;
            }
        }
        for (let bits in v.policy) if (type(bits) != 'int' || !numeric(bits, 0, 15)) return false;
        return true;
    }
    if (name == 'productivity_events') {
        if (type(v.rev) != 'int' || type(v.events) != 'array' || length(v.events) > 8) return false;
        for (let row in v.events)
            if (type(row) != 'array' || length(row) != 4 || type(row[0]) != 'string' ||
                !display_text(row[0], 1, 24) || match(row[0], /[^a-z0-9-]/) || type(row[1]) != 'int' ||
                !numeric(row[2], 0, 4) || !numeric(row[3], 2, 3)) return false;
        return true;
    }
    if (name == 'history_log') {
        const whole = (x, low, high) => type(x) == 'int' && x >= low && x <= high;
        if (length(keys(v)) != 6 || !whole(v.boot, 0, 4294967295) || !whole(v.next, 1, 4294967295) ||
            type(v.night) != 'array' || length(v.night) != 2 || !whole(v.night[0], 0, 1439) ||
            !whole(v.night[1], 0, 1439) || type(v.r) != 'array' || length(v.r) > 16)
            return false;
        let previous = 0;
        for (let r in v.r) {
            if (type(r) != 'array' || length(r) != 6 || !whole(r[0], previous + 1, v.next - 1) ||
                !whole(r[1], 1, 2) || !whole(r[2], 0, 255) || !whole(r[3], 0, 255) ||
                !whole(r[4], 0, 255) || !whole(r[5], 0, 86400))
                return false;
            previous = r[0];
        }
        return true;
    }
    if (name == 'indoor') {
        const klen = length(keys(v));
        if (klen != 8 && klen != 13 && klen != 15) return false;
        if (!('temp' in v && 'rh' in v && 'co2' in v && 'pm25' in v && 'heap' in v && 'sev' in v)) return false;
        if (klen >= 13 && !('pm1' in v && 'pm10' in v && 'snoozed' in v && 'act' in v && 'rsn' in v)) return false;
        if (klen == 15 && !('oled' in v && 'lvl' in v)) return false;
        return (v.co2 == null || numeric(v.co2, 0, 40000)) &&
            (v.pm25 == null || numeric(v.pm25, 0, 1000)) &&
            (v.temp == null || numeric(v.temp, -40, 85)) &&
            (v.rh == null || numeric(v.rh, 0, 100)) &&
            (!('pm1' in v) || v.pm1 == null || numeric(v.pm1, 0, 1000)) &&
            (!('pm10' in v) || v.pm10 == null || numeric(v.pm10, 0, 1000)) &&
            (!('lvl' in v) || (type(v.lvl) == 'int' && numeric(v.lvl, 1, 6))) &&
            (!('oled' in v) || (type(v.oled) == 'string' && match(v.oled, /^[a-z_]{2,16}$/))) &&
            type(v.heap) == 'int' && numeric(v.heap, 0, 4194304) &&
            v.sev in ['WAIT', 'OK', 'MOD', 'HIGH', 'ALERT'];
    }
    if (name == 'intel') {
        return ('tier' in v && type(v.tier) == 'int' && numeric(v.tier, 1, 6) &&
            'sev' in v && (v.sev in ['WAIT', 'OK', 'MOD', 'HIGH', 'ALERT']) &&
            'conf' in v && (v.conf in ['none', 'low', 'medium', 'high']) &&
            'pred' in v && (v.pred in ['none', 'insufficient', 'unstable', 'exceeded', 'approaching']));
    }
    if (name == 'aqi_forecast') {
        if (length(keys(v)) != 5 || v.src != 'open-meteo' || type(v.base) != 'int' ||
            v.base <= v.ts - 3600 || v.base - v.ts > 10800 ||
            type(v.hourly) != 'string' || length(v.hourly) != 216)
            return false;
        for (let at = 0; at < 216; at += 9) {
            if (!match(substr(v.hourly, at, 9), /^(---|[0-9]{3}){3}$/))
                return false;
        }
        return true;
    }
    if (name == 'forecast') {
        if (length(keys(v)) != 8 || v.src != 'open-meteo' || type(v.base) != 'int' ||
            v.base <= v.ts || v.base - v.ts > 10800 || !('until' in v && 'hi' in v && 'lo' in v) ||
            type(v.hourly) != 'string' || length(v.hourly) != 216)
            return false;
        if (v.until != null || v.hi != null || v.lo != null) {
            if (type(v.until) != 'int' || v.until <= v.ts || v.until - v.ts > 90000 ||
                type(v.hi) != 'int' || type(v.lo) != 'int' || v.lo < -40 || v.hi > 60 || v.hi < v.lo)
                return false;
        }
        let present = false;
        for (let at = 0; at < 216; at += 9) {
            const slot = substr(v.hourly, at, 9);
            if (slot == '---------')
                continue;
            const rain = substr(slot, 6, 3);
            if (!match(slot, /^[0-9]{5}[01](---|[0-9]{3})$/) || int(substr(slot, 0, 3)) > 100 ||
                !(int(substr(slot, 3, 2)) in wmo) || (rain != '---' && int(rain) > 100))
                return false;
            present = true;
        }
        return present;
    }
    if (name == 'transmission') {
        const opt = ('fid' in v ? 1 : 0) + ('fname' in v ? 1 : 0) + ('ferr' in v ? 1 : 0) + ('fack' in v ? 1 : 0);
        if (length(keys(v)) != 13 + opt || v.src != 'transmission' || type(v.avail) != 'bool'
            || !('err' in v && 'active' in v && 'queued' in v && 'down_bps' in v && 'up_bps' in v
                 && 'progress' in v && 'failed' in v && 'last_event' in v && 'last_event_ts' in v))
            return false;
        if (v.avail) {
            if (v.err != null
                || type(v.active) != 'int' || !numeric(v.active, 0, 999)
                || type(v.queued) != 'int' || !numeric(v.queued, 0, 999)
                || type(v.down_bps) != 'int' || !numeric(v.down_bps, 0, 1000000000)
                || type(v.up_bps) != 'int' || !numeric(v.up_bps, 0, 1000000000)
                || type(v.failed) != 'int' || !numeric(v.failed, 0, 999))
                return false;
            if (v.active + v.queued == 0) {
                if (v.progress != null)
                    return false;
            } else if (v.progress != null && (type(v.progress) != 'int' || !numeric(v.progress, 0, 100))) {
                return false;
            }
            if ('fid' in v && (type(v.fid) != 'int' || !numeric(v.fid, 0, 4294967295) || (v.failed == 0 && v.fid != 0)))
                return false;
            if ('fname' in v && (v.failed == 0 || !utf8_text(v.fname, 1, 48)))
                return false;
            if ('ferr' in v && (v.failed == 0 || !(v.ferr in ['local', 'tracker'])))
                return false;
            if ('fack' in v && (type(v.fack) != 'int' || !numeric(v.fack, 0, 999)))
                return false;
        } else if (opt != 0 || !(v.err in ['unavailable', 'auth_failed'])
                   || v.active != null || v.queued != null || v.down_bps != null
                   || v.up_bps != null || v.progress != null || v.failed != null) {
            return false;
        }
        if (v.last_event == null) {
            if (v.last_event_ts != null)
                return false;
        } else if (!(v.last_event in ['completed', 'failed']) || type(v.last_event_ts) != 'int'
                   || !numeric(v.last_event_ts, 1704067200, v.ts)) {
            return false;
        }
        return true;
    }
    if (name == 'nas') {
        if (length(keys(v)) != 14 || v.src != 'nas' || type(v.mounted) != 'bool' || type(v.disk_ok) != 'bool'
            || !(v.power in ['active', 'standby', 'unknown', 'unavailable'])
            || !(v.smart in ['passed', 'failed', 'unavailable', 'unknown'])
            || !('used_pct' in v && 'avail_gb' in v && 'total_gb' in v
                 && 'last_smart_ts' in v && 'last_cap_ts' in v && 'last_event' in v && 'last_event_ts' in v))
            return false;
        if (!v.mounted && v.disk_ok)
            return false;
        const any_cap = v.used_pct != null || v.avail_gb != null || v.total_gb != null;
        if (!v.mounted) {
            if (any_cap || v.last_cap_ts != null)
                return false;
        } else if (any_cap) {
            if (type(v.used_pct) != 'int' || !numeric(v.used_pct, 0, 100)
                || type(v.avail_gb) != 'int' || !numeric(v.avail_gb, 0, 1000000)
                || type(v.total_gb) != 'int' || !numeric(v.total_gb, 1, 1000000)
                || v.avail_gb > v.total_gb
                || type(v.last_cap_ts) != 'int' || !numeric(v.last_cap_ts, 1704067200, v.ts))
                return false;
        } else if (v.last_cap_ts != null) {
            return false;
        }
        if (v.last_smart_ts != null && (type(v.last_smart_ts) != 'int' || !numeric(v.last_smart_ts, 1704067200, v.ts)))
            return false;
        if (v.last_event == null) {
            if (v.last_event_ts != null)
                return false;
        } else if (!(v.last_event in ['unmounted', 'disk_mismatch', 'smart_failed', 'capacity_warn', 'capacity_crit', 'recovered'])
                   || type(v.last_event_ts) != 'int' || !numeric(v.last_event_ts, 1704067200, v.ts)) {
            return false;
        }
        return true;
    }
    if (name == 'backup') {
        if (length(keys(v)) != 13 || v.src != 'backup'
            || !(v.state in ['completed', 'failed', 'running', 'overdue', 'unknown'])
            || type(v.next_ts) != 'int' || !numeric(v.next_ts, v.ts, v.ts + 700000)
            || !('last_attempt_ts' in v && 'last_success_ts' in v && 'duration_s' in v
                 && 'r_ok' in v && 'r_total' in v && 'routers' in v && 'last_event' in v && 'last_event_ts' in v))
            return false;
        if (v.state == 'unknown') {
            if (v.last_attempt_ts != null)
                return false;
        } else if (type(v.last_attempt_ts) != 'int' || !numeric(v.last_attempt_ts, 1704067200, v.ts)) {
            return false;
        }
        if (v.last_success_ts != null && (type(v.last_success_ts) != 'int' || !numeric(v.last_success_ts, 1704067200, v.ts)))
            return false;
        if (v.state in ['running', 'unknown']) {
            if (v.duration_s != null)
                return false;
        } else if (v.duration_s != null && (type(v.duration_s) != 'int' || !numeric(v.duration_s, 0, 86400))) {
            return false;
        }
        if (!(v.r_ok == null && v.r_total == null && v.routers == null)) {
            if (type(v.r_ok) != 'int' || !numeric(v.r_ok, 0, 16)
                || type(v.r_total) != 'int' || !numeric(v.r_total, 1, 16) || v.r_ok > v.r_total
                || type(v.routers) != 'string' || length(v.routers) > 96
                || !match(v.routers, /^r[0-9]+:(ok|fail|skip|run)(,r[0-9]+:(ok|fail|skip|run))*$/))
                return false;
        }
        if (v.last_event == null) {
            if (v.last_event_ts != null)
                return false;
        } else if (!(v.last_event in ['completed', 'failed', 'overdue', 'recovered'])
                   || type(v.last_event_ts) != 'int' || !numeric(v.last_event_ts, 1704067200, v.ts)) {
            return false;
        }
        return true;
    }
    if (name == 'network') {
        return length(keys(v)) == 22 && v.src == 'net' && type(v.ttl) == 'int' && numeric(v.ttl, 60, 600)
            && (v.ts > now ? false : now - v.ts < v.ttl)
            && (v.gw in ['ok', 'down', 'maint', 'unknown'])
            && (v.inet in ['ok', 'down', 'maint', 'unknown'])
            && (v.dns in ['ok', 'down', 'maint', 'unknown'])
            && (v.ts_state in ['running', 'stopped', 'needs_login', 'unavailable', 'unknown'])
            && type(v.ts_online) == 'bool' && (v.mqtt in ['ok', 'degraded', 'unknown'])
            && (v.up_s == null || type(v.up_s) == 'int')
            && (v.ram_pct == null || (type(v.ram_pct) == 'int' && numeric(v.ram_pct, 0, 100)))
            && (v.temp_c == null || (type(v.temp_c) == 'int' && numeric(v.temp_c, 0, 150)))
            && type(v.maint) == 'bool' && type(v.restarted) == 'bool'
            && type(v.svc_down) == 'int' && numeric(v.svc_down, 0, 32);
    }
    if (name == 'routers') {
        return length(keys(v)) == 20 && v.src == 'routers' && type(v.ttl) == 'int' && numeric(v.ttl, 60, 600)
            && (v.ts > now ? false : now - v.ts < v.ttl)
            && type(v.total) == 'int' && numeric(v.total, 1, 4)
            && type(v.online) == 'int' && numeric(v.online, 0, v.total)
            && (v.r1 in ['ok', 'down', 'maint', 'unknown']) && (v.r2 in ['ok', 'down', 'maint', 'unknown'])
            && (v.r3 in ['ok', 'down', 'maint', 'unknown']) && (v.r4 in ['ok', 'down', 'maint', 'unknown'])
            && type(v.maint) == 'bool';
    }
    if (length(keys(v)) != 6 || type(v.src) != 'string' || !match(v.src, /^[a-z0-9_-]{1,24}$/))
        return false;
    if (name == 'weather')
        return numeric(v.temp_c, -40, 60) && numeric(v.rh, 0, 100) &&
            type(v.wmo) == 'int' && v.wmo in wmo;
    return numeric(v.pm25, 0, 1000) && numeric(v.pm10, 0, 1000) &&
        type(v.us_aqi) == 'int' && numeric(v.us_aqi, 0, 500);
}

function save(file, value) {
    const pending = file + '.new';
    const f = open(pending, 'w');
    if (!f)
        return;
    f.write(sprintf('%J', value));
    f.close();
    rename(pending, file);
}

function record_history(name, ts, value) {
    const fields = { indoor: ['co2', 'pm25', 'temp', 'rh', 'pm10', 'pm1'], weather: ['temp_c'], aqi: ['pm25', 'pm10'] };
    if (!(name in fields))
        return;
    const minute = int(ts / 60) * 60;
    const hour = int(minute / 3600);
    const path = directory + '/hour.' + name + '.' + (hour % 25);
    const text = readfile(path, 16384);
    let chunk = text ? json(text) : null;
    if (!chunk || chunk.hour != hour)
        chunk = { hour, points: [] };
    const tail = chunk.points[length(chunk.points) - 1];
    if (length(chunk.points) >= 60 || (tail && tail[0] >= minute))
        return;
    const point = [minute];
    for (let field in fields[name])
        push(point, value[field]);
    push(chunk.points, point);
    save(path, chunk);
}

const recent = {};

// The recorder reads retention and deletion markers once and caches day files. The
// subscription now lasts indefinitely, so rebuild it every 80 s and as soon as a deletion
// appears; otherwise deleted history would be written back.
let observer = null, built = 0, cuts = null;
function history(now) {
    const marker = readfile(CUTS_PATH, 1024);
    if (!observer || marker != cuts || now - built >= 80 || now < built) {
        let keep = null;
        try { keep = json(readfile('/etc/cgdn1-dashboard/history.json', 512)).retention_days; }
        catch (error) { /* Default retention applies. */ }
        observer = recorder(directory + '/history', retention_days(keep));
        built = now;
        cuts = marker;
    }
    return observer;
}

const input = open('/dev/stdin', 'r');
let line;
while ((line = input.read('line')) != null) {
    if (length(line) > 4096)
        continue;
    try {
        const message = json(line);
        if (type(message) != 'object' || !(message.topic in topics)
            || type(message.payload) != 'string' || length(message.payload) > 512)
            continue;
        const [name, age] = topics[message.topic];
        const file = directory + '/' + name;
        if (message.payload == '') {
            unlink(file);
            continue;
        }
        const value = json(message.payload);
        const now = time();
        if (!check(name, value, now, age) ||
            (age != null && recent[name] != null && value.ts < recent[name] && recent[name] <= now))
            continue;
        recent[name] = value.ts;
        const ts = value.ts;
        delete value.v;
        delete value.ts;
        save(file, { value, ts, received: now });
        save(directory + '/connected', true);
        record_history(name, ts, value);
        history(now)(name, age == null ? time() : ts, value);
    } catch (error) {
        // Broker payload is untrusted. Keep the last valid sample.
    }
}
unlink(directory + '/connected');
unlink(directory + '/status');
