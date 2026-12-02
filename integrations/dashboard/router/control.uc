import { popen, mkdir, rmdir, readfile, writefile, unlink, stat } from 'fs';

const control_dir = '/tmp/cgdn1-dashboard-control';
function load_schema() {
    const path = getenv('SRA_DASHBOARD_CONTROL_SCHEMA') || '/usr/share/cgdn1-dashboard/control_schema.json';
    try {
        const raw = readfile(path, 8193);
        const data = raw && length(raw) <= 8192 ? json(raw) : null;
        return type(data) == 'object' ? data : {};
    } catch (error) {
        return {};
    }
}

const allowed = load_schema();

function unique_flat_keys(raw) {
    let i = 0, names = {};
    const peek = () => substr(raw, i, 1);
    const skip = () => { while (i < length(raw) && match(peek(), /^[[:space:]]$/)) i++; };
    const quoted = () => {
        const start = ++i;
        while (i < length(raw)) {
            const ch = peek();
            i++;
            if (ch == '"') return substr(raw, start, i - start - 1);
            if (ch == '\\') i++;
        }
        return null;
    };
    skip();
    if (peek() != '{') return false;
    i++;
    while (i < length(raw)) {
        skip();
        if (peek() != '"') return false;
        const name = quoted();
        if (name == null || !match(name, /^[a-z_][a-z0-9_]*$/) || name in names) return false;
        names[name] = true;
        skip();
        if (peek() != ':') return false;
        i++;
        skip();
        if (peek() == '"') {
            if (quoted() == null) return false;
        } else {
            while (i < length(raw) && peek() != ',' && peek() != '}') {
                if (peek() in ['[', ']', '{', '"']) return false;
                i++;
            }
        }
        skip();
        if (peek() == '}') { i++; skip(); return i == length(raw); }
        if (peek() != ',') return false;
        i++;
    }
    return false;
}

export function parse_settings(raw, csrf) {
    if (type(raw) != 'string' || length(raw) < 2 || length(raw) > 512 || !unique_flat_keys(raw)) return null;
    let data;
    try { data = json(raw); } catch (error) { return null; }
    if (type(data) != 'object' || type(data.op) != 'string' || !(data.op in allowed)) return null;
    if (csrf != null) {
        if (data.csrf != csrf) return null;
        delete data.csrf;
    }
    const shape = data.op == 'rotation' && 'smart' in data ? { ...allowed.rotation, smart: 'bool' } : allowed[data.op];
    if (length(keys(data)) != 1 + length(keys(shape))) return null;
    const out = { op: data.op };
    for (let key in shape) {
        const rule = shape[key], value = data[key];
        if (rule == 'bool') {
            if (type(value) != 'bool') return null;
        } else if (rule == 'order') {
            if (type(value) != 'string') return null;
            if (match(value, /^[0-9a-d]{14}$/)) {
                let seen = 0;
                for (let i = 0; i < 14; i++) {
                    const idx = index('0123456789abcd', substr(value, i, 1));
                    if (idx < 0 || (seen & (1 << idx))) return null;
                    seen |= (1 << idx);
                }
            } else if (match(value, /^[0-9]{10}$/)) {
                let seen = 0;
                for (let i = 0; i < 10; i++) {
                    const bit = 1 << int(substr(value, i, 1));
                    if (seen & bit) return null;
                    seen |= bit;
                }
            } else {
                return null;
            }
        } else if (rule == 'sensors') {
            if (type(value) != 'string' || !match(value, /^[0-9a-f]{80}$/)) return null;
        } else if (rule == 'rgb') {
            if (type(value) != 'string' || !match(value, /^[0-9a-f]{6}$/)) return null;
        } else if (length(rule) == 3) {
            if (type(value) != 'string' || length(value) < rule[0] || length(value) > rule[1] ||
                match(value, /[[:cntrl:]]/) || match(value, /\xc2[\x80-\x9f]/) ||
                (key == 'body' && !match(value, /[^ ]/))) return null;
        } else if (type(value) != 'int' || value < rule[0] || value > rule[1]) {
            return null;
        }
        out[key] = value;
    }
    if (out.op in ['pages', 'smart_pages']) {
        const len = length(out.order);
        const max_mask = len == 14 ? 16383 : 1023;
        const max_home = len - 1;
        if (out.visible > max_mask || out.rotate > max_mask || out.home > max_home ||
            !(out.visible & (1 << out.home)) || (out.rotate & ~out.visible) ||
            !(out.visible & 256) || substr(out.order, len - 1, 1) != '8') return null;
    }
    if (out.op == 'lighting' && out.brightness % 5) return null;
    return out;
}

function random_id() {
    const f = popen("hexdump -vn16 -e '16/1 \"%02x\"' /dev/urandom", 'r');
    if (!f) return null;
    const id = f.read(32);
    f.close();
    return type(id) == 'string' && match(id, /^[0-9a-f]{32}$/) ? id : null;
}

const json_mime = 'application/json; charset=utf-8';
const reply = (status, data) => [status, json_mime, sprintf('%J', data)];

export function control_response(method, path, origin) {
    if (readfile(control_dir + '/enabled', 2) != '1\n') return reply('405 Method Not Allowed', { error: 'disabled' });
    const csrf = readfile(control_dir + '/csrf', 33);
    if (type(csrf) != 'string' || !match(csrf, /^[0-9a-f]{32}$/))
        return reply('503 Service Unavailable', { error: 'unavailable' });
    if (method == 'GET' && path == '/api/v1/control/session')
        return reply('200 OK', { csrf });
    if (method == 'GET' && path == '/api/v1/control/state') {
        const cached = readfile(control_dir + '/state', 513);
        try { return reply('200 OK', cached ? json(cached) : {}); }
        catch (error) { return reply('200 OK', {}); }
    }
    const notice = match(path, /^\/api\/v1\/control\/notification\/([0-9a-f]{32})$/);
    if (method == 'GET' && notice) {
        try {
            const raw = readfile(control_dir + '/notification', 513);
            const record = raw ? json(raw) : null;
            if (record && record.id == notice[1] && time() - record.ts <= 180)
                return reply('200 OK', record);
        } catch (error) { /* Delivery remains unconfirmed. */ }
        return reply('200 OK', {});
    }
    if (method != 'POST' || path != '/api/v1/control/set')
        return reply('405 Method Not Allowed', { error: 'method' });
    if (getenv('HTTP_ORIGIN') != origin)
        return reply('403 Forbidden', { error: 'origin' });
    const len = getenv('CONTENT_LENGTH') || '';
    if (getenv('HTTP_TRANSFER_ENCODING') || !match(len, /^[0-9]{1,3}$/) || int(len) < 2 || int(len) > 512)
        return reply('413 Payload Too Large', { error: 'size' });
    if (getenv('CONTENT_TYPE') != 'application/json')
        return reply('415 Unsupported Media Type', { error: 'type' });
    const raw = readfile('/dev/stdin', int(len));
    if (type(raw) != 'string' || length(raw) != int(len)) return reply('400 Bad Request', { error: 'body' });
    // uhttpd CGI forwards Origin but does not pass arbitrary request headers.
    let envelope;
    try { envelope = json(raw); } catch (error) {
        return reply('400 Bad Request', { error: 'json' });
    }
    if (type(envelope) != 'object' || envelope.csrf != csrf)
        return reply('403 Forbidden', { error: 'token' });
    const data = parse_settings(raw, csrf);
    if (data == null) return reply('400 Bad Request', { error: 'operation or arguments' });
    // Allow a small NTP skew while keeping a short, device-enforced lease.
    const id = random_id(), ts = time() - 3;
    if (!id || ts < 1704067200) return reply('503 Service Unavailable', { error: 'clock or id' });
    const body = sprintf('%J', { v: 1, ts, ttl: 15, id, ...data });
    if (length(body) > 512) return reply('413 Payload Too Large', { error: 'wire size' });
    const lock = control_dir + '/pending';
    const stale = stat(lock);
    if (stale && time() - int(stale.mtime) > 12) {
        unlink(lock + '/command');
        rmdir(lock);
    }
    if (!mkdir(lock, 0x1c0)) return reply('429 Too Many Requests', { error: 'busy' });
    const send = () => {
        if (ts - int(readfile(control_dir + '/last', 20) || '0') < 2)
            return reply('429 Too Many Requests', { error: 'rate' });
        writefile(control_dir + '/last', '' + ts);
        if (!writefile(lock + '/command', body))
            return reply('503 Service Unavailable', { error: 'queue unavailable' });
        // The only interpolated argument was generated locally and verified as lowercase hex.
        const transport = popen('/bin/sh /usr/share/cgdn1-dashboard/router/control.sh ' + id, 'r');
        if (transport) transport.close();
        const result = readfile(control_dir + '/receipt', 514);
        if (type(result) == 'string' && length(result) <= 513) {
            try {
                const ack = json(result);
                if (ack.v == 1 && ack.id == id && ack.op == data.op && ack.ts >= ts && ack.ts <= time() + 5 &&
                    ack.status in ['applied', 'blocked', 'accepted', 'replayed_or_busy']) {
                    if (ack.status == 'applied' && type(ack.order) == 'string')
                        writefile(control_dir + '/state', sprintf('%J', ack));
                    return reply('200 OK', ack);
                }
            } catch (error) { /* Unconfirmed delivery. */ }
        }
        return reply('504 Gateway Timeout', { id, status: 'unconfirmed' });
    };
    let response;
    try { response = send(); }
    catch (error) { response = reply('503 Service Unavailable', { error: 'transport' }); }
    unlink(lock + '/command');
    rmdir(lock);
    return response;
}
