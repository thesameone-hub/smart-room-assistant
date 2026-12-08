// Operator actions on history: reporting windows and deletion by category.
// Same guards as device control: control enabled, same origin, session token, bounded JSON body.
// The CGI account cannot modify day files; it records a deletion marker that every reader and
// writer applies, so the data disappears at once and is removed from files as they are rewritten.
import { readfile, writefile, rename, chmod } from 'fs';
import { CATEGORIES, load_cuts, load_state } from './history_store.uc';
import { effective_windows, valid_window } from './history_report.uc';

const control_dir = '/tmp/cgdn1-dashboard-control';
const config_dir = '/etc/cgdn1-history';
const json_mime = 'application/json; charset=utf-8';
const reply = (status, data) => [status, json_mime, sprintf('%J', data)];

// The Router's UTC offset in minutes, so a browser can compute the same windows.
function offset_minutes(now) {
    const local = localtime(now), utc = gmtime(now);
    let minutes = (local.hour - utc.hour) * 60 + local.min - utc.min;
    if (local.mday != utc.mday)
        minutes += (local.year * 400 + local.yday > utc.year * 400 + utc.yday) ? 1440 : -1440;
    return minutes;
}

export function report_view(cache) {
    let config = null, reports = null;
    try { config = json(readfile(config_dir + '/report.json', 512)); } catch (error) { /* Inherit. */ }
    try { reports = json(readfile(cache + '/history/reports.json', 32768)); } catch (error) { /* None yet. */ }
    const state = load_state(cache + '/history');
    return { windows: effective_windows(config, state.feed?.night), tz_offset_min: offset_minutes(time()),
             device_feed_at: state.feed?.ts ?? null, reports: reports?.reports || [],
             reports_at: reports?.generated_at ?? null };
}

function store(name, value) {
    const path = config_dir + '/' + name;
    const body = sprintf('%J', value);
    return writefile(path + '.new', body) == length(body) && chmod(path + '.new', 420) && // 0644: readable by the collector and archive service
        rename(path + '.new', path);
}

export function history_admin(method, path, origin, cache) {
    if (path == '/api/v1/report-config' && method == 'GET') return reply('200 OK', report_view(cache));
    if (method != 'POST') return reply('405 Method Not Allowed', { error: 'method' });
    if (readfile(control_dir + '/enabled', 2) != '1\n') return reply('405 Method Not Allowed', { error: 'disabled' });
    const csrf = readfile(control_dir + '/csrf', 33);
    if (type(csrf) != 'string' || !match(csrf, /^[0-9a-f]{32}$/))
        return reply('503 Service Unavailable', { error: 'unavailable' });
    if (getenv('HTTP_ORIGIN') != origin) return reply('403 Forbidden', { error: 'origin' });
    const len = getenv('CONTENT_LENGTH') || '';
    if (getenv('HTTP_TRANSFER_ENCODING') || !match(len, /^[0-9]{1,3}$/) || int(len) < 2 || int(len) > 256)
        return reply('413 Payload Too Large', { error: 'size' });
    if (getenv('CONTENT_TYPE') != 'application/json') return reply('415 Unsupported Media Type', { error: 'type' });
    const raw = readfile('/dev/stdin', int(len));
    if (type(raw) != 'string' || length(raw) != int(len)) return reply('400 Bad Request', { error: 'body' });
    let body;
    try { body = json(raw); } catch (error) { return reply('400 Bad Request', { error: 'json' }); }
    if (type(body) != 'object' || body.csrf != csrf) return reply('403 Forbidden', { error: 'token' });

    if (path == '/api/v1/report-config') {
        let value = null;
        if (body.mode == 'device' && length(keys(body)) == 2) value = { v: 1, mode: 'device' };
        else if (body.mode == 'custom' && length(keys(body)) == 4 && valid_window(body.day) && valid_window(body.night))
            value = { v: 1, mode: 'custom', day: body.day, night: body.night };
        if (!value) return reply('400 Bad Request', { error: 'window' });
        if (!store('report.json', value)) return reply('503 Service Unavailable', { error: 'not stored' });
        return reply('200 OK', report_view(cache));
    }
    // Deletion needs the category repeated as an explicit confirmation.
    if (length(keys(body)) != 3 || index(CATEGORIES, body.category) < 0 || body.confirm != body.category)
        return reply('400 Bad Request', { error: 'category or confirmation' });
    const cuts = load_cuts(config_dir + '/deleted.json');
    cuts[body.category] = time();
    if (!store('deleted.json', cuts)) return reply('503 Service Unavailable', { error: 'not stored' });
    return reply('200 OK', { deleted: cuts });
}
