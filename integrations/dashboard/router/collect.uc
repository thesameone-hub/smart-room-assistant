import { open, readfile, rename, unlink } from 'fs';

const directory = ARGV[0];
const topics = {
    'cgdn1/status': ['status', null],
    'cgdn1/telemetry/summary': ['indoor', 180],
    'home/outdoor/weather': ['weather', 7200],
    'home/outdoor/aqi': ['aqi', 7200],
    'home/outdoor/forecast': ['forecast', 7200],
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

function check(name, v, now, age) {
    if (type(v) != 'object' || type(v.v) != 'int' || v.v != 1)
        return false;
    if (name == 'status')
        return length(keys(v)) == 4 && 'ts' in v && v.ts == null &&
            (v.state == 'online' || v.state == 'offline') &&
            type(v.fw) == 'string' && match(v.fw, /^[0-9]+\.[0-9]+\.[0-9]+([+-][a-zA-Z0-9.-]+)?$/);
    if (type(v.ts) != 'int' || v.ts < 1704067200 || v.ts > now || now - v.ts >= age)
        return false;
    if (name == 'indoor') {
        const klen = length(keys(v));
        if (klen != 8 && klen != 13) return false;
        if (!('temp' in v && 'rh' in v && 'co2' in v && 'pm25' in v && 'heap' in v && 'sev' in v)) return false;
        if (klen == 13 && !('pm1' in v && 'pm10' in v && 'snoozed' in v && 'act' in v && 'rsn' in v)) return false;
        return (v.co2 == null || numeric(v.co2, 0, 40000)) &&
            (v.pm25 == null || numeric(v.pm25, 0, 1000)) &&
            (v.temp == null || numeric(v.temp, -40, 85)) &&
            (v.rh == null || numeric(v.rh, 0, 100)) &&
            (!('pm1' in v) || v.pm1 == null || numeric(v.pm1, 0, 1000)) &&
            (!('pm10' in v) || v.pm10 == null || numeric(v.pm10, 0, 1000)) &&
            type(v.heap) == 'int' && numeric(v.heap, 0, 4194304) &&
            v.sev in ['WAIT', 'OK', 'MOD', 'HIGH', 'ALERT'];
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
        if (length(keys(v)) != 13 || v.src != 'transmission' || type(v.avail) != 'bool'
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
        } else if (!(v.err in ['unavailable', 'auth_failed'])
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
    const fields = { indoor: ['co2', 'pm25', 'temp', 'rh'], weather: ['temp_c'], aqi: ['pm25', 'pm10'] };
    if (!(name in fields))
        return;
    const minute = int(ts / 60) * 60;
    const hour = int(minute / 3600);
    const path = directory + '/hour.' + name + '.' + (hour % 25);
    const text = readfile(path, 8192);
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
            (age != null && recent[name] != null && value.ts < recent[name]))
            continue;
        recent[name] = value.ts;
        const ts = value.ts;
        delete value.v;
        delete value.ts;
        save(file, { value, ts, received: now });
        save(directory + '/connected', true);
        record_history(name, ts, value);
    } catch (error) {
        // Broker payload is untrusted. Keep the last valid sample.
    }
}
unlink(directory + '/connected');
unlink(directory + '/status');
