import { auth_login_response, auth_logout_response, auth_session_check, auth_session_response, read_auth_config } from './auth.uc';
import { library_response } from './custom_library.uc';
import { readfile, stat } from 'fs';
import { control_response, action_response } from './control.uc';
import { build_intel_snapshot } from './intel.uc';
import { schedule_response } from './productivity_store.uc';
import { query, retention_days, load_cuts, PAGE_DAYS } from './history_store.uc';
import { history_admin, report_view } from './history_admin.uc';
import { transmission_response } from './transmission.uc';

const root = '/usr/share/cgdn1-dashboard';
const cache = '/tmp/cgdn1-dashboard';
const path = getenv('PATH_INFO') || '/';
const method = getenv('REQUEST_METHOD');
const peer = getenv('REMOTE_ADDR') || '';
const host = getenv('HTTP_HOST');
const bind = getenv('SERVER_ADDR') || '';
const expected_host = bind + ':' + getenv('SERVER_PORT');
const loopback = bind == '127.0.0.1' && peer == '127.0.0.1';
const secure = getenv('HTTPS') == 'on';
const expected_origin = (secure ? 'https://' : 'http://') + expected_host;
const origin = getenv('HTTP_ORIGIN');
const referer = getenv('HTTP_REFERER');
const prefix = match(bind, /^([0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.)[0-9]{1,3}$/);
const ip = match(peer, /^([0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.)[0-9]{1,3}$/);

function respond(code, mime, body, extra) {
    print('Status: ' + code + '\r\n');
    print('Content-Type: ' + mime + '\r\n');
    print('Cache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\nReferrer-Policy: no-referrer\r\n');
    if (extra) print(extra);
    print("Content-Security-Policy: default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'\r\n\r\n");
    if (method != 'HEAD')
        print(body);
}

function load(name) {
    try {
        const text = readfile(cache + '/' + name, 700);
        return text == null ? null : json(text);
    } catch (error) {
        return null;
    }
}

function snapshot() {
    const now = time();
    const connected = load('connected') == true;
    let webui = readfile(root + '/device-webui-url', 128);
    if (type(webui) == 'string') webui = trim(webui);
    if (!webui || !match(webui, /^https?:\/\/[A-Za-z0-9.:-]+$/)) webui = null;
    const out = { generated_at: now, broker_connected: connected, fixture: false, recommendation: null, device_webui_url: webui };
    const ages = { status: null, indoor: 180, weather: 7200, aqi: 7200, forecast: 7200,
                   transmission: 180, nas: 180, backup: 7200, network: 600, routers: 600 };
    for (let kind in ages) {
        const item = kind == 'status' && !connected ? null : load(kind);
        if (!item) {
            out[kind] = { state: 'missing', sample_at: null, received_at: null, data: null };
            continue;
        }
        const ttl = (type(item.value?.ttl) == 'int' && item.value.ttl >= 60 && item.value.ttl <= 600)
            ? item.value.ttl : ages[kind];
        const stale = ttl != null && (item.ts > now || now - item.ts >= ttl);
        out[kind] = { state: stale ? 'stale' : 'fresh', sample_at: item.ts,
                      received_at: item.received, data: stale ? null : item.value };
    }
    if (out.status.data?.state == 'online' && out.indoor.data) {
        const d = out.indoor.data;
        out.recommendation = {
            severity: d.sev,
            ...(type(d.act) == 'string' ? { action: d.act } : {}),
            ...(type(d.rsn) == 'string' ? { reason: d.rsn } : {}),
            ...(type(d.snoozed) == 'bool' ? { snoozed: d.snoozed } : {}),
        };
    }
    return out;
}

const assets = {
    '/': ['index.html', 'text/html; charset=utf-8'],
    '/login.html': ['login.html', 'text/html; charset=utf-8'],
    '/login.js': ['login.js', 'application/javascript; charset=utf-8'],
    '/style.css': ['style.css', 'text/css; charset=utf-8'],
    '/preview.js': ['preview.js', 'application/javascript; charset=utf-8'],
    '/oled-fonts.js': ['oled-fonts.js', 'application/javascript; charset=utf-8'],
    '/oled-preview.js': ['oled-preview.js', 'application/javascript; charset=utf-8'],
    '/dashboard-appearance.js': ['dashboard-appearance.js', 'application/javascript; charset=utf-8'],
    '/dashboard-settings.js': ['dashboard-settings.js', 'application/javascript; charset=utf-8'],
    '/dashboard-views.js': ['dashboard-views.js', 'application/javascript; charset=utf-8'],
    '/dashboard-pages.js': ['dashboard-pages.js', 'application/javascript; charset=utf-8'],
    '/dashboard-insights.js': ['dashboard-insights.js', 'application/javascript; charset=utf-8'],
    '/dashboard-productivity.js': ['dashboard-productivity.js', 'application/javascript; charset=utf-8'],
    '/dashboard-notifications.js': ['dashboard-notifications.js', 'application/javascript; charset=utf-8'],
    '/dashboard-history.js': ['dashboard-history.js', 'application/javascript; charset=utf-8'],
    '/dashboard-shell.js': ['dashboard-shell.js', 'application/javascript; charset=utf-8'],
    '/weather-credits.html': ['weather-credits.html', 'text/html; charset=utf-8'],
    '/icons.svg': ['icons.svg', 'image/svg+xml']
};
const series = {
    indoor: ['indoor', 0], co2: ['indoor', 1], pm25: ['indoor', 2], temp: ['indoor', 3], rh: ['indoor', 4],
    pm10: ['indoor', 5], pm1: ['indoor', 6],
    outdoor_temp: ['weather', 1], outdoor_pm25: ['aqi', 1], outdoor_pm10: ['aqi', 2]
};

function history(metric) {
    const now = time();
    const start = now - 86400;
    const points = [];
    if (!(metric in series))
        return { metric, points, generated_at: now, available: false };
    const [name, column] = series[metric];
    for (let hour = int(start / 3600); hour <= int(now / 3600); hour++) {
        try {
            const text = readfile(cache + '/hour.' + name + '.' + (hour % 25), 8192);
            const chunk = text ? json(text) : null;
            if (!chunk || chunk.hour != hour)
                continue;
            for (let point in chunk.points) {
                if (type(point) != 'array' || type(point[0]) != 'int' || point[0] < start || point[0] > now ||
                    int(point[0] / 3600) != hour || point[0] % 60) continue;
                if (metric == 'indoor') push(points, slice(point, 0, 5));
                else if (point[column] != null) push(points, [point[0], point[column]]);
            }
        } catch (error) {
            // A missing or invalid hour is a gap.
        }
    }
    return { metric, points, generated_at: now, available: true };
}

function archive(page) {
    let config = null, status = null;
    try { config = json(readfile('/tmp/cgdn1-history-restore/policy.json', 512)); } catch (error) { /* RAM only. */ }
    try { status = json(readfile('/tmp/cgdn1-history-restore/status.json', 512)); } catch (error) { /* No disk run yet. */ }
    const cuts = load_cuts();
    const out = query([cache + '/history', '/tmp/cgdn1-history-restore'], time(), PAGE_DAYS,
                      retention_days(config?.retention_days), cuts, page * PAGE_DAYS);
    out.page = page;
    out.pages = int((out.retention_days + PAGE_DAYS - 1) / PAGE_DAYS);
    if (page > 0) return out;
    out.disk = { policy: config?.policy == 'awake' || config?.policy == 'daily' ? config.policy : 'ram',
                 daily_wake_approved: config?.daily_wake_approved === true, last: status };
    out.deleted = cuts;
    out.report = report_view(cache);
    return out;
}

function serve_asset(file, mime) {
    const body = readfile(root + '/' + file, 131072);
    if (body == null)
        respond('404 Not Found', 'text/plain', 'Not found');
    else
        respond('200 OK', mime, body);
}

const archive_route = match(path, /^\/api\/v1\/archive\/([0-5])$/);
const history_route = match(path, /^\/api\/v1\/history\/([a-z0-9_]+)$/);
const productivity_enabled = () => readfile('/etc/cgdn1-productivity/enabled', 3) == '1\n' &&
    stat('/etc/cgdn1-productivity/mqtt/mosquitto_pub')?.size > 0;
// uhttpd does not pass Sec-Fetch-Site to CGI, so that clause only applies under a server that does.
// Cross-site protection rests on Host, Origin, Referer and the SameSite=Strict session cookie.
if (!(loopback || secure) || !prefix || !ip || ip[1] != prefix[1] || host != expected_host
    || (origin && origin != expected_origin)
    || (referer && index(referer, expected_origin + '/') != 0)
    || getenv('HTTP_SEC_FETCH_SITE') == 'cross-site') {
    respond('403 Forbidden', 'text/plain', 'Forbidden');
} else {
    const cred = read_auth_config();
    if (!cred) {
        respond('503 Service Unavailable', 'text/plain; charset=utf-8',
            'Authentication is not configured. Run set_password.sh on the router to set a password.');
    } else if (path == '/api/v1/auth/login') {
        const res = auth_login_response({
            method,
            origin,
            expected_origin,
            query: getenv('QUERY_STRING'),
            content_type: getenv('CONTENT_TYPE'),
            content_length: getenv('CONTENT_LENGTH'),
            transfer_encoding: getenv('HTTP_TRANSFER_ENCODING'),
            peer,
            secure
        });
        respond(res.status, res.mime, res.body, res.headers);
    } else {
        const session = auth_session_check(cred, getenv('HTTP_COOKIE'));
        if (!session) {
            if ((method == 'GET' || method == 'HEAD') && path == '/')
                serve_asset('login.html', 'text/html; charset=utf-8');
            else if ((method == 'GET' || method == 'HEAD') && (path == '/login.js' || path == '/style.css'))
                serve_asset(assets[path][0], assets[path][1]);
            else
                respond('401 Unauthorized', 'application/json; charset=utf-8', '{"error":"unauthorized"}');
        } else if (path == '/api/v1/auth/session') {
            const res = auth_session_response({ method, query: getenv('QUERY_STRING'), session });
            respond(res.status, res.mime, res.body, res.headers);
        } else if (path == '/api/v1/auth/logout') {
            const res = auth_logout_response({
                method,
                origin,
                expected_origin,
                query: getenv('QUERY_STRING'),
                session,
                secure
            });
            respond(res.status, res.mime, res.body, res.headers);
        } else if ((path in ['/api/v1/control/session', '/api/v1/control/state', '/api/v1/control/set']
            || match(path, /^\/api\/v1\/control\/notification\/[0-9a-f]{32}$/)) && !getenv('QUERY_STRING')) {
            const [status, mime, body] = control_response(method, path, expected_origin);
            respond(status, mime, body);
        } else if (path == '/api/v1/customization' && !getenv('QUERY_STRING')) {
            const [status, mime, body] = library_response(method, expected_origin);
            respond(status, mime, body);
        } else if (path == '/api/v1/intel/action' && !getenv('QUERY_STRING')) {
            const [status, mime, body] = action_response(method, expected_origin, cache);
            respond(status, mime, body);
        } else if (path == '/api/v1/productivity/schedule' && !getenv('QUERY_STRING')) {
            if (!productivity_enabled())
                respond('503 Service Unavailable', 'application/json; charset=utf-8', '{"error":"scheduler unavailable"}');
            else {
                const [status, mime, body] = schedule_response(method, expected_origin);
                respond(status, mime, body);
            }
        } else if ((path == '/api/v1/report-config' || path == '/api/v1/archive-delete') && !getenv('QUERY_STRING')) {
            const [status, mime, body] = history_admin(method, path, expected_origin, cache);
            respond(status, mime, body);
        } else if ((path == '/api/v1/transmission/failures' || path == '/api/v1/transmission/ack') && !getenv('QUERY_STRING')) {
            const [status, mime, body] = transmission_response(method, path, expected_origin);
            respond(status, mime, body);
        } else if (method != 'GET' && method != 'HEAD') {
            respond('405 Method Not Allowed', 'text/plain', 'Read-only dashboard');
        } else if (path == '/api/v1/overview' && !getenv('QUERY_STRING')) {
            respond('200 OK', 'application/json; charset=utf-8', sprintf('%J', snapshot()));
        } else if (path == '/api/v1/productivity/state' && !getenv('QUERY_STRING')) {
            const now = time();
            const online = productivity_enabled() &&
                load('connected') == true && load('status')?.value?.state == 'online';
            const current = name => {
                const item = online ? load(name) : null;
                return type(item?.ts) == 'int' && item.ts <= now && now - item.ts < 45
                    ? { ...item.value, ts: item.ts } : null;
            };
            respond('200 OK', 'application/json; charset=utf-8', sprintf('%J', {
                ts: now, sessions: current('productivity_sessions'), events: current('productivity_events')
            }));
        } else if (path == '/api/v1/intel' && !getenv('QUERY_STRING')) {
            respond('200 OK', 'application/json; charset=utf-8', sprintf('%J', build_intel_snapshot(cache, '/tmp/cgdn1-dashboard-control', snapshot())));
        } else if (archive_route && !getenv('QUERY_STRING')) {
            respond('200 OK', 'application/json; charset=utf-8', sprintf('%J', archive(int(archive_route[1]))));
        } else if (history_route && !getenv('QUERY_STRING') && (history_route[1] in series || history_route[1] == 'pm10')) {
            respond('200 OK', 'application/json; charset=utf-8', sprintf('%J', history(history_route[1])));
        } else if (path in assets) {
            serve_asset(assets[path][0], assets[path][1]);
        } else {
            respond('404 Not Found', 'text/plain', 'Not found');
        }
    }
}
