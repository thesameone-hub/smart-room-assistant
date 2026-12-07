// Transmission failure details and persistent per-item acknowledgements.
// Never calls Transmission RPC or modifies torrents; writes /etc/cgdn1-dashboard-state only on explicit user POST.
import { open, readfile, writefile, rename, chmod } from 'fs';

const DEFAULT_VIEW = '/tmp/cgdn1-transmission-view/failed.json';
const DEFAULT_ACKS = '/etc/cgdn1-dashboard-state/transmission-acks.json';
const DEFAULT_CONTROL = '/tmp/cgdn1-dashboard-control';
const VIEW_TTL = 180;
const MAX_VIEW_BYTES = 32768;
const MAX_ACKS_BYTES = 16384;
const MAX_ACKS = 64;
const RATE_LIMIT_S = 2;
const JSON_MIME = 'application/json; charset=utf-8';
const reply = (status, data) => [status, JSON_MIME, sprintf('%J', data)];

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

export function load_acks(path) {
    const doc = load_json(path, MAX_ACKS_BYTES);
    const out = {};
    if (type(doc) != 'object' || doc.v != 1 || type(doc.acks) != 'object')
        return out;
    for (let k in keys(doc.acks)) {
        if (!match(k, /^[0-9a-f]{16}:[23]$/))
            continue;
        const entry = doc.acks[k];
        if (type(entry) == 'object' && type(entry.ts) == 'int' && entry.ts > 0)
            out[k] = entry.ts;
    }
    return out;
}

function save_acks(path, acks) {
    const packed = {};
    for (let k in sort(keys(acks)))
        packed[k] = { ts: acks[k] };
    const body = sprintf('%J', { v: 1, acks: packed });
    const tmp = path + '.new';
    return writefile(tmp, body) == length(body) && chmod(tmp, 420) && rename(tmp, path);
}

function valid_web_port(v) {
    return (type(v) == 'int' && v >= 1 && v <= 65535) ? v : 9091;
}

export function failures_view(opts) {
    const view_path = opts?.view_path || DEFAULT_VIEW;
    const acks_path = opts?.acks_path || DEFAULT_ACKS;
    const control_dir = opts?.control_dir || DEFAULT_CONTROL;
    const now = type(opts?.now) == 'int' ? opts.now : time();
    const ack_enabled = readfile(control_dir + '/enabled', 2) == '1\n';

    const doc = load_json(view_path, MAX_VIEW_BYTES);
    if (type(doc) != 'object' || doc.v != 1 || type(doc.ts) != 'int' || type(doc.avail) != 'bool' || type(doc.items) != 'array') {
        return {
            state: 'missing', avail: false, err: null, web_port: 9091,
            total_failed: 0, unacked_failed: 0, acked_failed: 0,
            truncated: false, ack_enabled, items: []
        };
    }
    const web_port = valid_web_port(doc.web_port);
    if (doc.ts > now || now - doc.ts >= VIEW_TTL) {
        return {
            state: 'stale', ts: doc.ts, avail: false, err: null, web_port,
            total_failed: 0, unacked_failed: 0, acked_failed: 0,
            truncated: false, ack_enabled, items: []
        };
    }
    if (!doc.avail) {
        return {
            state: 'fresh', ts: doc.ts, avail: false,
            err: type(doc.err) == 'string' ? doc.err : 'unavailable', web_port,
            total_failed: 0, unacked_failed: 0, acked_failed: 0,
            truncated: false, ack_enabled, items: []
        };
    }

    const acks = load_acks(acks_path);
    const items = [];
    let unacked_failed = 0, acked_failed = 0;
    for (let it in doc.items) {
        if (type(it) != 'object' || type(it.ack_key) != 'string' || !match(it.ack_key, /^[0-9a-f]{16}:[23]$/))
            continue;
        const det = (type(it.detected_ts) == 'int' && it.detected_ts > 0) ? it.detected_ts : null;
        const ack_ts = (type(acks[it.ack_key]) == 'int' && acks[it.ack_key] > 0) ? acks[it.ack_key] : null;
        const is_acked = ack_ts != null && (det == null || det <= ack_ts);
        if (is_acked) acked_failed++;
        else unacked_failed++;
        push(items, {
            tid: type(it.tid) == 'string' ? it.tid : substr(it.ack_key, 0, 16),
            ack_key: it.ack_key,
            name: type(it.name) == 'string' ? it.name : '',
            short_name: type(it.short_name) == 'string' ? it.short_name : '',
            error_code: it.error_code == 3 ? 3 : 2,
            error_kind: it.error_code == 3 ? 'local_error' : 'tracker_error',
            error_msg: type(it.error_msg) == 'string' ? it.error_msg : '',
            status: type(it.status) == 'int' ? it.status : 0,
            progress: type(it.progress) == 'int' ? it.progress : 0,
            detected_ts: det,
            activity_ts: (type(it.activity_ts) == 'int' && it.activity_ts > 0) ? it.activity_ts : null,
            acked: is_acked,
            acked_ts: is_acked ? ack_ts : null
        });
    }
    sort(items, (a, b) => {
        if (a.acked != b.acked) return a.acked ? 1 : -1;
        if (a.error_code != b.error_code) return b.error_code - a.error_code;
        const ta = a.detected_ts ?? a.activity_ts ?? 0;
        const tb = b.detected_ts ?? b.activity_ts ?? 0;
        if (ta != tb) return tb - ta;
        return a.tid < b.tid ? -1 : (a.tid > b.tid ? 1 : 0);
    });
    const extra_unacked = type(doc.total_failed) == 'int' && doc.total_failed > length(items)
        ? (doc.total_failed - length(items)) : 0;
    return {
        state: 'fresh', ts: doc.ts, avail: true, err: null, web_port,
        total_failed: unacked_failed + acked_failed + extra_unacked,
        unacked_failed, acked_failed,
        truncated: doc.truncated == true || extra_unacked > 0,
        ack_enabled, items
    };
}

function evict_oldest(acks, active_keys) {
    while (length(keys(acks)) >= MAX_ACKS) {
        let drop = null, drop_ts = null, drop_active = true;
        for (let k in keys(acks)) {
            const is_active = k in active_keys;
            const ts = acks[k];
            if (drop == null || (!is_active && drop_active) || (is_active == drop_active && ts < drop_ts)) {
                drop = k;
                drop_ts = ts;
                drop_active = is_active;
            }
        }
        if (drop == null)
            break;
        delete acks[drop];
    }
}

export function transmission_response(method, path, origin, opts) {
    const view_path = opts?.view_path || DEFAULT_VIEW;
    const acks_path = opts?.acks_path || DEFAULT_ACKS;
    const control_dir = opts?.control_dir || DEFAULT_CONTROL;
    const now = type(opts?.now) == 'int' ? opts.now : time();

    if (path == '/api/v1/transmission/failures') {
        if (method != 'GET' && method != 'HEAD')
            return reply('405 Method Not Allowed', { error: 'method' });
        return reply('200 OK', failures_view({ view_path, acks_path, control_dir, now }));
    }
    if (path != '/api/v1/transmission/ack')
        return reply('404 Not Found', { error: 'not found' });
    if (method != 'POST')
        return reply('405 Method Not Allowed', { error: 'method' });
    if (readfile(control_dir + '/enabled', 2) != '1\n')
        return reply('405 Method Not Allowed', { error: 'disabled' });
    const csrf = readfile(control_dir + '/csrf', 33);
    if (type(csrf) != 'string' || !match(csrf, /^[0-9a-f]{32}$/))
        return reply('503 Service Unavailable', { error: 'unavailable' });
    if (getenv('HTTP_ORIGIN') != origin)
        return reply('403 Forbidden', { error: 'origin' });
    const len = getenv('CONTENT_LENGTH') || '';
    if (getenv('HTTP_TRANSFER_ENCODING') || !match(len, /^[0-9]{1,3}$/) || int(len) < 2 || int(len) > 256)
        return reply('413 Payload Too Large', { error: 'size' });
    if (getenv('CONTENT_TYPE') != 'application/json')
        return reply('415 Unsupported Media Type', { error: 'type' });
    const raw = readfile('/dev/stdin', int(len));
    if (type(raw) != 'string' || length(raw) != int(len))
        return reply('400 Bad Request', { error: 'body' });
    let body;
    try { body = json(raw); } catch (e) { return reply('400 Bad Request', { error: 'json' }); }
    if (type(body) != 'object' || body.csrf !== csrf)
        return reply('403 Forbidden', { error: 'token' });
    if (length(keys(body)) != 3 || !(body.op in ['ack', 'unack']) ||
        type(body.key) != 'string' || !match(body.key, /^[0-9a-f]{16}:[23]$/))
        return reply('400 Bad Request', { error: 'request' });

    const lock = open(control_dir + '/tx-ack-lock', 'a');
    if (!lock)
        return reply('503 Service Unavailable', { error: 'lock unavailable' });
    if (!lock.lock('xn')) {
        lock.close();
        return reply('429 Too Many Requests', { error: 'busy' });
    }

    const run = () => {
        const last_raw = readfile(control_dir + '/tx-ack-last', 16);
        const last_ts = (type(last_raw) == 'string' && match(trim(last_raw), /^[0-9]+$/)) ? int(trim(last_raw)) : 0;
        const acks = load_acks(acks_path);
        const doc = load_json(view_path, MAX_VIEW_BYTES);
        const active_keys = {};
        let item_det = null;
        if (type(doc) == 'object' && type(doc.items) == 'array') {
            for (let it in doc.items) {
                if (type(it) == 'object' && type(it.ack_key) == 'string') {
                    active_keys[it.ack_key] = true;
                    if (it.ack_key == body.key && type(it.detected_ts) == 'int' && it.detected_ts > 0)
                        item_det = it.detected_ts;
                }
            }
        }
        const cur_ts = acks[body.key];
        const already_acked = type(cur_ts) == 'int' && cur_ts > 0 && (item_det == null || item_det <= cur_ts);
        if ((body.op == 'ack' && already_acked) || (body.op == 'unack' && !(body.key in acks)))
            return reply('200 OK', failures_view({ view_path, acks_path, control_dir, now }));
        if (last_ts > 0 && now >= last_ts && now - last_ts < RATE_LIMIT_S)
            return reply('429 Too Many Requests', { error: 'rate limit' });

        if (body.op == 'ack') {
            if (!(body.key in acks))
                evict_oldest(acks, active_keys);
            acks[body.key] = now;
        } else {
            delete acks[body.key];
        }
        if (!save_acks(acks_path, acks))
            return reply('503 Service Unavailable', { error: 'not stored' });
        writefile(control_dir + '/tx-ack-last', '' + now);
        return reply('200 OK', failures_view({ view_path, acks_path, control_dir, now }));
    };

    const res = run();
    lock.lock('u');
    lock.close();
    return res;
}
