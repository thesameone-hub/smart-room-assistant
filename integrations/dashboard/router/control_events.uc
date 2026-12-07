import { open, readfile, writefile, rename, unlink } from 'fs';

const state = '/tmp/cgdn1-dashboard-control/notification';
const pending = '/tmp/cgdn1-dashboard-control/pending';
const receipt = '/tmp/cgdn1-dashboard-control/receipt';
const stream = open('/dev/stdin', 'r');
let line;
while ((line = stream.read('line')) != null) {
    // Broker message_size_limit is 512 bytes (plus one trailing newline = 513).
    if (length(line) > 513) continue;
    try {
        const msg = json(line);
        if (type(msg) != 'object' || msg.v != 1 || type(msg.id) != 'string' ||
            !match(msg.id, /^[0-9a-f]{32}$/) || type(msg.ts) != 'int' ||
            time() - msg.ts > 180 || msg.ts > time() + 5)
            continue;
        if (msg.status in ['applied', 'partial', 'blocked', 'accepted', 'replayed_or_busy']) {
            const request = readfile(pending + '/command', 513);
            if (!request) continue;
            const command = json(request);
            if (command.id != msg.id || command.op != msg.op || command.ts > msg.ts) continue;
            if (writefile(receipt + '.next', line) && !rename(receipt + '.next', receipt))
                unlink(receipt + '.next');
        } else if (msg.response in ['displayed', 'completed', 'dismissed', 'snoozed', 'expired_before_display', 'cleared', 'dropped']) {
            writefile(state + '.next', sprintf('%J', msg));
            rename(state + '.next', state);
        }
    } catch (error) { /* Keep the last confirmed receipt. */ }
}
