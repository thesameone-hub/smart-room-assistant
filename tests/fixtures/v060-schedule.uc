import { agenda, next_occurrence, validate_definition } from '../../integrations/dashboard/router/productivity_schedule.uc';

const jan_1 = 1704067200;
let base = { id: 1, title: 'Stretch', body: '', kind: 'reminder', repeat: 'once', offset: 330,
             start: jan_1 + 1200, end: 0, days: 0, interval: 0, enabled: true };
assert(validate_definition(base) != null);
assert(validate_definition({ ...base, kind:'profile8' }) != null);
assert(validate_definition({ ...base, kind:'profile9' }) == null);
assert(agenda([{ ...base, kind:'profile2' }], jan_1, 1)[0].kind == 'profile2');
const max_title = '123456789012345678901234';
const max_body = max_title + max_title;
assert(validate_definition({ ...base, title: ' !~ ', body: '' }) != null);
assert(validate_definition({ ...base, title: max_title, body: max_body }) != null);
assert(validate_definition({ ...base, title: max_title + 'X' }) == null);
assert(validate_definition({ ...base, body: max_body + 'X' }) == null);
assert(validate_definition({ ...base, kind: 'alarm', title: ' ' }) == null);
const invalid = ['\nstart', 'end\n', 'a\nb', 'a\rb', 'a\r\nb', 'a\tb', 'a\x00b', 'a\x01b', 'a\x1fb', 'a\x7fb', 'caf\u00e9'];
for (let i = 0; i < length(invalid); i++) {
    assert(validate_definition({ ...base, body: invalid[i] }) == null);
    assert(validate_definition({ ...base, title: invalid[i] }) == null);
    assert(validate_definition({ ...base, kind: 'alarm', title: invalid[i] }) == null);
}
assert(validate_definition({ ...base, repeat: 'weekdays', days: 0 }) == null);
assert(next_occurrence(base, jan_1) == base.start);
assert(next_occurrence(base, base.start + 1) == null);
assert(next_occurrence({ ...base, repeat: 'daily' }, base.start + 1) == base.start + 86400);
assert(next_occurrence({ ...base, repeat: 'weekly' }, base.start + 1) == base.start + 7 * 86400);
assert(next_occurrence({ ...base, repeat: 'interval', interval: 15 }, base.start + 901) == base.start + 1800);
assert(next_occurrence({ ...base, repeat: 'daily', end: base.start }, base.start + 1) == null);
assert(next_occurrence({ ...base, enabled: false }, jan_1) == null);
// Monday 00:30 local is still Sunday in UTC for UTC+05:30.
const overnight = jan_1 + 19 * 3600;
const weekly_monday = { ...base, start: overnight, repeat: 'weekdays', days: 1 << 1 };
assert(next_occurrence(weekly_monday, overnight) == overnight + 6 * 86400);
assert(length(agenda([base], 0, 4)) == 0);
assert(length(agenda([base], base.start + 1, 4)) == 0);
const list = agenda([{ ...base, repeat: 'interval', interval: 15 }], jan_1, 4);
assert(length(list) == 4 && list[0].id == 'd1-' + base.start && list[0].expires == base.start + 300);
print('V0.6 scheduler recurrence fixtures passed\n');
