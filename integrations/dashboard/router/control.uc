import { display_text } from './productivity_schedule.uc';
import { popen, mkdir, rmdir, readfile, writefile, chmod, unlink, stat, rename } from 'fs';

const control_dir = '/tmp/cgdn1-dashboard-control';
// Configuration the device itself acknowledged; replayed after a device restart.
const applied_file = '/etc/cgdn1-productivity/applied.json';
const allowed = {
    profile_apply: {key:[1,8], revision:[0,4294967295], boot:[0,4294967295], expected:[1,100,'text']},
    productivity: { command: [1, 96, 'text'] },
    display: { on: 'bool' }, brightness: { value: [1, 6] }, show_page: { value: [0, 17] },
    rotation: { on: 'bool', seconds: [15, 300] }, protection: { shift: 'shift_sec', dim: [10, 60] },
    test_pattern: { pattern: 'pattern' },
    clock: { style: [0, 3], fields: [0, 31], row: [0, 3], battery: [0, 2], format24: 'bool' },
    pages: { order: 'order', visible: [1, 262143], rotate: [0, 262143], home: [0, 17], return_minutes: [0, 15] },
    smart_pages: { order: 'order', visible: [1, 262143], rotate: [0, 262143], home: [0, 17], return_minutes: [0, 15], sensors: 'sensors' },
    custom_read: { schema: [1, 1], kind: 'custom_kind', key: [0, 19] },
    custom_set: { schema: [1, 1], kind: 'custom_kind', key: [0, 19], revision: [0, 4294967295],
                  boot: [0, 4294967295], seconds: [0, 300], pinned: 'bool' },
    read_pages: {},
    read_lighting: {},
    read_settings: {},
    read_appearance: {},
    oled_timers: { protect_mode: [0, 2], dim_after: [0, 30], sleep_after: [0, 60], touch_wake: 'bool' },
    appearance: {
        profile: [0, 4], clock_font: [0, 3], sensor_font: [0, 3], body_font: [0, 3], diag_font: [0, 3],
        text_size: [0, 2], num_weight: [0, 1], num_style: [0, 1], indicator: [0, 5], icon_style: [0, 1],
        overrides: 'overrides'
    },
    settings: {
        protect_mode: [0, 2], dim_after: [0, 30], sleep_after: [0, 60], touch_wake: 'bool',
        night_start: [0, 23], night_end: [0, 23], pm25_thresh: [15, 50], co2_thresh: [800, 1400],
        notify_on: 'bool', notify_adv: 'bool', notify_wake: 'bool', notify_quiet: 'bool',
        notify_led: 'bool', notify_ttl: [5, 120]
    },
    lighting: { mode: [0, 2], scale: [0, 3], brightness: [10, 100], manual_brightness: [1, 100], color: 'rgb' },
    night: { on: 'bool' },
    snooze: {},
    restore_dismissed: {},
    notify: { title: [0, 48, 'text'], body: [1, 180, 'text'], duration: [5, 120], wake: 'bool', urgent: 'bool' },
    notify_ack: { target: 'hex32_opt', action: 'notify_action' },
};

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

export function valid_widget_layout(x) {
    const capacities = [1,2,2,3,4,3];
    return type(x.name) == 'string' && length(x.name) <= 20 && !match(x.name, /[^ -~]/) &&
        (!length(x.name) || match(x.name, /[^ ]/)) &&
        type(x.widgets) == 'string' && !match(x.widgets, /[^a-z01]/) &&
        type(x.layout) == 'int' && x.layout >= 0 && x.layout < 6 &&
        length(x.widgets) <= capacities[x.layout] &&
        type(x.before) == 'int' && x.before >= 0 && x.before < 18 &&
        type(x.visible) == 'bool' && type(x.rotate) == 'bool' && type(x.home) == 'bool' &&
        (x.visible ? length(x.name) && length(x.widgets) : !x.rotate && !x.home) &&
        (length(x.name) || (!length(x.widgets) && x.layout == 0 && x.before == 8));
}

export function valid_profile(x) {
    if (!display_text(x.name, 0, 20) || (length(x.name) && !match(x.name, /[^ ]/)) || type(x.values) != 'string') return false;
    const ranges = [[800,1400,50], [15,50,5], [1,6,1], [0,17,1], [0,1,1], [0,3,1], [0,16777215,1], [0,1,1], [0,1439,1], [0,1439,1], [0,1,1], [0,1,1], [0,4,1], [0,1,1]];
    const fields = split(x.values, ',');
    if (length(fields) != length(ranges)) return false;
    for (let i = 0; i < length(fields); ++i) {
        if (fields[i] == '-') continue;
        if (!length(x.name) || !match(fields[i], /^(0|[1-9][0-9]{0,7})$/)) return false;
        const v = int(fields[i]), r = ranges[i];
        if (v < r[0] || v > r[1] || (v-r[0]) % r[2]) return false;
    }
    return true;
}

export function mqtt_wire_size(data) {
    return length(sprintf('%J', {
        v: 1, ts: 4294967295, ttl: 15,
        id: '00000000000000000000000000000000', ...data
    }));
}

export function parse_settings(raw, csrf, meta) {
    if (type(raw) != 'string' || length(raw) < 2 || length(raw) > 512 || !unique_flat_keys(raw)) return null;
    let data;
    try { data = json(raw); } catch (error) { return null; }
    if (type(data) != 'object' || type(data.op) != 'string' || !(data.op in allowed)) return null;
    if (csrf != null) {
        if (data.csrf != csrf) return null;
        delete data.csrf;
    }
    let shape = allowed[data.op];
    if (data.kind === 'touch' && (data.op == 'custom_read' || data.op == 'custom_set')) {
        shape = {schema:[1,1], kind:'custom_kind', key:[0,0]};
        if (data.op == 'custom_set') shape = {...shape,revision:[0,4294967295],boot:[0,4294967295],left:[0,4],centre:[0,4],right:[0,4]};
    } else if (data.kind === 'profile' && (data.op == 'custom_read' || data.op == 'custom_set')) {
        shape = {schema:[1,1], kind:'custom_kind', key:[1,8]};
        if (data.op == 'custom_set') {
            if (!valid_profile(data)) return null;
            shape = {...shape, revision:[0,4294967295], boot:[0,4294967295], name:[0,20,'text'], values:[1,100,'text']};
        }
    } else if (data.kind === 'rule' && (data.op == 'custom_read' || data.op == 'custom_set')) {
        shape = {schema:[1,1], kind:'custom_kind', key:[1,8]};
        if (data.op == 'custom_set') shape = {...shape,revision:[0,4294967295],boot:[0,4294967295],enabled:'bool',
            metric:[0,7],compare:[0,1],threshold:'number',hysteresis:'number',duration:[0,3600],wstart:[0,1439],
            wend:[0,1439],cooldown:[60,86400],action:[0,4],param:[0,17]};
    } else if (data.kind === 'led_effect' && (data.op == 'custom_read' || data.op == 'custom_set')) {
        shape = {schema:[1,1], kind:'custom_kind', key:[0,0]};
        if (data.op == 'custom_set') shape = {...shape,revision:[0,4294967295],boot:[0,4294967295],
            source:[0,9],effect:[0,3],period:[2,10],quiet_pct:[0,100]};
    }
    if (data.kind === 'palette' && (data.op == 'custom_read' || data.op == 'custom_set')) {
        shape = { schema:[1,1], kind:'custom_kind', key:[0,9] };
        if (data.op == 'custom_set')
            shape = { ...shape, revision:[0,4294967295], boot:[0,4294967295], rgb:[0,16777215], enabled:'bool' };
    }
    if (data.kind === 'layout' && (data.op == 'custom_read' || data.op == 'custom_set')) {
        shape = { schema:[1,1], kind:'custom_kind', key:[18,19] };
        if (data.op == 'custom_set') {
            if (!valid_widget_layout(data)) return null;
            shape = { ...shape, revision:[0,4294967295], boot:[0,4294967295], name:[0,20,'text'],
                layout:[0,5], widgets:[0,4,'text'], before:[0,17], visible:'bool', rotate:'bool', home:'bool' };
        }
    }
    if (data.kind === 'clock' && (data.op == 'custom_read' || data.op == 'custom_set')) {
        shape = { schema:[1,1], kind:'custom_kind', key:[0,0] };
        if (data.op == 'custom_set')
            shape = { ...shape, revision:[0,4294967295], boot:[0,4294967295], footer:[0,8], show_time:'bool' };
    }
    if (data.op in ['pages', 'smart_pages'] && length(data.order || '') == 18 && 'p_mode' in data) {
        shape = { ...shape, p_mode: [0, 4] };
    } else if (data.op == 'rotation' && 'smart' in data) {
        shape = { ...allowed.rotation, smart: 'bool' };
    } else if (data.op == 'appearance' && 'render_mode' in data) {
        shape = { ...allowed.appearance, render_mode: [0, 2] };
    } else if (data.op == 'protection' && ('shift_on' in data || 'shift_dist' in data)) {
        shape = { ...allowed.protection, shift_on: 'bool', shift_dist: [1, 2] };
    } else if (data.op == 'lighting' && 'regional' in data) {
        shape = { ...allowed.lighting, regional: [0, 7] };
    } else if (data.op == 'notify') {
        shape = { ...allowed.notify };
        if ('persistent' in data) {
            shape.persistent = 'bool';
            if (data.persistent === true) shape.duration = [0, 0];
        }
        if ('led' in data) shape.led = 'bool';
    } else if (data.op == 'settings') {
        shape = { ...allowed.settings };
        if ('night_start_m' in data || 'night_end_m' in data) {
            shape.night_start_m = [0, 59];
            shape.night_end_m = [0, 59];
        }
        if ('pred_on' in data) {
            shape.pred_on = 'bool';
            shape.pred_h = [5, 30];
            shape.n_pred = 'bool';
            shape.n_vent = 'bool';
            shape.n_act = 'bool';
            shape.vent_on = 'bool';
        }
    }
    if (length(keys(data)) != 1 + length(keys(shape))) return null;
    const out = { op: data.op };
    for (let key in shape) {
        const rule = shape[key], value = data[key];
        if (rule == 'bool') {
            if (type(value) != 'bool') return null;
        } else if (rule == 'custom_kind') {
            if (!(value in ['dwell','clock','layout','palette','led_effect','rule','profile','touch'])) return null;
        } else if (rule == 'order') {
            if (type(value) != 'string') return null;
            if (match(value, /^([0-9a-g]{17}|[0-9a-h]{18})$/)) {
                let seen = 0;
                for (let i = 0; i < length(value); i++) {
                    const idx = index('0123456789abcdefgh', substr(value, i, 1));
                    if (idx < 0 || (seen & (1 << idx))) return null;
                    seen |= (1 << idx);
                }
            } else if (match(value, /^[0-9a-d]{14}$/)) {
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
        } else if (rule == 'number') {
            if ((type(value) != 'int' && type(value) != 'double') || value < -10 || value > 5000) return null;
        } else if (rule == 'sensors') {
            if (type(value) != 'string' || !match(value, /^[0-9a-f]{80}([0-9a-f]{4})?$/)) return null;
        } else if (rule == 'rgb') {
            if (type(value) != 'string' || !match(value, /^[0-9a-f]{6}$/)) return null;
        } else if (rule == 'overrides') {
            if (type(value) != 'string' || !match(value, /^[0-4]{17,18}$/)) return null;
        } else if (rule == 'shift_sec') {
            if (type(value) != 'int' || !((value >= 10 && value <= 60) || value == 120)) return null;
        } else if (rule == 'pattern') {
            if (type(value) != 'string' || (value != 'off' && value != 'grayscale')) return null;
        } else if (rule == 'hex32_opt') {
            if (type(value) != 'string' || (length(value) != 0 && !match(value, /^[0-9a-f]{32}$/))) return null;
        } else if (rule == 'notify_action') {
            if (type(value) != 'string' || !(value in ['dismiss', 'snooze'])) return null;
        } else if (out.op == 'productivity' && key == 'command') {
            if (!display_text(value, rule[0], rule[1])) return null;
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
        const max_mask = (1 << len) - 1;
        const max_home = len - 1;
        if (out.visible > max_mask || out.rotate > max_mask || out.home > max_home ||
            !(out.visible & (1 << out.home)) || (out.rotate & ~out.visible) ||
            !(out.visible & 256) || substr(out.order, len - 1, 1) != '8') return null;
    }
    if (out.op == 'custom_set' && out.seconds > 0 && out.seconds < 15) return null;
    if (out.op == 'settings' && 'pred_h' in out && !(out.pred_h in [5, 15, 30])) return null;
    if (out.op == 'lighting' && out.brightness % 5) return null;
    const wire_bytes = mqtt_wire_size(out);
    if (meta) meta.wire_bytes = wire_bytes;
    if (wire_bytes > 512) return null;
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

export function crc32_hex(text) {
    let crc = 0xffffffff;
    for (let i = 0; i < length(text); i++) {
        crc ^= ord(text, i);
        for (let b = 0; b < 8; b++)
            crc = (crc & 1) ? ((crc >> 1) ^ 0xedb88320) : (crc >> 1);
    }
    return sprintf('%08x', (crc ^ 0xffffffff) & 0xffffffff);
}

export function canonical_objects_json(objects) {
    const out = [];
    for (let obj in objects) {
        const sorted = {};
        for (let k in sort(keys(obj))) sorted[k] = obj[k];
        push(out, sorted);
    }
    return sprintf('%J', out);
}

export function validate_backup_doc(raw, validator, require_envelope) {
    if (raw == null) return { ok: false, reason: 'missing', objects: [] };
    if (type(raw) != 'string' || length(raw) > 12288)
        return { ok: false, reason: 'size', objects: [] };
    let data;
    try { data = json(raw); } catch (e) { return { ok: false, reason: 'json', objects: [] }; }
    if (type(data) != 'object') return { ok: false, reason: 'json', objects: [] };
    if (require_envelope && data.format !== 'cgdn1-custom-backup')
        return { ok: false, reason: 'format_mismatch', objects: [] };
    if (data.schema !== 1) return { ok: false, reason: 'schema_mismatch', objects: [] };
    if (type(data.objects) != 'array' || length(data.objects) > 51)
        return { ok: false, reason: 'invalid_objects', objects: [] };
    const expected_crc = crc32_hex(canonical_objects_json(data.objects));
    if (require_envelope || 'checksum' in data) {
        if (type(data.checksum) != 'string' || data.checksum !== expected_crc)
            return { ok: false, reason: 'checksum_mismatch', objects: [] };
    }
    // Structural faults refuse the document; an object that merely fails the content validator is
    // skipped (restoration has always restored the rest), and counted.
    const seen = {};
    const kept = [];
    let skipped = 0;
    for (let obj in data.objects) {
        if (type(obj) != 'object' || type(obj.kind) != 'string' || type(obj.key) != 'int')
            return { ok: false, reason: 'invalid_object', objects: [] };
        const id = obj.kind + '/' + obj.key;
        if (id in seen) return { ok: false, reason: 'duplicate_id', objects: [] };
        seen[id] = true;
        if (validator && !validator(obj)) { skipped++; continue; }
        push(kept, obj);
    }
    return { ok: true, reason: 'ok', schema: 1, checksum: expected_crc, objects: kept, skipped };
}

export function inspect_applied(validator, path) {
    const file = path || applied_file;
    const raw = readfile(file, 12289);
    if (raw == null) return stat(file) ? { ok: false, reason: 'unreadable', objects: [] }
                                       : { ok: true, reason: 'empty', schema: 1, checksum: crc32_hex('[]'), objects: [] };
    return validate_backup_doc(raw, validator, false);
}

export function load_applied() {
    const res = inspect_applied(null, applied_file);
    return res.ok ? res.objects : [];
}

// Best effort: a failure here never changes the result of the command itself,
// and never overwrites a corrupt or future-schema applied.json.
function remember_applied(data) {
    try {
        const existing = inspect_applied(null, applied_file);
        if (!existing.ok) return;
        let object = {};
        for (let key in data) if (!(key in ['op', 'revision', 'boot'])) object[key] = data[key];
        // Order is kept so an interrupted restoration can resume by position.
        const removed = object.kind == 'profile' && !length(object.name);
        let objects = [], found = false;
        for (let item in existing.objects) {
            if (!(item.kind == object.kind && item.key === object.key)) push(objects, item);
            else { found = true; if (!removed) push(objects, object); }
        }
        if (!found && !removed) push(objects, object);
        const checksum = crc32_hex(canonical_objects_json(objects));
        const body = sprintf('%J', { schema: 1, checksum, objects });
        if (length(body) > 12288 || body == readfile(applied_file, 12289)) return;
        const pending = applied_file + '.next';
        if (writefile(pending, body) == length(body) && chmod(pending, 0600))
            rename(pending, applied_file);
        unlink(pending);
    } catch (e) { /* Restoration is optional. */ }
}

const PAGES_COMPACT_MAP = {
    p: 'page', h: 'home', vi: 'visible', ro: 'rotate', rm: 'return_minutes',
    o: 'order', st: 'style', f: 'fields', rw: 'row', b: 'battery',
    f2: 'format24', rn: 'rotation_on', sc: 'seconds', sh: 'shift', dm: 'dim',
    s: 'sensors', ef: 'effective', pm: 'p_mode', sg: 'storage', ng: 'night',
    rs: 'reason', ds: 'dismissed', sn: 'snoozed_pages'
};

export function expand_pages_result(ack) {
    if (type(ack) != 'object' || type(ack.o) != 'string' || ('order' in ack))
        return ack;
    const out = {};
    for (let k in keys(ack)) {
        const mapped = PAGES_COMPACT_MAP[k];
        out[mapped ? mapped : k] = ack[k];
    }
    return out;
}

// One validated command at a time through the device's acknowledged transport.
export function dispatch(data) {
    // Allow a small NTP skew while keeping a short, device-enforced lease.
    const id = random_id(), ts = time() - 3;
    if (!id || ts < 1704067200) return reply('503 Service Unavailable', { error: 'clock or id' });
    const body = sprintf('%J', { v: 1, ts, ttl: 15, id, ...data });
    if (length(body) > 512) return reply('413 Payload Too Large', { error: 'wire size', bytes: length(body), limit: 512 });
    const lock = control_dir + '/pending';
    const stale = stat(lock);
    if (stale && time() - int(stale.mtime) > 12) {
        unlink(lock + '/command');
        rmdir(lock);
    }
    if (!mkdir(lock, 0700)) return reply('429 Too Many Requests', { error: 'busy' });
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
                const raw_ack = json(result);
                if (raw_ack.v == 1 && raw_ack.id == id && raw_ack.op == data.op && raw_ack.ts >= ts && raw_ack.ts <= time() + 5 &&
                    raw_ack.status in ['applied', 'partial', 'blocked', 'accepted', 'replayed_or_busy']) {
                    const ack = expand_pages_result(raw_ack);
                    if (ack.status == 'applied' && type(ack.order) == 'string')
                        writefile(control_dir + '/state', sprintf('%J', ack));
                    if (ack.status == 'applied' && data.op == 'custom_set') remember_applied(data);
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

export function control_response(method, path, origin) {
    if (readfile(control_dir + '/enabled', 2) != '1\n') return reply('405 Method Not Allowed', { error: 'disabled' });
    const csrf = readfile(control_dir + '/csrf', 33);
    if (type(csrf) != 'string' || !match(csrf, /^[0-9a-f]{32}$/))
        return reply('503 Service Unavailable', { error: 'unavailable' });
    if (method == 'GET' && path == '/api/v1/control/session')
        return reply('200 OK', { csrf });
    if (method == 'GET' && path == '/api/v1/control/state') {
        const cached = readfile(control_dir + '/state', 1025);
        try { return reply('200 OK', cached ? expand_pages_result(json(cached)) : {}); }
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
    const meta = {};
    const data = parse_settings(raw, csrf, meta);
    if (data == null) {
        if (meta.wire_bytes && meta.wire_bytes > 512)
            return reply('413 Payload Too Large', { error: 'wire size', bytes: meta.wire_bytes, limit: 512 });
        return reply('400 Bad Request', { error: 'operation or arguments' });
    }
    return dispatch(data);
}

export function action_response(method, origin, cache_dir) {
    if (method != 'POST') return reply('405 Method Not Allowed', { error: 'method' });
    const csrf = readfile(control_dir + '/csrf', 33);
    if (type(csrf) != 'string' || !match(csrf, /^[0-9a-f]{32}$/))
        return reply('503 Service Unavailable', { error: 'unavailable' });
    if (getenv('HTTP_ORIGIN') != origin) return reply('403 Forbidden', { error: 'origin' });
    const len = getenv('CONTENT_LENGTH') || '';
    if (getenv('HTTP_TRANSFER_ENCODING') || !match(len, /^[0-9]{1,3}$/) || int(len) < 2 || int(len) > 256)
        return reply('413 Payload Too Large', { error: 'size' });
    if (getenv('CONTENT_TYPE') != 'application/json') return reply('415 Unsupported Media Type', { error: 'type' });
    const raw = readfile('/dev/stdin', int(len));
    if (type(raw) != 'string' || length(raw) != int(len) || !unique_flat_keys(raw))
        return reply('400 Bad Request', { error: 'body' });
    let env;
    try { env = json(raw); } catch (e) { return reply('400 Bad Request', { error: 'json' }); }
    if (type(env) != 'object' || env.csrf != csrf) return reply('403 Forbidden', { error: 'token' });
    const now = time();
    if (!(env.cmd in ['start', 'finish', 'cancel'])) return reply('400 Bad Request', { error: 'cmd' });
    const types = ['vent_start', 'vent_end', 'purifier_start', 'purifier_end', 'source_reduced', 'other'];
    let cur_act = null;
    try { const t = readfile(control_dir + '/action.json', 2048); cur_act = t ? json(t) : null; } catch (e) {}
    let indoor = null;
    try { const t = readfile(cache_dir + '/indoor', 700); const j = t ? json(t) : null; if (j && now - j.ts < 180) indoor = j.value; } catch (e) {}

    let next_act;
    if (env.cmd == 'start') {
        if (!(env.type in types) || length(keys(env)) != 3) return reply('400 Bad Request', { error: 'type' });
        const id = random_id();
        if (!id) return reply('503 Service Unavailable', { error: 'id' });
        const baseline = {};
        if (indoor) {
            for (let k in ['co2', 'pm25', 'pm10', 'temp', 'rh']) {
                if (indoor[k] != null) baseline[k] = indoor[k];
            }
        }
        next_act = { id, type: env.type, origin: 'manual', active: true, start_ts: now, ended_ts: null, baseline, outcome: 'Tracking' };
    } else {
        if (length(keys(env)) != 2 || !cur_act || !cur_act.active) return reply('400 Bad Request', { error: 'no_active_action' });
        next_act = {
            ...cur_act,
            active: false,
            ended_ts: now,
            end_readings: indoor || {},
            outcome: env.cmd == 'cancel' ? 'Cancelled' : 'Finished'
        };
    }
    writefile(control_dir + '/action.json', sprintf('%J', next_act));
    const pkt = { v: 1, ts: now, id: next_act.id, cmd: env.cmd, type: next_act.type, origin: 'manual', start_ts: next_act.start_ts };
    if (!next_act.active && next_act.ended_ts) pkt.end_ts = next_act.ended_ts;
    if (next_act.baseline) {
        if (next_act.baseline.co2 != null) pkt.base_co2 = next_act.baseline.co2;
        if (next_act.baseline.pm25 != null) pkt.base_pm25 = next_act.baseline.pm25;
        if (next_act.baseline.pm10 != null) pkt.base_pm10 = next_act.baseline.pm10;
        if (next_act.baseline.temp != null) pkt.base_temp = next_act.baseline.temp;
        if (next_act.baseline.rh != null) pkt.base_rh = next_act.baseline.rh;
    }
    const lock = control_dir + '/pending';
    if (mkdir(lock, 0700)) {
        try {
            if (writefile(lock + '/action', sprintf('%J', pkt))) {
                const p = popen('/bin/sh /usr/share/cgdn1-dashboard/router/control.sh --action', 'r');
                if (p) p.close();
            }
            unlink(lock + '/action');
        } catch (e) {}
        rmdir(lock);
    }
    return reply('200 OK', { ok: true, action: next_act });
}
