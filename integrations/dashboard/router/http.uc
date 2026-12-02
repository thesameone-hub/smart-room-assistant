import { readfile } from 'fs';
import { control_response } from './control.uc';

const root = '/usr/share/cgdn1-dashboard';
const cache = '/tmp/cgdn1-dashboard';
const path = getenv('PATH_INFO') || '/';
const method = getenv('REQUEST_METHOD');
const host = getenv('HTTP_HOST');
const origin = getenv('HTTP_ORIGIN');
const referer = getenv('HTTP_REFERER');

function read_config() {
    try {
        const body = readfile('/etc/cgdn1-dashboard/http.json', 4097);
        const config = body && length(body) <= 4096 ? json(body) : null;
        if (type(config) != 'object' || type(config.origin) != 'string' ||
            !match(config.origin, /^https?:\/\/[A-Za-z0-9.-]+(:[0-9]{1,5})?$/) ||
            type(config.username) != 'string' || !match(config.username, /^[A-Za-z0-9_-]{1,64}$/))
            return null;
        return config;
    } catch (error) {
        return null;
    }
}

const config = read_config();
const secure = getenv('HTTPS') == 'on';
const expected_origin = config ? config.origin : null;
const expected_host = expected_origin ? replace(expected_origin, /^https?:\/\//, '') : '';
const loopback = getenv('SERVER_ADDR') == '127.0.0.1' && getenv('REMOTE_ADDR') == '127.0.0.1';

function respond(code, mime, body) {
    print('Status: ' + code + '\r\n');
    print('Content-Type: ' + mime + '\r\n');
    print('Cache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\nReferrer-Policy: no-referrer\r\n');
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
    '/style.css': ['style.css', 'text/css; charset=utf-8'],
    '/preview.js': ['preview.js', 'application/javascript; charset=utf-8'],
    '/oled-preview.js': ['oled-preview.js', 'application/javascript; charset=utf-8'],
    '/dashboard-views.js': ['dashboard-views.js', 'application/javascript; charset=utf-8'],
    '/dashboard-pages.js': ['dashboard-pages.js', 'application/javascript; charset=utf-8'],
    '/weather-credits.html': ['weather-credits.html', 'text/html; charset=utf-8'],
    '/icons.svg': ['icons.svg', 'image/svg+xml']
};
const series = {
    co2: ['indoor', 1], pm25: ['indoor', 2], temp: ['indoor', 3], rh: ['indoor', 4],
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
                if (point[0] >= start && point[0] <= now && point[column] != null)
                    push(points, [point[0], point[column]]);
            }
        } catch (error) {
            // A missing or invalid hour is a gap.
        }
    }
    return { metric, points, generated_at: now, available: true };
}

const history_route = match(path, /^\/api\/v1\/history\/([a-z0-9_]+)$/);
if (!config || (!loopback && !secure) ||
    (secure ? 'https://' : 'http://') + expected_host != expected_origin ||
    host != expected_host || (origin && origin != expected_origin) ||
    (referer && index(referer, expected_origin + '/') != 0) ||
    getenv('HTTP_SEC_FETCH_SITE') == 'cross-site') {
    respond('403 Forbidden', 'text/plain', 'Forbidden');
} else if (getenv('REMOTE_USER') != config.username) {
    respond('401 Unauthorized', 'text/plain', 'Authentication required');
} else if ((path in ['/api/v1/control/session', '/api/v1/control/state', '/api/v1/control/set']
    || match(path, /^\/api\/v1\/control\/notification\/[0-9a-f]{32}$/)) && !getenv('QUERY_STRING')) {
    const [status, mime, body] = control_response(method, path, expected_origin);
    respond(status, mime, body);
} else if (method != 'GET' && method != 'HEAD') {
    respond('405 Method Not Allowed', 'text/plain', 'Read-only dashboard');
} else if (path == '/api/v1/overview' && !getenv('QUERY_STRING')) {
    respond('200 OK', 'application/json; charset=utf-8', sprintf('%J', snapshot()));
} else if (history_route && !getenv('QUERY_STRING') && (history_route[1] in series || history_route[1] == 'pm10')) {
    respond('200 OK', 'application/json; charset=utf-8', sprintf('%J', history(history_route[1])));
} else if (path in assets) {
    const [file, mime] = assets[path];
    const body = readfile(root + '/' + file, 131072);
    if (body == null)
        respond('404 Not Found', 'text/plain', 'Not found');
    else
        respond('200 OK', mime, body);
} else {
    respond('404 Not Found', 'text/plain', 'Not found');
}
