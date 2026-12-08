// Calendar math is independent of the host's timezone. Offsets are explicit
// fixed minutes east of UTC. Weekdays are Sunday bit 0 through Saturday bit 6.
const day_seconds = 86400;
const clock_floor = 1704067200;
const clock_ceiling = 2147483647;
const integer = (v, low, high) => type(v) == 'int' && v >= low && v <= high;
export function display_text(v, min, max) {
    if (type(v) != 'string' || length(v) < min || length(v) > max) return false;
    let nonblank = false;
    for (let i = 0; i < length(v); i++) {
        const byte = ord(v, i);
        if (byte < 32 || byte > 126) return false;
        if (byte != 32) nonblank = true;
    }
    return min == 0 || nonblank;
}

export function validate_definition(item) {
    if (type(item) != 'object' || length(keys(item)) != 11 ||
        !integer(item.id, 1, 99999999) || !display_text(item.title, 1, 24) || !display_text(item.body, 0, 48) ||
        (!(item.kind in ['alarm', 'reminder']) && !(type(item.kind) == 'string' && match(item.kind, /^profile[1-8]$/))) || !(item.repeat in ['once', 'daily', 'weekly', 'weekdays', 'interval']) ||
        !integer(item.start, clock_floor, clock_ceiling) || !integer(item.offset, -720, 840) ||
        !integer(item.days, 0, 127) || !integer(item.interval, 0, 10080) ||
        type(item.enabled) != 'bool' || !(item.end == 0 || integer(item.end, item.start, clock_ceiling))) return null;
    if (item.repeat == 'interval' && item.interval < 15) return null;
    if (item.repeat == 'weekdays' && !item.days) return null;
    return item;
}

export function next_occurrence(item, after) {
    if (!item.enabled || after > clock_ceiling) return null;
    let due = null;
    if (item.repeat == 'once') {
        due = item.start >= after ? item.start : null;
    } else if (item.repeat in ['daily', 'weekly', 'interval']) {
        const step = item.repeat == 'interval' ? item.interval * 60 :
                     (item.repeat == 'weekly' ? 7 * day_seconds : day_seconds);
        const distance = max(0, after - item.start);
        due = item.start + int((distance + step - 1) / step) * step;
    } else {
        const shift = item.offset * 60;
        const local_start = item.start + shift;
        const anchor = max(item.start, after) + shift;
        const day = int(anchor / day_seconds);
        for (let ahead = 0; ahead < 8; ahead++) {
            const candidate_day = day + ahead;
            const weekday = (candidate_day + 4) % 7;
            const candidate = candidate_day * day_seconds + local_start % day_seconds - shift;
            if ((item.days & (1 << weekday)) && candidate >= max(after, item.start)) {
                due = candidate;
                break;
            }
        }
    }
    return due != null && due <= clock_ceiling - 300 && (!item.end || due <= item.end) ? due : null;
}

export function agenda(definitions, now, limit) {
    if (now < clock_floor) return [];
    let items = [];
    for (let item in definitions) {
        let due = next_occurrence(item, now);
        for (let i = 0; i < limit && due != null && due < now + 172800; i++) {
            push(items, { id: 'd' + item.id + '-' + due, due, expires: due + 300,
                          title: item.title, body: item.body, kind: item.kind });
            due = next_occurrence(item, due + 1);
        }
    }
    sort(items, (left, right) => left.due - right.due || (left.id < right.id ? -1 : 1));
    return slice(items, 0, limit);
}
