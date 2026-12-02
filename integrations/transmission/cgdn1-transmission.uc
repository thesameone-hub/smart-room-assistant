import { open, popen, readfile, rename, unlink } from 'fs';
import { sha256 } from 'digest';

const STATUS_TOPIC = 'home/infra/transmission/status';
const EVENT_TOPIC = 'home/infra/transmission/event';
const NOTIFY_TOPIC = 'cgdn1/notify/push';

const STATUS_TTL = 180;
const EVENT_TTL = 300;
const DEDUP_TTL = 86400;
const MAX_PAYLOAD = 512;
const RPC_RESPONSE_LIMIT = 262144;
const MAX_TORRENTS = 256;
const MAX_SEEN_IDS = 64;
const STATE_DIR = '/tmp/cgdn1-transmission';
const STATE_FILE = STATE_DIR + '/state.json';

function clamp_int(v, low, high) {
    if (type(v) != 'int' && type(v) != 'double')
        return low;
    const n = int(v);
    if (n < low) return low;
    if (n > high) return high;
    return n;
}

function torrent_key(item) {
    const basis = (type(item.hashString) == 'string' && length(item.hashString) > 0)
        ? item.hashString
        : ('id:' + (item.id ?? ''));
    return substr(sha256(basis), 0, 16);
}

function make_event_id(prefix, markers) {
    const sorted = sort([...markers]);
    return prefix + '-' + substr(sha256(join(',', sorted)), 0, 16);
}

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
        initialized: false,
        session_id: null,
        torrents: {},
        seen_ids: {},
        last_notify_ts: {},
        last_event: null,
        last_event_ts: null
    };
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

function unavailable_status(state, now, err) {
    return {
        v: 1,
        ts: now,
        src: 'transmission',
        avail: false,
        err: err || 'unavailable',
        active: null,
        queued: null,
        down_bps: null,
        up_bps: null,
        progress: null,
        failed: null,
        last_event: state.last_event,
        last_event_ts: state.last_event != null ? state.last_event_ts : null
    };
}

function process_rpc(state, rpc, now, cooldown) {
    if (type(rpc) != 'object' || rpc.result != 'success' ||
        type(rpc.arguments) != 'object' || type(rpc.arguments.torrents) != 'array')
        return null;

    let active = 0, queued = 0, failed = 0, down_bps = 0, up_bps = 0;
    let total_size = 0, total_done = 0, pct_sum = 0.0, active_or_queued = 0;
    const next_torrents = {};
    const done_markers = [];
    const fail_markers = [];
    const fail_codes = {};

    for (let item in rpc.arguments.torrents) {
        if (type(item) != 'object' || type(item.status) != 'int' || item.status < 0 || item.status > 6)
            return null;
        const tid = torrent_key(item);
        const st = item.status;
        const err = (type(item.error) == 'int' && item.error > 0) ? item.error : 0;
        const r_down = clamp_int(item.rateDownload ?? 0, 0, 1000000000);
        const r_up = clamp_int(item.rateUpload ?? 0, 0, 1000000000);
        const sz = clamp_int(item.sizeWhenDone ?? 0, 0, 10000000000000);
        let left = clamp_int(item.leftUntilDone ?? 0, 0, 10000000000000);
        if (sz > 0 && left > sz)
            left = sz;
        const pct = ((type(item.percentDone) == 'int' || type(item.percentDone) == 'double')
            && item.percentDone >= 0 && item.percentDone <= 1) ? item.percentDone : 0.0;
        const done_date = clamp_int(item.doneDate ?? 0, 0, 4102444800);
        const is_finished = item.isFinished == true;

        down_bps = down_bps + r_down;
        if (down_bps > 1000000000) down_bps = 1000000000;
        up_bps = up_bps + r_up;
        if (up_bps > 1000000000) up_bps = 1000000000;

        if (st == 4 && active < 999) active++;
        else if (st == 3 && queued < 999) queued++;
        if (st == 3 || st == 4) {
            active_or_queued++;
            if (sz > 0) {
                total_size += sz;
                total_done += (sz - left);
            }
            pct_sum += pct;
        }
        if (err >= 2 && failed < 999) failed++;

        const is_complete = left == 0 && (pct >= 1.0 || is_finished || st == 0 || st == 5 || st == 6);
        if (state.initialized) {
            const prev = state.torrents[tid];
            if (prev) {
                const was_incomplete = prev.left > 0 || prev.status == 3 || prev.status == 4;
                if ((was_incomplete && is_complete) || (done_date > 0 && done_date > prev.done_date))
                    push(done_markers, tid + ':' + done_date);
            }
            if (err >= 2 && (!prev || prev.error < 2 || err != prev.error)) {
                push(fail_markers, tid + ':' + err);
                fail_codes[err] = true;
            }
        }

        if (length(keys(next_torrents)) < MAX_TORRENTS)
            next_torrents[tid] = { status: st, left, done_date, error: err };
    }

    state.torrents = next_torrents;
    state.initialized = true;

    let progress = null;
    if (active_or_queued > 0) {
        if (total_size > 0)
            progress = clamp_int(int((total_done * 100) / total_size), 0, 100);
        else
            progress = clamp_int(int((pct_sum / active_or_queued) * 100), 0, 100);
    }

    const events = [];
    const notifications = [];

    if (length(done_markers) > 0) {
        const ev_id = make_event_id('tx-done', done_markers);
        if (admit_event_id(state, ev_id, now)) {
            const count = length(done_markers) > 999 ? 999 : length(done_markers);
            push(events, {
                v: 1, ts: now, id: ev_id, src: 'transmission',
                event: 'completed', count, reason: 'ok'
            });
            state.last_event = 'completed';
            state.last_event_ts = now;
            if (can_notify(state, 'completed', now, cooldown)) {
                push(notifications, {
                    v: 1, ts: now, id: ev_id,
                    title: 'Download complete',
                    text: sprintf('Transmission finished %d download(s).', count),
                    ttl: 20, urgent: false
                });
            }
        }
    }

    if (length(fail_markers) > 0) {
        const ev_id = make_event_id('tx-fail', fail_markers);
        if (admit_event_id(state, ev_id, now)) {
            const count = length(fail_markers) > 999 ? 999 : length(fail_markers);
            const reason = ('3' in fail_codes || 3 in fail_codes) ? 'local_error' : 'tracker_error';
            const label = reason == 'local_error' ? 'local error' : 'tracker error';
            push(events, {
                v: 1, ts: now, id: ev_id, src: 'transmission',
                event: 'failed', count, reason
            });
            state.last_event = 'failed';
            state.last_event_ts = now;
            if (can_notify(state, 'failed', now, cooldown)) {
                push(notifications, {
                    v: 1, ts: now, id: ev_id,
                    title: 'Download failed',
                    text: sprintf('Transmission reported %d download error(s) (%s).', count, label),
                    ttl: 30, urgent: false
                });
            }
        }
    }

    const status_msg = {
        v: 1,
        ts: now,
        src: 'transmission',
        avail: true,
        err: null,
        active,
        queued,
        down_bps,
        up_bps,
        progress,
        failed,
        last_event: state.last_event,
        last_event_ts: state.last_event != null ? state.last_event_ts : null
    };
    return { status: status_msg, events, notifications };
}

function rpc_http_once(cfg, sid) {
    const auth = b64enc(cfg.rpc_username + ':' + cfg.rpc_password);
    const body = '{"method":"torrent-get","arguments":{"fields":["id","hashString","status","percentDone","rateDownload","rateUpload","error","leftUntilDone","sizeWhenDone","doneDate","isFinished"]}}';
    let req = 'POST ' + cfg.rpc_path + ' HTTP/1.0\r\n';
    req += 'Host: 127.0.0.1:' + cfg.rpc_port + '\r\n';
    req += 'Authorization: Basic ' + auth + '\r\n';
    req += 'Content-Type: application/json\r\n';
    req += 'Content-Length: ' + length(body) + '\r\n';
    if (sid)
        req += 'X-Transmission-Session-Id: ' + sid + '\r\n';
    req += 'Connection: close\r\n\r\n' + body;

    const req_path = STATE_DIR + '/rpc.req';
    const f = open(req_path, 'w');
    if (!f)
        return null;
    f.write(req);
    f.close();

    const p = popen('timeout 5 nc 127.0.0.1 ' + int(cfg.rpc_port) + ' < ' + req_path + ' 2>/dev/null', 'r');
    let raw = '';
    if (p) {
        raw = p.read(RPC_RESPONSE_LIMIT + 1) ?? '';
        p.close();
    }
    unlink(req_path);
    if (length(raw) == 0 || length(raw) > RPC_RESPONSE_LIMIT)
        return null;

    let sep = index(raw, '\r\n\r\n');
    let sep_len = 4;
    if (sep < 0) {
        sep = index(raw, '\n\n');
        sep_len = 2;
    }
    if (sep < 0)
        return null;

    const head = substr(raw, 0, sep);
    const resp_body = substr(raw, sep + sep_len);
    const status_match = match(head, /^HTTP\/1\.[01] ([0-9]{3})/);
    if (!status_match)
        return null;
    const code = int(status_match[1]);
    let next_sid = null;
    const sid_match = match(head, /\n[Xx]-[Tt]ransmission-[Ss]ession-[Ii][Dd]:[[:space:]]*([A-Za-z0-9]+)/);
    if (sid_match)
        next_sid = sid_match[1];
    return { code, sid: next_sid, body: resp_body };
}

function fetch_rpc(cfg, state) {
    for (let attempt = 0; attempt < 2; attempt++) {
        let res = rpc_http_once(cfg, state.session_id);
        if (res && res.code == 409 && res.sid && match(res.sid, /^[A-Za-z0-9]+$/)) {
            state.session_id = res.sid;
            res = rpc_http_once(cfg, state.session_id);
        }
        if (res && (res.code == 401 || res.code == 403))
            return { ok: false, err: 'auth_failed' };
        if (res && res.code == 200) {
            try {
                return { ok: true, data: json(res.body) };
            } catch (e) {
                // retry once below
            }
        }
        if (attempt == 0)
            sleep(2000);
    }
    return { ok: false, err: 'unavailable' };
}

function mqtt_publish(topic, payload, retain, expiry) {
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
    const rc = p.close();
    return rc == 0;
}

function validate_cfg(cfg) {
    if (type(cfg) != 'object' || cfg.rpc_host != '127.0.0.1' ||
        type(cfg.rpc_port) != 'int' || cfg.rpc_port < 1 || cfg.rpc_port > 65535 ||
        type(cfg.rpc_path) != 'string' || !match(cfg.rpc_path, /^\/[A-Za-z0-9_\/-]{1,63}$/) ||
        type(cfg.rpc_username) != 'string' || length(cfg.rpc_username) == 0 ||
        type(cfg.rpc_password) != 'string' || length(cfg.rpc_password) == 0)
        return false;
    return true;
}

const mode = ARGV[0] ?? '--once';
if (mode == '--fixture') {
    const rpc_path = ARGV[1];
    const state_path = ARGV[2];
    const now = int(ARGV[3] ?? time());
    const cooldown = int(ARGV[4] ?? 60);
    const rpc = load_json(rpc_path, RPC_RESPONSE_LIMIT);
    const state = load_json(state_path, 65536) ?? default_state();
    const out = rpc ? process_rpc(state, rpc, now, cooldown) : null;
    const result = out ?? { status: unavailable_status(state, now, 'unavailable'), events: [], notifications: [] };
    save_json(state_path, state);
    print(sprintf('%J\n', result));
    exit(0);
}

const cfg_home = getenv('XDG_CONFIG_HOME') || '/etc/cgdn1-transmission';
const cfg = load_json(cfg_home + '/rpc.json', 4096);
if (type(cfg) != 'object' || cfg.enabled != true)
    exit(0);
const broker = cfg.broker;
const broker_port = cfg.broker_port;
const outbound_topics = type(cfg.topics) == 'object' ? cfg.topics : {};
if (type(broker) != 'string' || !match(broker, /^[A-Za-z0-9][A-Za-z0-9.-]{0,127}$/) ||
    type(broker_port) != 'int' || broker_port < 1 || broker_port > 65535)
    exit(2);
if (!validate_cfg(cfg))
    exit(2);
const poll_seconds = (type(cfg.poll_seconds) == 'int' && cfg.poll_seconds >= 15 && cfg.poll_seconds <= 300) ? cfg.poll_seconds : 60;
const cooldown = (type(cfg.notify_cooldown_seconds) == 'int' && cfg.notify_cooldown_seconds >= 0 && cfg.notify_cooldown_seconds <= 3600) ? cfg.notify_cooldown_seconds : 60;

const state = load_json(STATE_FILE, 65536) ?? default_state();

function cycle() {
    const now = time();
    const rpc = fetch_rpc(cfg, state);
    const out = (rpc && rpc.ok) ? process_rpc(state, rpc.data, now, cooldown) : null;
    const err = (rpc && !rpc.ok) ? rpc.err : 'unavailable';
    const result = out ?? { status: unavailable_status(state, now, err), events: [], notifications: [] };
    save_json(STATE_FILE, state);
    let ok = mqtt_publish(STATUS_TOPIC, result.status, true, STATUS_TTL);
    for (let ev in result.events)
        ok = mqtt_publish(EVENT_TOPIC, ev, false, EVENT_TTL) && ok;
    for (let note in result.notifications)
        ok = mqtt_publish(NOTIFY_TOPIC, note, false, note.ttl) && ok;
    return ok && result.status.avail;
}

if (mode == '--once') {
    exit(cycle() ? 0 : 1);
} else if (mode == '--service') {
    while (true) {
        cycle();
        sleep(poll_seconds * 1000);
    }
} else {
    exit(2);
}
