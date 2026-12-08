// Cookie-based session authentication and rate limiting for the Router dashboard.
import { sha256 } from 'digest';
import { chmod, lsdir, mkdir, open, readfile, rename, stat, unlink, writefile } from 'fs';

export const AUTH_CONFIG_PATH = '/etc/cgdn1-dashboard/auth.json';
export const CONTROL_DIR = '/tmp/cgdn1-dashboard-control';
export const SESSION_DIR = '/tmp/cgdn1-dashboard-control/sessions';
export const RATELIMIT_PATH = '/tmp/cgdn1-dashboard-control/auth-ratelimit.json';
export const RATELIMIT_LOCK = '/tmp/cgdn1-dashboard-control/auth-ratelimit.lock';
export const SESSION_COOKIE_NAME = 'cgdn1_session';
export const SESSION_ABS_TTL = 43200;
export const SESSION_IDLE_TTL = 3600;
export const MAX_SESSIONS = 8;
export const DEFAULT_ITERATIONS = 50000;
export const MIN_ITERATIONS = 10000;
export const MAX_ITERATIONS = 200000;
export const RL_WINDOW = 300;
export const RL_MAX_IP = 5;
export const RL_MAX_GLOBAL = 30;
export const RL_MAX_TRACKED_IPS = 64;

function json_res(status, body, extra) {
    return {
        status,
        mime: 'application/json',
        headers: extra || '',
        body: sprintf('%J', body),
    };
}

export function const_eq(a, b) {
    if (type(a) != 'string' || type(b) != 'string') return false;
    let diff = length(a) ^ length(b);
    const n = length(b);
    for (let i = 0; i < n; i++)
        diff |= (i < length(a) ? ord(a, i) : 0) ^ ord(b, i);
    return diff == 0;
}

export function derive_hash(salt, password, iterations) {
    let dk = sha256('cgdn1-auth-v1:' + salt + ':' + password);
    for (let i = 1; i < iterations; i++)
        dk = sha256(salt + ':' + dk);
    return dk;
}

export function random_hex(nbytes) {
    const f = open('/dev/urandom', 'r');
    if (!f) return null;
    const raw = f.read(nbytes);
    f.close();
    if (type(raw) != 'string') return null;
    const out = hexenc(raw);
    if (type(out) != 'string' || length(out) != nbytes * 2 || !match(out, /^[0-9a-f]+$/))
        return null;
    return out;
}

function valid_username(u) {
    return type(u) == 'string' && length(u) >= 1 && length(u) <= 64 && !!match(u, /^[A-Za-z0-9_.-]+$/);
}

export function read_auth_config(path) {
    const raw = readfile(path || AUTH_CONFIG_PATH, 1024);
    if (type(raw) != 'string' || length(raw) == 0 || length(raw) > 512) return null;
    let doc;
    try { doc = json(raw); } catch (e) { return null; }
    if (type(doc) != 'object' || length(keys(doc)) != 5) return null;
    if (type(doc.version) != 'int' || doc.version != 1) return null;
    if (!valid_username(doc.username)) return null;
    if (type(doc.salt) != 'string' || !match(doc.salt, /^[0-9a-f]{32,64}$/)) return null;
    if (type(doc.iterations) != 'int' || doc.iterations < MIN_ITERATIONS || doc.iterations > MAX_ITERATIONS)
        return null;
    if (type(doc.hash) != 'string' || !match(doc.hash, /^[0-9a-f]{64}$/)) return null;
    return doc;
}

export function auth_configured(path) {
    return read_auth_config(path) != null;
}

export function parse_session_cookie(header) {
    if (type(header) != 'string' || length(header) == 0 || length(header) > 1024) return null;
    const parts = split(header, ';');
    let found = null;
    for (let item in parts) {
        const kv = trim(item);
        if (kv == '') continue;
        const eq = index(kv, '=');
        if (eq <= 0) continue;
        const k = trim(substr(kv, 0, eq));
        if (k != SESSION_COOKIE_NAME) continue;
        const v = trim(substr(kv, eq + 1));
        // Reject duplicate session cookies to prevent cookie-tossing shadowing.
        if (found != null) return null;
        if (!match(v, /^[0-9a-f]{64}$/)) return null;
        found = v;
    }
    return found;
}

function session_cookie_header(token, secure, max_age) {
    return 'Set-Cookie: ' + SESSION_COOKIE_NAME + '=' + token +
        '; Path=/; HttpOnly; SameSite=Strict; Max-Age=' + max_age +
        (secure ? '; Secure' : '') + '\r\n';
}

function ensure_control_dirs(sessions_dir, skip_control_dir) {
    if (!skip_control_dir) {
        const c_st = stat(CONTROL_DIR);
        if (!c_st) {
            if (!mkdir(CONTROL_DIR, 448 /* 0700 */)) return false;
        } else if (c_st.type != 'directory') {
            return false;
        }
    }
    if (!sessions_dir) return true;
    const s_st = stat(sessions_dir);
    if (!s_st) return mkdir(sessions_dir, 448 /* 0700 */);
    return s_st.type == 'directory';
}

function atomic_write(path, body) {
    const nonce = random_hex(6) || ('' + time());
    const tmp = path + '.tmp.' + nonce;
    if (writefile(tmp, body) != length(body) || !chmod(tmp, 384 /* 0600 */) || !rename(tmp, path)) {
        unlink(tmp);
        return false;
    }
    return true;
}

function parse_session_record(raw, cred, now) {
    if (type(raw) != 'string' || length(raw) == 0 || length(raw) > 512) return null;
    let rec;
    try { rec = json(raw); } catch (e) { return null; }
    if (type(rec) != 'object' || rec.v != 1) return null;
    if (type(rec.u) != 'string' || !const_eq(rec.u, cred.username)) return null;
    if (type(rec.s) != 'string' || !const_eq(rec.s, cred.salt)) return null;
    if (type(rec.c) != 'int' || type(rec.a) != 'int') return null;
    if (rec.c > now + 30 || rec.a > now + 30) return null;
    if (now - rec.c >= SESSION_ABS_TTL) return null;
    if (now - rec.a >= SESSION_IDLE_TTL) return null;
    return rec;
}

export function auth_session_check(cred, cookie_header, now_ts, sessions_dir) {
    if (!cred) return null;
    const token = parse_session_cookie(cookie_header);
    if (!token) return null;
    const dir = sessions_dir || SESSION_DIR;
    const spath = dir + '/' + sha256(token);
    const st = stat(spath);
    if (!st || st.type != 'file') return null;
    const now = type(now_ts) == 'int' ? now_ts : time();
    const rec = parse_session_record(readfile(spath, 512), cred, now);
    if (!rec) {
        unlink(spath);
        return null;
    }
    // Refresh in place, never by rename: a request running beside logout must not
    // recreate the deleted file. The record keeps its length (10-digit times).
    if (now > rec.a) {
        rec.a = now;
        const body = sprintf('%J', rec);
        const file = open(spath, 'r+');
        if (!file) return null;
        const written = file.write(body);
        file.close();
        if (written != length(body)) return null;
    }
    return { token, username: cred.username, created: rec.c, active: rec.a };
}

export function auth_delete_session(token, sessions_dir) {
    if (type(token) != 'string' || !match(token, /^[0-9a-f]{64}$/)) return false;
    const dir = sessions_dir || SESSION_DIR;
    return !!unlink(dir + '/' + sha256(token));
}

function enforce_session_cap(dir, now) {
    const entries = lsdir(dir);
    if (!entries) return;
    let active = [];
    for (let name in entries) {
        if (name == '.' || name == '..') continue;
        const p = dir + '/' + name;
        if (!match(name, /^[0-9a-f]{64}$/)) {
            unlink(p);
            continue;
        }
        let rec = null;
        try { rec = json(readfile(p, 512) || ''); } catch (e) { rec = null; }
        if (type(rec) != 'object' || rec.v != 1 || type(rec.c) != 'int' || type(rec.a) != 'int' ||
            now - rec.c >= SESSION_ABS_TTL || now - rec.a >= SESSION_IDLE_TTL) {
            unlink(p);
            continue;
        }
        push(active, { path: p, a: rec.a, c: rec.c });
    }
    sort(active, (x, y) => (x.a - y.a) || (x.c - y.c));
    while (length(active) >= MAX_SESSIONS) {
        unlink(active[0].path);
        active = slice(active, 1);
    }
}

function create_session(cred, now, sessions_dir) {
    const dir = sessions_dir || SESSION_DIR;
    if (!ensure_control_dirs(dir, !!sessions_dir && sessions_dir != SESSION_DIR)) return null;
    const token = random_hex(32);
    if (!token) return null;
    enforce_session_cap(dir, now);
    const spath = dir + '/' + sha256(token);
    const rec = { v: 1, u: cred.username, s: cred.salt, c: now, a: now };
    if (!atomic_write(spath, sprintf('%J', rec))) return null;
    return token;
}

function load_ratelimit(path, now) {
    const raw = readfile(path, 16384);
    let doc = null;
    if (type(raw) == 'string' && length(raw) > 0) {
        try { doc = json(raw); } catch (e) { doc = null; }
    }
    const cutoff = now - RL_WINDOW;
    const out = { v: 1, global: [], ips: {} };
    if (type(doc) != 'object') return out;
    if (type(doc.global) == 'array') {
        for (let ts in doc.global) {
            if (type(ts) == 'int' && ts > cutoff && ts <= now + 30)
                push(out.global, ts);
        }
        sort(out.global, (a, b) => a - b);
    }
    if (type(doc.ips) == 'object') {
        for (let ip in keys(doc.ips)) {
            if (type(doc.ips[ip]) != 'array') continue;
            const kept = [];
            for (let ts in doc.ips[ip]) {
                if (type(ts) == 'int' && ts > cutoff && ts <= now + 30)
                    push(kept, ts);
            }
            if (length(kept) > 0) {
                sort(kept, (a, b) => a - b);
                out.ips[ip] = kept;
            }
        }
    }
    return out;
}

function check_and_record_attempt(peer, now, rl_path, rl_lock_path) {
    const lpath = rl_lock_path || RATELIMIT_LOCK;
    const spath = rl_path || RATELIMIT_PATH;
    if (!rl_path && !ensure_control_dirs(null, false)) return { ok: false, error: 'unavailable' };
    const lk = open(lpath, 'a');
    if (!lk || !lk.lock('x')) {
        if (lk) lk.close();
        return { ok: false, error: 'lock' };
    }
    chmod(lpath, 384 /* 0600 */);
    const state = load_ratelimit(spath, now);
    const ip_list = state.ips[peer] || [];
    if (!(peer in state.ips) && length(keys(state.ips)) >= RL_MAX_TRACKED_IPS) {
        lk.lock('u');
        lk.close();
        return { ok: false, limited: true, retry_after: RL_WINDOW };
    }
    if (length(ip_list) >= RL_MAX_IP) {
        const wait_ip = max(1, (ip_list[0] + RL_WINDOW) - now);
        lk.lock('u');
        lk.close();
        return { ok: false, limited: true, retry_after: wait_ip };
    }
    if (length(state.global) >= RL_MAX_GLOBAL) {
        const wait_g = max(1, (state.global[0] + RL_WINDOW) - now);
        lk.lock('u');
        lk.close();
        return { ok: false, limited: true, retry_after: wait_g };
    }
    push(ip_list, now);
    state.ips[peer] = ip_list;
    push(state.global, now);
    const saved = atomic_write(spath, sprintf('%J', state));
    lk.lock('u');
    lk.close();
    if (!saved) return { ok: false, error: 'save' };
    return { ok: true };
}

function clear_ip_ratelimit(peer, attempt_ts, rl_path, rl_lock_path) {
    const lpath = rl_lock_path || RATELIMIT_LOCK;
    const spath = rl_path || RATELIMIT_PATH;
    const lk = open(lpath, 'a');
    if (!lk || !lk.lock('x')) {
        if (lk) lk.close();
        return;
    }
    const state = load_ratelimit(spath, attempt_ts);
    delete state.ips[peer];
    const next_global = [];
    let removed = false;
    for (let ts in state.global) {
        if (!removed && ts == attempt_ts) {
            removed = true;
            continue;
        }
        push(next_global, ts);
    }
    state.global = next_global;
    atomic_write(spath, sprintf('%J', state));
    lk.lock('u');
    lk.close();
}

export function auth_login_response(opts) {
    const method = opts.method;
    if (method != 'POST')
        return json_res('405 Method Not Allowed', { error: 'method' }, 'Allow: POST\r\n');
    if (opts.origin != opts.expected_origin)
        return json_res('403 Forbidden', { error: 'origin' });
    if ((opts.query || '') != '')
        return json_res('400 Bad Request', { error: 'query' });
    if (opts.content_type != 'application/json')
        return json_res('415 Unsupported Media Type', { error: 'type' });
    const clen = opts.content_length || '';
    if (opts.transfer_encoding || !match(clen, /^[0-9]{1,3}$/) || int(clen) < 2 || int(clen) > 512)
        return json_res('413 Payload Too Large', { error: 'size' });
    const cred = read_auth_config(opts.auth_path);
    if (!cred)
        return json_res('503 Service Unavailable', { error: 'setup_required' });
    const raw = opts.body != null ? opts.body : readfile('/dev/stdin', int(clen));
    if (type(raw) != 'string' || length(raw) != int(clen))
        return json_res('400 Bad Request', { error: 'body' });
    let payload;
    try { payload = json(raw); } catch (e) { return json_res('400 Bad Request', { error: 'json' }); }
    if (type(payload) != 'object' || length(keys(payload)) != 2 ||
        type(payload.username) != 'string' || type(payload.password) != 'string' ||
        length(payload.password) > 128)
        return json_res('400 Bad Request', { error: 'credentials_format' });

    const now = type(opts.now) == 'int' ? opts.now : time();
    const peer = opts.peer || 'unknown';
    const rl = check_and_record_attempt(peer, now, opts.ratelimit_path, opts.ratelimit_lock);
    if (!rl.ok) {
        if (rl.limited) {
            return json_res('429 Too Many Requests',
                { error: 'rate_limited', retry_after: rl.retry_after },
                'Retry-After: ' + rl.retry_after + '\r\n');
        }
        return json_res('503 Service Unavailable', { error: 'unavailable' });
    }

    // Always derive full password hash so unknown usernames take the same work as known ones.
    const candidate = derive_hash(cred.salt, payload.password, cred.iterations);
    const user_ok = valid_username(payload.username) && const_eq(payload.username, cred.username);
    const pass_ok = length(payload.password) >= 12 && const_eq(candidate, cred.hash);
    if (!user_ok || !pass_ok)
        return json_res('401 Unauthorized', { error: 'invalid_credentials' });

    clear_ip_ratelimit(peer, now, opts.ratelimit_path, opts.ratelimit_lock);
    const token = create_session(cred, now, opts.sessions_dir);
    if (!token)
        return json_res('503 Service Unavailable', { error: 'session_unavailable' });
    return json_res('200 OK', { authenticated: true },
        session_cookie_header(token, !!opts.secure, SESSION_ABS_TTL));
}

export function auth_logout_response(opts) {
    if (opts.method != 'POST')
        return json_res('405 Method Not Allowed', { error: 'method' }, 'Allow: POST\r\n');
    if (opts.origin != opts.expected_origin)
        return json_res('403 Forbidden', { error: 'origin' });
    if ((opts.query || '') != '')
        return json_res('400 Bad Request', { error: 'query' });
    if (opts.session && opts.session.token)
        auth_delete_session(opts.session.token, opts.sessions_dir);
    return json_res('200 OK', { authenticated: false }, session_cookie_header('', !!opts.secure, 0));
}

export function auth_session_response(opts) {
    if (opts.method != 'GET' && opts.method != 'HEAD')
        return json_res('405 Method Not Allowed', { error: 'method' }, 'Allow: GET, HEAD\r\n');
    if ((opts.query || '') != '')
        return json_res('400 Bad Request', { error: 'query' });
    if (!opts.session)
        return json_res('401 Unauthorized', { error: 'unauthorized' });
    return json_res('200 OK', { authenticated: true });
}
