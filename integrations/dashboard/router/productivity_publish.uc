import { read_schedule } from './productivity_store.uc';
import { agenda } from './productivity_schedule.uc';

const now = time();
if (now < 1704067200) exit(1);
const data = read_schedule();
if (!data) exit(1);
const events = agenda(data.definitions, now, 4);
for (let index = 0; index < 4; index++) {
    const entry = events[index];
    const payload = sprintf('%J', { v: 1, ts: now, index, ...(entry || {}) });
    if (length(payload) > 512) exit(1);
    print(payload + '\n');
}
