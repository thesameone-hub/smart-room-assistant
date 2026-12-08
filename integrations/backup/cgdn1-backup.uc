import { open, popen, readfile, rename } from 'fs';
import { sha256 } from 'digest';

const STATUS_TOPIC = 'home/infra/backup/status';
const EVENT_TOPIC = 'home/infra/backup/event';
const NOTIFY_TOPIC = 'cgdn1/notify/push';

const STATUS_TTL = 7200;
const EVENT_TTL = 300;
const DEDUP_TTL = 86400;
const MAX_PAYLOAD = 512;
const MIN_EPOCH = 1704067200;
const RUNNING_STALE_S = 1800;
const MAX_SEEN_IDS = 64;
const STATE_DIR = '/tmp/cgdn1-backup-mon';
const STATE_FILE = STATE_DIR + '/state.json';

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
        faulted: false,
        last_event: null,
        last_event_ts: null,
        seen_ids: {},
        last_notify_ts: {}
    };
}

function prev_next_schedule(now, dow, hour, minute, tz_offset_s) {
    const local_now = now + tz_offset_s;
    const day_num = int(local_now / 86400);
    const cur_dow = (day_num + 4) % 7;
    const days_back = (cur_dow - dow + 7) % 7;
    let cand_local = (day_num - days_back) * 86400 + hour * 3600 + minute * 60;
    if (cand_local > local_now)
        cand_local -= 604800;
    const prev_utc = cand_local - tz_offset_s;
    return [prev_utc, prev_utc + 604800];
}

function make_event_id(kind, marker) {
    return 'bkp-' + substr(kind, 0, 4) + '-' + substr(sha256(kind + ':' + marker), 0, 16);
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

function emit(state, events, notifications, now, cooldown, kind, marker, count, reason, title, text, ttl) {
    const ev_id = make_event_id(kind, marker);
    if (!admit_event_id(state, ev_id, now))
        return;
    push(events, {
        v: 1, ts: now, id: ev_id, src: 'backup',
        event: kind, count, reason
    });
    state.last_event = kind;
    state.last_event_ts = now;
    if (title && text && can_notify(state, kind, now, cooldown)) {
        push(notifications, {
            v: 1, ts: now, id: ev_id,
            title, text, ttl, urgent: false
        });
    }
}

function valid_routers_str(s) {
    return type(s) == 'string' && length(s) <= 96
        && match(s, /^r[0-9]+:(ok|fail|skip|run)(,r[0-9]+:(ok|fail|skip|run))*$/);
}

function evaluate(state, run_marker, last_run, now, cfg) {
    const [prev_slot, next_slot] = prev_next_schedule(
        now, cfg.schedule_dow, cfg.schedule_hour, cfg.schedule_minute, cfg.tz_offset_s
    );
    const running = type(run_marker) == 'object'
        && run_marker.state == 'running'
        && type(run_marker.started_ts) == 'int'
        && run_marker.started_ts >= MIN_EPOCH && run_marker.started_ts <= now
        && (now - run_marker.started_ts) < RUNNING_STALE_S;

    const valid_last = type(last_run) == 'object'
        && (last_run.state in ['completed', 'failed'])
        && type(last_run.started_ts) == 'int' && last_run.started_ts >= MIN_EPOCH && last_run.started_ts <= now
        && type(last_run.finished_ts) == 'int' && last_run.finished_ts >= last_run.started_ts && last_run.finished_ts <= now
        && type(last_run.duration_s) == 'int' && last_run.duration_s >= 0 && last_run.duration_s <= 86400
        && type(last_run.r_ok) == 'int' && type(last_run.r_total) == 'int'
        && last_run.r_ok >= 0 && last_run.r_total >= 1 && last_run.r_total <= 16 && last_run.r_ok <= last_run.r_total
        && valid_routers_str(last_run.routers);

    let last_attempt_ts = null, last_success_ts = null, duration_s = null;
    let r_ok = null, r_total = null, routers = null;
    const events = [];
    const notifications = [];

    if (valid_last) {
        last_attempt_ts = last_run.started_ts;
        if (type(last_run.last_success_ts) == 'int' && last_run.last_success_ts >= MIN_EPOCH && last_run.last_success_ts <= now)
            last_success_ts = last_run.last_success_ts;
        else if (last_run.state == 'completed')
            last_success_ts = last_run.finished_ts;
        r_ok = last_run.r_ok;
        r_total = last_run.r_total;
        routers = last_run.routers;
    }

    let bstate;
    if (running) {
        bstate = 'running';
        last_attempt_ts = run_marker.started_ts;
        if (type(run_marker.r_ok) == 'int' && type(run_marker.r_total) == 'int' && valid_routers_str(run_marker.routers)) {
            r_ok = run_marker.r_ok;
            r_total = run_marker.r_total;
            routers = run_marker.routers;
        }
    } else if (!valid_last) {
        bstate = 'unknown';
    } else {
        duration_s = last_run.duration_s;
        if (now > prev_slot + cfg.grace_seconds && last_attempt_ts < prev_slot) {
            bstate = 'overdue';
            state.faulted = true;
            emit(state, events, notifications, now, cfg.notify_cooldown_seconds, 'overdue',
                 'overdue:' + prev_slot, 1, 'schedule_missed',
                 'Router backup overdue', 'Weekly router backup missed its scheduled run.', 30);
        } else if (last_run.state == 'failed') {
            bstate = 'failed';
            state.faulted = true;
            const failed_cnt = (r_total - r_ok) > 0 ? (r_total - r_ok) : 1;
            const reason = (last_run.reason in ['ok', 'router_failed', 'mount_unavailable', 'schedule_missed'])
                ? last_run.reason : 'router_failed';
            emit(state, events, notifications, now, cfg.notify_cooldown_seconds, 'failed',
                 'fail:' + last_attempt_ts + ':' + last_run.finished_ts, failed_cnt, reason,
                 'Router backup failed', sprintf('Weekly backup failed (%d/%d routers ok).', r_ok, r_total), 30);
        } else {
            bstate = 'completed';
            if (state.faulted) {
                state.faulted = false;
                emit(state, events, notifications, now, cfg.notify_cooldown_seconds, 'recovered',
                     'rec:' + last_run.finished_ts, r_total, 'ok',
                     'Router backup ok', sprintf('Backup completed (%d/%d routers).', r_ok, r_total), 20);
            } else {
                const title = cfg.notify_on_success ? 'Router backup ok' : null;
                const text = cfg.notify_on_success ? sprintf('Backup completed (%d/%d routers).', r_ok, r_total) : null;
                emit(state, events, notifications, now, cfg.notify_cooldown_seconds, 'completed',
                     'ok:' + last_run.finished_ts, r_total, 'ok', title, text, 20);
            }
        }
    }

    const status_msg = {
        v: 1,
        ts: now,
        src: 'backup',
        state: bstate,
        last_attempt_ts,
        last_success_ts,
        duration_s,
        next_ts: next_slot,
        r_ok,
        r_total,
        routers,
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

if (type(ARGV) == 'array' && ARGV[0] != '--lib') {
const mode = ARGV[0] ?? '--once';
const cfg_home = getenv('XDG_CONFIG_HOME') || '/etc/cgdn1-backup';
const raw_cfg = load_json(cfg_home + '/backup.json', 4096) ?? {};
if (type(raw_cfg) != 'object' || raw_cfg.enabled != true)
    exit(0);
broker = raw_cfg.broker;
broker_port = raw_cfg.broker_port;
outbound_topics = type(raw_cfg.topics) == 'object' ? raw_cfg.topics : {};
if (type(broker) != 'string' || !match(broker, /^[A-Za-z0-9][A-Za-z0-9.-]{0,127}$/) ||
    type(broker_port) != 'int' || broker_port < 1 || broker_port > 65535)
    exit(2);
if (type(raw_cfg.run_marker_path) != 'string' || !match(raw_cfg.run_marker_path, /^\//) ||
    type(raw_cfg.last_run_marker_path) != 'string' || !match(raw_cfg.last_run_marker_path, /^\//) ||
    type(raw_cfg.schedule_dow) != 'int' || raw_cfg.schedule_dow < 0 || raw_cfg.schedule_dow > 6 ||
    type(raw_cfg.schedule_hour) != 'int' || raw_cfg.schedule_hour < 0 || raw_cfg.schedule_hour > 23 ||
    type(raw_cfg.schedule_minute) != 'int' || raw_cfg.schedule_minute < 0 || raw_cfg.schedule_minute > 59)
    exit(2);

const cfg = {
    run_marker_path: raw_cfg.run_marker_path,
    last_run_marker_path: raw_cfg.last_run_marker_path,
    schedule_dow: raw_cfg.schedule_dow,
    schedule_hour: raw_cfg.schedule_hour,
    schedule_minute: raw_cfg.schedule_minute,
    tz_offset_s: type(raw_cfg.tz_offset_s) == 'int' ? raw_cfg.tz_offset_s : 0,
    grace_seconds: type(raw_cfg.grace_seconds) == 'int' ? raw_cfg.grace_seconds : 7200,
    poll_seconds: (type(raw_cfg.poll_seconds) == 'int' && raw_cfg.poll_seconds >= 300 && raw_cfg.poll_seconds <= 7200) ? raw_cfg.poll_seconds : 3600,
    notify_on_success: raw_cfg.notify_on_success == true,
    notify_cooldown_seconds: type(raw_cfg.notify_cooldown_seconds) == 'int' ? raw_cfg.notify_cooldown_seconds : 3600
};

const state = load_json(STATE_FILE, 65536) ?? default_state();

function cycle() {
    const now = time();
    const run_marker = load_json(cfg.run_marker_path, 4096);
    const last_run = load_json(cfg.last_run_marker_path, 4096);
    const res = evaluate(state, run_marker, last_run, now, cfg);
    save_json(STATE_FILE, state);
    let ok = mqtt_publish(STATUS_TOPIC, res.status, true, STATUS_TTL);
    for (let ev in res.events)
        ok = mqtt_publish(EVENT_TOPIC, ev, false, EVENT_TTL) && ok;
    for (let note in res.notifications)
        ok = mqtt_publish(NOTIFY_TOPIC, note, false, note.ttl) && ok;
    return ok;
}

if (mode == '--once') {
    exit(cycle() ? 0 : 1);
} else if (mode == '--service') {
    while (true) {
        cycle();
        sleep(cfg.poll_seconds * 1000);
    }
} else {
    exit(2);
}
}
