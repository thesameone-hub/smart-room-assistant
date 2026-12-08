import { chmod, open, popen, readfile, rename, unlink } from 'fs';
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
const MAX_FAILED_DETAILS = 32;
const MAX_SHORT_NAME = 48;
const MAX_LONG_NAME = 120;
const MAX_ERROR_MSG = 200;
const MIN_VALID_TS = 1704067200;
const STATE_DIR = '/tmp/cgdn1-transmission';
const STATE_FILE = STATE_DIR + '/state.json';
const VIEW_DIR = '/tmp/cgdn1-transmission-view';
const VIEW_FILE = VIEW_DIR + '/failed.json';
const ACKS_FILE = '/etc/cgdn1-dashboard-state/transmission-acks.json';

function clamp_int(v, low, high) {
    if (type(v) != 'int' && type(v) != 'double')
        return low;
    const n = int(v);
    if (n < low) return low;
    if (n > high) return high;
    return n;
}

function sanitize_utf8(raw, max_bytes) {
    if (type(raw) != 'string' || type(max_bytes) != 'int' || max_bytes <= 0)
        return '';
    const n = length(raw);
    let clean = '';
    let pending_sp = false;
    let i = 0;
    while (i < n) {
        const b0 = ord(raw, i);
        if (b0 == null)
            break;
        if (b0 < 0x80) {
            if (b0 <= 0x20 || b0 == 0x7F) {
                if (length(clean) > 0)
                    pending_sp = true;
            } else {
                if (pending_sp) {
                    clean += ' ';
                    pending_sp = false;
                }
                clean += substr(raw, i, 1);
            }
            i += 1;
        } else if (b0 >= 0xC2 && b0 <= 0xDF && i + 1 < n) {
            const b1 = ord(raw, i + 1);
            if ((b1 & 0xC0) == 0x80) {
                const cp = ((b0 & 0x1F) << 6) | (b1 & 0x3F);
                if (cp >= 0x80 && cp <= 0x9F) {
                    if (length(clean) > 0)
                        pending_sp = true;
                } else {
                    if (pending_sp) {
                        clean += ' ';
                        pending_sp = false;
                    }
                    clean += substr(raw, i, 2);
                }
                i += 2;
            } else {
                i += 1;
            }
        } else if (b0 >= 0xE0 && b0 <= 0xEF && i + 2 < n) {
            const b1 = ord(raw, i + 1);
            const b2 = ord(raw, i + 2);
            const ok = (b1 & 0xC0) == 0x80 && (b2 & 0xC0) == 0x80 &&
                !(b0 == 0xE0 && b1 < 0xA0) && !(b0 == 0xED && b1 >= 0xA0);
            if (ok) {
                if (pending_sp) {
                    clean += ' ';
                    pending_sp = false;
                }
                clean += substr(raw, i, 3);
                i += 3;
            } else {
                i += 1;
            }
        } else if (b0 >= 0xF0 && b0 <= 0xF4 && i + 3 < n) {
            const b1 = ord(raw, i + 1);
            const b2 = ord(raw, i + 2);
            const b3 = ord(raw, i + 3);
            const ok = (b1 & 0xC0) == 0x80 && (b2 & 0xC0) == 0x80 && (b3 & 0xC0) == 0x80 &&
                !(b0 == 0xF0 && b1 < 0x90) && !(b0 == 0xF4 && b1 > 0x8F);
            if (ok) {
                if (pending_sp) {
                    clean += ' ';
                    pending_sp = false;
                }
                clean += substr(raw, i, 4);
                i += 4;
            } else {
                i += 1;
            }
        } else {
            i += 1;
        }
    }
    if (length(clean) <= max_bytes)
        return clean;
    if (max_bytes <= 2)
        return substr('..', 0, max_bytes);
    const limit = max_bytes - 2;
    const cn = length(clean);
    let j = 0;
    while (j < cn) {
        const b = ord(clean, j);
        const step = b < 0x80 ? 1 : (b < 0xE0 ? 2 : (b < 0xF0 ? 3 : 4));
        if (j + step > limit)
            break;
        j += step;
    }
    let head = substr(clean, 0, j);
    while (length(head) > 0 && ord(head, length(head) - 1) == 0x20)
        head = substr(head, 0, length(head) - 1);
    return head + '..';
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

function load_acks(path) {
    const doc = load_json(path, 16384);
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

function save_json(path, value, mode) {
    const tmp = path + '.new';
    const f = open(tmp, 'w');
    if (!f)
        return false;
    f.write(sprintf('%J', value));
    f.close();
    if (type(mode) == 'int')
        chmod(tmp, mode);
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

function unavailable_failed_view(now, err, web_port) {
    return {
        v: 1,
        ts: now,
        avail: false,
        err: err || 'unavailable',
        web_port: (type(web_port) == 'int' && web_port >= 1 && web_port <= 65535) ? web_port : 9091,
        total_failed: 0,
        unacked_failed: 0,
        acked_failed: 0,
        truncated: false,
        items: []
    };
}

function fit_status_payload(status_msg, raw_name) {
    let budget = MAX_SHORT_NAME;
    while (length(sprintf('%J', status_msg)) > MAX_PAYLOAD && ('fname' in status_msg)) {
        budget -= 4;
        if (budget < 4) {
            delete status_msg.fname;
            break;
        }
        const shorter = sanitize_utf8(raw_name, budget);
        if (length(shorter) == 0) {
            delete status_msg.fname;
            break;
        }
        status_msg.fname = shorter;
    }
    return status_msg;
}

function process_rpc(state, rpc, now, cooldown, acks, web_port) {
    if (type(rpc) != 'object' || rpc.result != 'success' ||
        type(rpc.arguments) != 'object' || type(rpc.arguments.torrents) != 'array')
        return null;

    const ack_map = type(acks) == 'object' ? acks : {};
    let active = 0, queued = 0, unacked_failed = 0, acked_failed = 0, down_bps = 0, up_bps = 0;
    let total_size = 0, total_done = 0, pct_sum = 0.0, active_or_queued = 0;
    const next_torrents = {};
    const done_markers = [];
    const fail_markers = [];
    const fail_codes = {};
    const unacked_keys = [];
    const failed_items = [];
    let new_fail_local_name = '';
    let new_fail_any_name = '';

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
        const prev = state.torrents[tid];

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

        let failed_since = null;
        if (err >= 2) {
            const err_code = err == 3 ? 3 : 2;
            const ack_key = tid + ':' + err_code;
            if (state.initialized) {
                if (!prev || prev.error < 2 || err != prev.error)
                    failed_since = now;
                else
                    failed_since = (type(prev.failed_since) == 'int' && prev.failed_since > 0) ? prev.failed_since : null;
            }
            const ack_ts = (type(ack_map[ack_key]) == 'int' && ack_map[ack_key] > 0) ? ack_map[ack_key] : null;
            const is_acked = ack_ts != null && (failed_since == null || failed_since <= ack_ts);
            if (is_acked) {
                if (acked_failed < 999) acked_failed++;
            } else {
                if (unacked_failed < 999) {
                    unacked_failed++;
                    push(unacked_keys, ack_key);
                }
            }
            const short_name = sanitize_utf8(item.name ?? '', MAX_SHORT_NAME);
            const long_name = sanitize_utf8(item.name ?? '', MAX_LONG_NAME);
            const error_msg = sanitize_utf8(item.errorString ?? '', MAX_ERROR_MSG);
            const act_ts = (type(item.activityDate) == 'int' && item.activityDate >= MIN_VALID_TS && item.activityDate <= now + 60)
                ? item.activityDate : null;
            const item_prog = sz > 0
                ? clamp_int(int(((sz - left) * 100) / sz), 0, 100)
                : clamp_int(int(pct * 100), 0, 100);
            push(failed_items, {
                tid,
                ack_key,
                name: long_name,
                short_name,
                raw_name: type(item.name) == 'string' ? item.name : '',
                error_code: err_code,
                error_kind: err_code == 3 ? 'local_error' : 'tracker_error',
                error_msg,
                status: st,
                progress: item_prog,
                detected_ts: failed_since,
                activity_ts: act_ts,
                acked: is_acked,
                acked_ts: is_acked ? ack_ts : null
            });
            if (state.initialized && (!prev || prev.error < 2 || err != prev.error)) {
                push(fail_markers, ack_key);
                fail_codes[err_code] = true;
                if (length(short_name) > 0) {
                    if (err_code == 3 && length(new_fail_local_name) == 0)
                        new_fail_local_name = short_name;
                    if (length(new_fail_any_name) == 0)
                        new_fail_any_name = short_name;
                }
            }
        }

        const is_complete = left == 0 && (pct >= 1.0 || is_finished || st == 0 || st == 5 || st == 6);
        if (state.initialized && prev) {
            const was_incomplete = prev.left > 0 || prev.status == 3 || prev.status == 4;
            if ((was_incomplete && is_complete) || (done_date > 0 && done_date > prev.done_date))
                push(done_markers, tid + ':' + done_date);
        }

        if (length(keys(next_torrents)) < MAX_TORRENTS)
            next_torrents[tid] = { status: st, left, done_date, error: err, failed_since };
    }

    state.torrents = next_torrents;
    state.initialized = true;

    sort(failed_items, (a, b) => {
        if (a.acked != b.acked) return a.acked ? 1 : -1;
        if (a.error_code != b.error_code) return b.error_code - a.error_code;
        const ta = a.detected_ts ?? a.activity_ts ?? 0;
        const tb = b.detected_ts ?? b.activity_ts ?? 0;
        if (ta != tb) return tb - ta;
        return a.tid < b.tid ? -1 : (a.tid > b.tid ? 1 : 0);
    });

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
                const nname = length(new_fail_local_name) > 0 ? new_fail_local_name : new_fail_any_name;
                const fallback_text = sprintf('Transmission reported %d download error(s) (%s).', count, label);
                let text = fallback_text;
                if (length(nname) > 0) {
                    text = count == 1
                        ? sprintf('1 download failed (%s): %s', label, nname)
                        : sprintf('%d downloads failed (%s): %s (+%d)', count, label, nname, count - 1);
                }
                const note = {
                    v: 1, ts: now, id: ev_id,
                    title: 'Download failed',
                    text,
                    ttl: 30, urgent: false
                };
                if (length(sprintf('%J', note)) > MAX_PAYLOAD)
                    note.text = fallback_text;
                push(notifications, note);
            }
        }
    }

    const fid = length(unacked_keys) ? (hex(substr(sha256(join(',', sort([...unacked_keys]))), 0, 8)) || 1) : 0;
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
        failed: unacked_failed,
        fid,
        last_event: state.last_event,
        last_event_ts: state.last_event != null ? state.last_event_ts : null
    };
    let primary_raw_name = '';
    if (unacked_failed > 0 && length(failed_items) > 0 && !failed_items[0].acked) {
        const primary = failed_items[0];
        status_msg.ferr = primary.error_code == 3 ? 'local' : 'tracker';
        if (length(primary.short_name) > 0) {
            status_msg.fname = primary.short_name;
            primary_raw_name = primary.raw_name;
        }
    }
    if (acked_failed > 0)
        status_msg.fack = acked_failed;
    fit_status_payload(status_msg, primary_raw_name);

    const view_items = [];
    for (let it in slice(failed_items, 0, MAX_FAILED_DETAILS)) {
        push(view_items, {
            tid: it.tid,
            ack_key: it.ack_key,
            name: it.name,
            short_name: it.short_name,
            error_code: it.error_code,
            error_kind: it.error_kind,
            error_msg: it.error_msg,
            status: it.status,
            progress: it.progress,
            detected_ts: it.detected_ts,
            activity_ts: it.activity_ts,
            acked: it.acked,
            acked_ts: it.acked_ts
        });
    }
    const failed_view = {
        v: 1,
        ts: now,
        avail: true,
        err: null,
        web_port: (type(web_port) == 'int' && web_port >= 1 && web_port <= 65535) ? web_port : 9091,
        total_failed: unacked_failed + acked_failed,
        unacked_failed,
        acked_failed,
        truncated: length(failed_items) > MAX_FAILED_DETAILS,
        items: view_items
    };
    return { status: status_msg, events, notifications, failed_view };
}

function rpc_http_once(cfg, sid) {
    const auth = b64enc(cfg.rpc_username + ':' + cfg.rpc_password);
    const body = '{"method":"torrent-get","arguments":{"fields":["id","hashString","name","status","percentDone","rateDownload","rateUpload","error","errorString","leftUntilDone","sizeWhenDone","doneDate","activityDate","isFinished"]}}';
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

if (type(ARGV) == 'array' && ARGV[0] != '--lib') {
const mode = ARGV[0] ?? '--once';
if (mode == '--fixture') {
    const rpc_path = ARGV[1];
    const state_path = ARGV[2];
    const now = int(ARGV[3] ?? time());
    const cooldown = int(ARGV[4] ?? 60);
    const acks_path = ARGV[5] ?? null;
    const view_path = ARGV[6] ?? null;
    const rpc = load_json(rpc_path, RPC_RESPONSE_LIMIT);
    const state = load_json(state_path, 65536) ?? default_state();
    const acks = acks_path ? load_acks(acks_path) : {};
    const out = rpc ? process_rpc(state, rpc, now, cooldown, acks, 9091) : null;
    const result = out ?? {
        status: unavailable_status(state, now, 'unavailable'),
        events: [],
        notifications: [],
        failed_view: unavailable_failed_view(now, 'unavailable', 9091)
    };
    save_json(state_path, state);
    if (view_path)
        save_json(view_path, result.failed_view, 416);
    print(sprintf('%J\n', result));
    exit(0);
}

const cfg_home = getenv('XDG_CONFIG_HOME') || '/etc/cgdn1-transmission';
const cfg = load_json(cfg_home + '/rpc.json', 4096);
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
const poll_seconds = (type(cfg.poll_seconds) == 'int' && cfg.poll_seconds >= 15 && cfg.poll_seconds <= 300) ? cfg.poll_seconds : 60;
const cooldown = (type(cfg.notify_cooldown_seconds) == 'int' && cfg.notify_cooldown_seconds >= 0 && cfg.notify_cooldown_seconds <= 3600) ? cfg.notify_cooldown_seconds : 60;

const state = load_json(STATE_FILE, 65536) ?? default_state();

function cycle() {
    const now = time();
    const rpc = fetch_rpc(cfg, state);
    const acks = load_acks(ACKS_FILE);
    const out = (rpc && rpc.ok) ? process_rpc(state, rpc.data, now, cooldown, acks, int(cfg.rpc_port)) : null;
    const err = (rpc && !rpc.ok) ? rpc.err : 'unavailable';
    const result = out ?? {
        status: unavailable_status(state, now, err),
        events: [],
        notifications: [],
        failed_view: unavailable_failed_view(now, err, int(cfg.rpc_port))
    };
    save_json(STATE_FILE, state);
    save_json(VIEW_FILE, result.failed_view, 416);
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
}
