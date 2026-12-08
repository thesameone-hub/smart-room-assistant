import { chmod, open, readfile, rename, stat, unlink, writefile } from 'fs';
import { agenda, validate_definition } from './productivity_schedule.uc';

const path = '/etc/cgdn1-productivity';
const database = path + '/schedule.json';
const controls = '/tmp/cgdn1-dashboard-control';
const max_definitions = 24;
const max_store = 12288;
const reply = (status, data) => [status, 'application/json; charset=utf-8', sprintf('%J', data)];

export function read_schedule() {
    let value;
    try {
        const raw = readfile(database, max_store + 1);
        if (raw == null)
            return stat(database) ? null : { v: 1, revision: 0, next: 1, definitions: [] };
        if (length(raw) > max_store) return null;
        value = json(raw);
    } catch (error) { return null; }
    if (type(value) != 'object' || value.v != 1 || type(value.revision) != 'int' || value.revision < 0 ||
        type(value.next) != 'int' || value.next < 1 || value.next > 99999999 ||
        type(value.definitions) != 'array' || length(value.definitions) > max_definitions) return null;
    let seen = {};
    for (let item in value.definitions) {
        if (!validate_definition(item) || item.id >= value.next || ('' + item.id) in seen) return null;
        seen['' + item.id] = true;
    }
    return value;
}

function snapshot(data) {
    const now = time();
    return { ...data, ts: now, upcoming: agenda(data.definitions, now, 16) };
}

export function schedule_response(method, origin) {
    if (readfile(path + '/enabled', 2) != '1\n') return reply('503 Service Unavailable', { error: 'scheduler unavailable' });
    if (method == 'GET') {
        const data = read_schedule();
        return data ? reply('200 OK', snapshot(data)) : reply('503 Service Unavailable', { error: 'schedule unreadable' });
    }
    if (method != 'POST') return reply('405 Method Not Allowed', { error: 'method' });
    if (getenv('HTTP_ORIGIN') != origin || readfile(controls + '/enabled', 2) != '1\n')
        return reply('403 Forbidden', { error: 'origin or controls disabled' });
    const csrf = readfile(controls + '/csrf', 33);
    const len = getenv('CONTENT_LENGTH') || '';
    if (getenv('HTTP_TRANSFER_ENCODING') || !match(len, /^[0-9]{1,3}$/) || int(len) < 2 || int(len) > 512)
        return reply('413 Payload Too Large', { error: 'size' });
    if (getenv('CONTENT_TYPE') != 'application/json') return reply('415 Unsupported Media Type', { error: 'type' });
    let request;
    try {
        const raw = readfile('/dev/stdin', int(len));
        if (!raw || length(raw) != int(len)) return reply('400 Bad Request', { error: 'body' });
        request = json(raw);
    } catch (error) { return reply('400 Bad Request', { error: 'json' }); }
    if (!csrf || !match(csrf, /^[0-9a-f]{32}$/) || request?.csrf != csrf)
        return reply('403 Forbidden', { error: 'token' });
    const lock = open(controls + '/schedule-lock', 'a');
    const pending = database + '.next';
    if (!lock) return reply('503 Service Unavailable', { error: 'schedule lock unavailable' });
    if (!lock.lock('xn')) {
        lock.close();
        return reply('429 Too Many Requests', { error: 'schedule is busy' });
    }
    const update = () => {
        let data = read_schedule();
        if (!data) return reply('503 Service Unavailable', { error: 'schedule unreadable' });
        if (request.revision != data.revision) return reply('409 Conflict', snapshot(data));
        if (length(keys(request)) != 4) return reply('400 Bad Request', { error: 'arguments' });
        const now = time();
        const last = int(readfile(controls + '/schedule-last', 20) || '0');
        if (now >= last && now - last < 2) return reply('429 Too Many Requests', { error: 'schedule write rate' });
        if (request.op == 'delete' && type(request.id) == 'int') {
            const old_count = length(data.definitions);
            data.definitions = filter(data.definitions, item => item.id != request.id);
            if (length(data.definitions) == old_count) return reply('404 Not Found', { error: 'definition' });
        } else if (request.op == 'save' && type(request.item) == 'object' && type(request.item.id) == 'int') {
            const adding = request.item.id == 0;
            const item = validate_definition({ ...request.item, id: adding ? data.next : request.item.id });
            if (!item) return reply('400 Bad Request', { error: 'invalid reminder or alarm' });
            if (adding) {
                if (length(data.definitions) >= max_definitions || data.next >= 99999999)
                    return reply('409 Conflict', { error: 'schedule is full', ...snapshot(data) });
                push(data.definitions, item);
                data.next++;
            } else {
                let found = false;
                for (let i = 0; i < length(data.definitions); i++) {
                    if (data.definitions[i].id != item.id) continue;
                    data.definitions[i] = item;
                    found = true;
                }
                if (!found) return reply('404 Not Found', { error: 'definition' });
            }
        } else {
            return reply('400 Bad Request', { error: 'operation' });
        }
        data.revision++;
        const body = sprintf('%J', data);
        if (length(body) > max_store || writefile(pending, body) != length(body) || !chmod(pending, 0600) || !rename(pending, database))
            return reply('503 Service Unavailable', { error: 'schedule could not be stored' });
        writefile(controls + '/schedule-last', '' + now);
        return reply('200 OK', snapshot(data));
    };
    let response;
    try { response = update(); }
    catch (error) { response = reply('503 Service Unavailable', { error: 'schedule unavailable' }); }
    unlink(pending);
    lock.close();
    return response;
}
