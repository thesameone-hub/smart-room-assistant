import { open, popen, readfile, rename } from 'fs';
import { sha256 } from 'digest';

const STATUS_TOPIC = 'home/infra/nas/status';
const EVENT_TOPIC = 'home/infra/nas/event';
const NOTIFY_TOPIC = 'cgdn1/notify/push';

const STATUS_TTL = 180;
const EVENT_TTL = 300;
const DEDUP_TTL = 86400;
const MAX_PAYLOAD = 512;
const MAX_SEEN_IDS = 64;
const STATE_DIR = '/tmp/cgdn1-nas';
const STATE_FILE = STATE_DIR + '/state.json';
const SMART_PROBE_FILE = '/tmp/cgdn1-nas-smart/probe.json';

const EVENT_REASONS = {
    unmounted: 'mount_missing',
    disk_mismatch: 'identity_mismatch',
    smart_failed: 'smart_error',
    capacity_warn: 'above_warn_threshold',
    capacity_crit: 'above_crit_threshold',
    recovered: 'ok'
};

function load_json(path, limit) {
    const text = readfile(path, limit);
    if (text == null)
        return null;
    try {
        return json(text);
    } catch (e) {
        return null;
    }
}

function save_json(path, value) {
    const tmp = path + '.new';
    const f = open(tmp, 'w');
    if (!f)
        return false;
    f.write(sprintf('%J', value));
    f.close();
    rename(tmp, path);
    return true;
}

function default_state() {
    return {
        smart: 'unknown',
        last_smart_ts: null,
        used_pct: null,
        avail_gb: null,
        total_gb: null,
        last_cap_ts: null,
        last_cap_probe: 0,
        faulted: false,
        cap_level: 0,
        last_event: null,
        last_event_ts: null,
        seen_ids: {},
        last_notify_ts: {}
    };
}

function make_event_id(kind, bucket) {
    return 'nas-' + substr(kind, 0, 4) + '-' + substr(sha256(kind + ':' + bucket), 0, 16);
}

function prune_seen(state, now) {
    for (let id in keys(state.seen_ids)) {
        if (state.seen_ids[id] <= now)
            delete state.seen_ids[id];
    }
}

function admit_event_id(state, id, now) {
    prune_seen(state, now);
    if (id in state.seen_ids)
        return false;
    while (length(keys(state.seen_ids)) >= MAX_SEEN_IDS) {
        let oldest_id = null;
        let oldest_exp = null;
        for (let k in keys(state.seen_ids)) {
            if (oldest_exp == null || state.seen_ids[k] < oldest_exp) {
                oldest_id = k;
                oldest_exp = state.seen_ids[k];
            }
        }
        if (oldest_id == null)
            break;
        delete state.seen_ids[oldest_id];
    }
    state.seen_ids[id] = now + DEDUP_TTL;
    return true;
}

function can_notify(state, kind, now, cooldown) {
    const prev = state.last_notify_ts[kind];
    if (prev != null && now - prev < cooldown)
        return false;
    state.last_notify_ts[kind] = now;
    return true;
}

function emit(state, events, notifications, now, cooldown, kind, bucket, title, text, ttl) {
    const ev_id = make_event_id(kind, bucket);
    if (!admit_event_id(state, ev_id, now))
        return;
    push(events, {
        v: 1,
        ts: now,
        id: ev_id,
        src: 'nas',
        event: kind,
        count: 1,
        reason: EVENT_REASONS[kind]
    });
    state.last_event = kind;
    state.last_event_ts = now;
    if (can_notify(state, kind, now, cooldown)) {
        push(notifications, {
            v: 1,
            ts: now,
            id: ev_id,
            title,
            text,
            ttl,
            urgent: false
        });
    }
}

function resolve_mounted_disk(mount_point) {
    const text = readfile('/proc/mounts', 16384);
    if (!text)
        return null;
    for (let line in split(text, '\n')) {
        const parts = split(trim(line), /[[:space:]]+/);
        if (length(parts) >= 2 && parts[1] == mount_point) {
            const m = match(parts[0], /^\/dev\/(sd[a-z]+)[0-9]*$/);
            if (m) return m[1];
            const mn = match(parts[0], /^\/dev\/(nvme[0-9]+n[0-9]+)p[0-9]+$/);
            if (mn) return mn[1];
            const mp = match(parts[0], /^\/dev\/([A-Za-z0-9_-]+)$/);
            return mp ? mp[1] : null;
        }
    }
    return null;
}

function verify_identity(disk, expected_vendor, expected_model) {
    if (!disk || !match(disk, /^[A-Za-z0-9_-]+$/))
        return false;
    const v = readfile('/sys/block/' + disk + '/device/vendor', 256);
    const m = readfile('/sys/block/' + disk + '/device/model', 256);
    if (v == null || m == null)
        return false;
    return trim(v) == trim(expected_vendor) && trim(m) == trim(expected_model);
}

function check_df(mount_point) {
    const p = popen('df -Pk ' + mount_point + ' 2>/dev/null', 'r');
    if (!p)
        return null;
    const out = p.read(2048) ?? '';
    p.close();
    const lines = filter(map(split(out, '\n'), l => trim(l)), l => length(l) > 0);
    if (length(lines) < 2)
        return null;
    const parts = split(lines[length(lines) - 1], /[[:space:]]+/);
    if (length(parts) < 6 || parts[5] != mount_point)
        return null;
    const total_kib = int(parts[1]);
    const avail_kib = int(parts[3]);
    const pct_m = match(parts[4], /^([0-9]{1,3})%$/);
    if (!pct_m || total_kib <= 0 || avail_kib < 0)
        return null;
    const used_pct = int(pct_m[1]);
    if (used_pct < 0 || used_pct > 100)
        return null;
    let total_gb = int(total_kib / 1048576);
    if (total_gb < 1) total_gb = 1;
    if (total_gb > 1000000) total_gb = 1000000;
    let avail_gb = int(avail_kib / 1048576);
    if (avail_gb > total_gb) avail_gb = total_gb;
    return { used_pct, avail_gb, total_gb };
}

function read_smart_probe(now, smart_stale_s, mounted, disk_ok, disk) {
    if (!mounted)
        return { power: 'unavailable', smart: 'unknown', ts: null };
    if (!disk_ok)
        return { power: 'unknown', smart: 'unavailable', ts: null };
    const probe = load_json(SMART_PROBE_FILE, 2048);
    if (type(probe) != 'object' || type(probe.ts) != 'int' || now - probe.ts > smart_stale_s)
        return { power: 'unknown', smart: 'unavailable', ts: null };
    if (probe.dev != disk || !probe.disk_ok)
        return { power: 'unknown', smart: 'unavailable', ts: null };
    return {
        power: (probe.power in ['active', 'standby', 'unknown', 'unavailable']) ? probe.power : 'unknown',
        smart: (probe.smart in ['passed', 'failed', 'unavailable', 'unknown']) ? probe.smart : 'unavailable',
        ts: probe.ts
    };
}

function process_sample(state, mounted, disk_ok, probe, cap, cap_ts, now, warn_pct, crit_pct, clear_pct, cooldown) {
    if (probe.power == 'active' && (probe.smart == 'passed' || probe.smart == 'failed')) {
        state.smart = probe.smart;
        state.last_smart_ts = probe.ts ?? now;
    } else if (probe.smart == 'unavailable') {
        state.smart = 'unavailable';
    }

    if (!mounted) {
        state.used_pct = null;
        state.avail_gb = null;
        state.total_gb = null;
        state.last_cap_ts = null;
    } else if (disk_ok && probe.power == 'active' && cap) {
        state.used_pct = cap.used_pct;
        state.avail_gb = cap.avail_gb;
        state.total_gb = cap.total_gb;
        state.last_cap_ts = cap_ts ?? now;
    }

    const events = [];
    const notifications = [];
    const bucket = '' + int(now / DEDUP_TTL);

    if (!mounted) {
        state.faulted = true;
        emit(state, events, notifications, now, cooldown, 'unmounted', 'unmounted:' + bucket,
             'NAS unmounted', 'USB The configured NAS mount is unavailable.', 45);
    } else if (!disk_ok) {
        state.faulted = true;
        emit(state, events, notifications, now, cooldown, 'disk_mismatch', 'mismatch:' + bucket,
             'NAS disk mismatch', 'Mounted storage did not match expected USB drive.', 45);
    } else if (state.smart == 'failed') {
        state.faulted = true;
        emit(state, events, notifications, now, cooldown, 'smart_failed', 'smart:' + bucket,
             'NAS disk fault', 'USB NAS drive reported a SMART health failure.', 45);
    } else {
        if (state.faulted && (state.smart == 'passed' || state.smart == 'unavailable' || probe.power == 'standby')) {
            state.faulted = false;
            emit(state, events, notifications, now, cooldown, 'recovered', 'rec:' + now,
                 'NAS recovered', 'USB NAS mount and disk identity returned to normal.', 20);
        }
        if (state.used_pct != null) {
            if (state.used_pct >= crit_pct && state.cap_level < 2) {
                state.cap_level = 2;
                emit(state, events, notifications, now, cooldown, 'capacity_crit',
                     'crit:' + state.used_pct + ':' + bucket,
                     'NAS storage critical', sprintf('USB NAS storage reached %d%% capacity.', state.used_pct), 45);
            } else if (state.used_pct >= warn_pct && state.cap_level < 1) {
                state.cap_level = 1;
                emit(state, events, notifications, now, cooldown, 'capacity_warn',
                     'warn:' + state.used_pct + ':' + bucket,
                     'NAS storage high', sprintf('USB NAS storage reached %d%% capacity.', state.used_pct), 30);
            } else if (state.used_pct < clear_pct && state.cap_level > 0) {
                state.cap_level = 0;
            }
        }
    }

    const status_msg = {
        v: 1,
        ts: now,
        src: 'nas',
        mounted,
        disk_ok,
        power: probe.power,
        smart: state.smart,
        used_pct: state.used_pct,
        avail_gb: state.avail_gb,
        total_gb: state.total_gb,
        last_smart_ts: state.last_smart_ts,
        last_cap_ts: state.last_cap_ts,
        last_event: state.last_event,
        last_event_ts: state.last_event != null ? state.last_event_ts : null
    };
    return { status: status_msg, events, notifications };
}

let broker = null;
let broker_port = 1883;
let outbound_topics = {};

function mqtt_publish(topic, payload, retain, expiry) {
    if (!broker)
        return false;
    topic = outbound_topics[topic] ?? topic;
    if (type(topic) != 'string' || !match(topic, /^[A-Za-z0-9_-]+(\/[A-Za-z0-9_-]+){1,6}$/) || length(topic) > 128)
        return false;
    const wire = sprintf('%J', payload);
    if (length(wire) > MAX_PAYLOAD)
        return false;
    const rflag = retain ? '-r ' : '';
    const cmd = sprintf(
        'timeout 8 mosquitto_pub -h %s -p %d -V mqttv5 -q 1 %s-D publish message-expiry-interval %d -t %s -s >/dev/null 2>&1',
        broker, broker_port, rflag, int(expiry), topic
    );
    const p = popen(cmd, 'w');
    if (!p)
        return false;
    p.write(wire);
    return p.close() == 0;
}

function validate_cfg(cfg) {
    return type(cfg) == 'object'
        && type(cfg.mount_point) == 'string' && match(cfg.mount_point, /^\/[A-Za-z0-9_\/-]+$/)
        && type(cfg.expected_vendor) == 'string' && length(trim(cfg.expected_vendor)) > 0
        && type(cfg.expected_model) == 'string' && length(trim(cfg.expected_model)) > 0;
}

if (type(ARGV) == 'array' && ARGV[0] != '--lib') {
const mode = ARGV[0] ?? '--once';
const cfg_home = getenv('XDG_CONFIG_HOME') || '/etc/cgdn1-nas';
const cfg = load_json(cfg_home + '/nas.json', 4096);
if (type(cfg) != 'object' || cfg.enabled != true)
    exit(0);
broker = cfg.broker;
broker_port = cfg.broker_port;
outbound_topics = type(cfg.topics) == 'object' ? cfg.topics : {};
if (type(broker) != 'string' || !match(broker, /^[A-Za-z0-9][A-Za-z0-9.-]{0,127}$/) ||
    type(broker_port) != 'int' || broker_port < 1 || broker_port > 65535)
    exit(2);
if (!validate_cfg(cfg))
    exit(2);

const mount_poll = (type(cfg.mount_poll_seconds) == 'int' && cfg.mount_poll_seconds >= 15 && cfg.mount_poll_seconds <= 600) ? cfg.mount_poll_seconds : 60;
const cap_poll = (type(cfg.cap_poll_seconds) == 'int' && cfg.cap_poll_seconds >= 300 && cfg.cap_poll_seconds <= 7200) ? cfg.cap_poll_seconds : 900;
const smart_poll = (type(cfg.smart_poll_seconds) == 'int' && cfg.smart_poll_seconds >= 300 && cfg.smart_poll_seconds <= 7200) ? cfg.smart_poll_seconds : 1800;
const smart_stale = smart_poll + 600;
const warn_pct = (type(cfg.warn_pct) == 'int' && cfg.warn_pct >= 50 && cfg.warn_pct <= 98) ? cfg.warn_pct : 85;
const crit_pct = (type(cfg.crit_pct) == 'int' && cfg.crit_pct > warn_pct && cfg.crit_pct <= 99) ? cfg.crit_pct : 95;
const clear_pct = (type(cfg.clear_pct) == 'int' && cfg.clear_pct >= 50 && cfg.clear_pct < warn_pct) ? cfg.clear_pct : 80;
const cooldown = (type(cfg.notify_cooldown_seconds) == 'int' && cfg.notify_cooldown_seconds >= 0 && cfg.notify_cooldown_seconds <= 86400) ? cfg.notify_cooldown_seconds : 3600;

const state = load_json(STATE_FILE, 65536) ?? default_state();

function cycle() {
    const now = time();
    const disk = resolve_mounted_disk(cfg.mount_point);
    const mounted = disk != null;
    const disk_ok = mounted && verify_identity(disk, cfg.expected_vendor, cfg.expected_model);
    const probe = read_smart_probe(now, smart_stale, mounted, disk_ok, disk);
    let cap = null;
    let cap_ts = null;
    // CRITICAL: never call df when the disk is in standby or power state is not active.
    if (mounted && disk_ok && probe.power == 'active' && (now - (state.last_cap_probe ?? 0) >= cap_poll || state.used_pct == null)) {
        cap = check_df(cfg.mount_point);
        if (cap) {
            state.last_cap_probe = now;
            cap_ts = now;
        }
    }
    const result = process_sample(state, mounted, disk_ok, probe, cap, cap_ts, now, warn_pct, crit_pct, clear_pct, cooldown);
    save_json(STATE_FILE, state);
    let ok = mqtt_publish(STATUS_TOPIC, result.status, true, STATUS_TTL);
    for (let ev in result.events)
        ok = mqtt_publish(EVENT_TOPIC, ev, false, EVENT_TTL) && ok;
    for (let note in result.notifications)
        ok = mqtt_publish(NOTIFY_TOPIC, note, false, note.ttl) && ok;
    return ok && mounted && disk_ok && result.status.smart != 'failed';
}

if (mode == '--once') {
    exit(cycle() ? 0 : 1);
} else if (mode == '--service') {
    // Give isolated smart_probe up to 3s on startup to write initial probe.json if enabled.
    for (let wait = 0; wait < 3 && readfile(SMART_PROBE_FILE, 64) == null; wait++)
        sleep(1000);
    while (true) {
        cycle();
        sleep(mount_poll * 1000);
    }
} else {
    exit(2);
}
}
