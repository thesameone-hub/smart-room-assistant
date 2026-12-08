import { open, readfile, stat, writefile, chmod, rename, unlink } from 'fs';
import { valid_widget_layout, valid_profile } from './control.uc';

const directory = '/etc/cgdn1-productivity';
const database = directory + '/customization.json';
const controls = '/tmp/cgdn1-dashboard-control';
const limit = 12288;
const reply = (code, body) => [code, 'application/json; charset=utf-8', sprintf('%J', body)];
const uint = x => type(x) == 'int' && x >= 0 && x <= 4294967295;

const num = (v, lo, hi) => (type(v) == 'int' || type(v) == 'double') && v >= lo && v <= hi;
const RANGES = [[400,5000],[1,1000],[1,1000],[1,1000],[-10,50],[5,95],[1,1],[1,1]];
function valid_rule(x) {
    if (length(keys(x)) != 14 || !(uint(x.key) && x.key >= 1 && x.key <= 8) || type(x.enabled) != 'bool') return false;
    if (!(uint(x.metric) && x.metric <= 7) || !(uint(x.compare) && x.compare <= 1)) return false;
    const r = RANGES[x.metric];
    if (!num(x.threshold, r[0], r[1]) || !num(x.hysteresis, 0, 2500)) return false;
    if (x.metric < 6 && x.hysteresis > (x.threshold < 0 ? -x.threshold : x.threshold) * 0.5 + 1) return false;
    if (!(uint(x.duration) && x.duration <= 3600 && uint(x.wstart) && x.wstart <= 1439 && uint(x.wend) && x.wend <= 1439)) return false;
    if (!(uint(x.cooldown) && x.cooldown >= 60 && x.cooldown <= 86400 && uint(x.action) && x.action <= 4 && uint(x.param))) return false;
    return x.action == 0 ? x.param <= 7 : x.action == 1 ? x.param <= 9 : x.action == 3 ? x.param <= 17 : x.action == 4 ? x.param >= 1 && x.param <= 8 : x.param == 0;
}

export function valid_custom_object(x) {
    if (type(x) != 'object' || x.schema !== 1) return false;
    if (x.kind === 'touch') return length(keys(x)) == 6 && x.key === 0 && uint(x.left) && x.left <= 4 &&
        uint(x.centre) && x.centre <= 4 && uint(x.right) && x.right <= 4;
    if (x.kind === 'profile') return length(keys(x)) == 5 && uint(x.key) && x.key >= 1 && x.key <= 8 && valid_profile(x);
    if (x.kind === 'layout') return length(keys(x)) == 10 && (x.key === 18 || x.key === 19) && valid_widget_layout(x);
    if (x.kind === 'rule') return valid_rule(x);
    if (x.kind === 'led_effect') return length(keys(x)) == 7 && x.key === 0 &&
        uint(x.source) && x.source <= 9 && uint(x.effect) && x.effect <= 3 &&
        uint(x.period) && x.period >= 2 && x.period <= 10 && uint(x.quiet_pct) && x.quiet_pct <= 100;
    if (length(keys(x)) != 5) return false;
    if (x.kind === 'palette') return uint(x.key) && x.key < 10 && uint(x.rgb) && x.rgb <= 16777215 && type(x.enabled) == 'bool';
    if (x.kind === 'clock') return x.key === 0 && type(x.show_time) == 'bool' && uint(x.footer) && x.footer <= 8;
    return x.kind === 'dwell' && uint(x.key) && x.key < 20 && type(x.pinned) == 'bool' &&
        uint(x.seconds) && (x.seconds == 0 || (x.seconds >= 15 && x.seconds <= 300));
}

function load_library() {
    if (stat(directory)?.type != 'directory') return null;
    let raw = readfile(database, limit + 1);
    if (raw == null) return stat(database) ? null : {schema:1, revision:0, objects:[]};
    if (length(raw) > limit) return null;
    let data;
    try { data = json(raw); } catch (e) { return null; }
    if (type(data) != 'object' || length(keys(data)) != 3 || data.schema !== 1 || !uint(data.revision) ||
        type(data.objects) != 'array' || length(data.objects) > 51) return null;
    let seen = {};
    for (let obj in data.objects) {
        if (!valid_custom_object(obj)) return null;
        const id = obj.kind + '/' + obj.key;
        if (id in seen) return null;
        seen[id] = true;
    }
    return data;
}

export function library_response(method, origin) {
    if (readfile(controls + '/enabled', 2) != '1\n') return reply('403 Forbidden', {error:'controls disabled'});
    if (method == 'GET') {
        const data = load_library();
        if (!data) return reply('503 Service Unavailable', {error:'library unavailable'});
        let report = null;
        try { report = json(readfile(controls + '/restore.json', 512) || 'null'); } catch (e) {}
        return reply('200 OK', report ? {...data, restore: report} : data);
    }
    if (method != 'POST') return reply('405 Method Not Allowed', {error:'method'});
    if (getenv('HTTP_ORIGIN') != origin) return reply('403 Forbidden', {error:'origin'});
    const len = getenv('CONTENT_LENGTH') || '';
    if (getenv('HTTP_TRANSFER_ENCODING') || !match(len, /^[0-9]{1,3}$/) || int(len) < 2 || int(len) > 512)
        return reply('413 Payload Too Large', {error:'size'});
    if (getenv('CONTENT_TYPE') != 'application/json') return reply('415 Unsupported Media Type', {error:'type'});
    const raw = readfile('/dev/stdin', int(len));
    let request;
    try { request = json(raw); } catch (e) { return reply('400 Bad Request', {error:'JSON'}); }
    const token = readfile(controls + '/csrf', 33);
    if (!token || !match(token, /^[0-9a-f]{32}$/) || request?.csrf !== token) return reply('403 Forbidden', {error:'token'});
    if (length(raw) != int(len) || type(request) != 'object' || length(keys(request)) != 3 ||
        !uint(request.revision) || !valid_custom_object(request.object)) return reply('400 Bad Request', {error:'invalid object'});
    const lock = open(controls + '/custom-lock', 'a');
    if (!lock) return reply('503 Service Unavailable', {error:'lock unavailable'});
    if (!lock.lock('xn')) { lock.close(); return reply('429 Too Many Requests', {error:'busy'}); }
    const update = () => {
        const data = load_library();
        if (!data) return reply('503 Service Unavailable', {error:'library unreadable'});
        if (request.revision != data.revision) return reply('409 Conflict', {error:'library changed'});
        const obj = request.object;
        let index = -1;
        for (let i = 0; i < length(data.objects); i++)
            if (data.objects[i].kind == obj.kind && data.objects[i].key == obj.key) index = i;
        if (index >= 0) {
            let identical = true;
            for (let key in keys(obj)) if (data.objects[index][key] !== obj[key]) identical = false;
            if (identical) return reply('200 OK', data);
        }
        const now = time(), last = int(readfile(controls + '/custom-last', 20) || '0');
        if (now >= last && now - last < 2) return reply('429 Too Many Requests', {error:'write rate'});
        if (data.revision >= 4294967295) return reply('409 Conflict', {error:'revision exhausted'});
        if (obj.kind == 'profile' && !length(obj.name)) {
            if (index < 0) return reply('200 OK', data);
            splice(data.objects, index, 1);
        } else if (index < 0) push(data.objects, obj); else data.objects[index] = obj;
        data.revision++;
        const body = sprintf('%J', data), pending = database + '.next';
        if (length(body) > limit || writefile(pending, body) != length(body) ||
            !chmod(pending, 0600) || !rename(pending, database)) return reply('503 Service Unavailable', {error:'save failed'});
        writefile(controls + '/custom-last', '' + now);
        return reply('200 OK', data);
    };
    let result;
    try { result = update(); } catch (e) { result = reply('503 Service Unavailable', {error:'library unavailable'}); }
    unlink(database + '.next');
    lock.close();
    return result;
}
