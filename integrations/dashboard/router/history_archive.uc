// Copies day files between tmpfs and the disk archive. Callers must first confirm that the
// target drive is mounted and already spinning (see history_archive.sh).
//
// Usage: ucode history_archive.uc flush   <live> <restored> <disk> <retention>
//        ucode history_archive.uc restore <live> <restored> <disk> <retention>
import { writefile, rename } from 'fs';
import { list_days, load_day, save_day, merge_days, prune, retention_days, load_cuts, apply_cuts } from './history_store.uc';

const [mode, live, restored, disk, requested, cuts_path] = ARGV;
const cuts = load_cuts(cuts_path);
const keep = retention_days(int(requested || '0'));
const now = time();
const oldest = int(now / 86400) - keep + 1;
const result = { v: 1, mode, ts: now, ok: true, days: 0, written: 0, rejected: 0, removed: 0 };

if (mode == 'restore') {
    // Disk content is staged separately so the collector's live files are never rewritten.
    for (let day in list_days(disk)) {
        if (day < oldest || day > int(now / 86400)) continue;
        const doc = load_day(disk, day);
        if (!doc) {
            result.rejected++;
            continue;
        }
        apply_cuts(doc, cuts);
        if (save_day(restored, doc)) result.written++;
        else result.ok = false;
    }
    prune(restored, now, keep);
    result.days = length(list_days(restored));
} else if (mode == 'flush') {
    const wanted = {};
    // Disk days are revisited so that a deletion also reaches files with no live copy.
    for (let dir in [live, restored, disk])
        for (let day in list_days(dir))
            if (day >= oldest) wanted['' + day] = day;
    for (let key in keys(wanted)) {
        const day = wanted[key];
        const stored = load_day(disk, day);
        // Captured now: merging and deletion modify the loaded document in place.
        const original = stored ? sprintf('%J', stored) : null;
        const merged = merge_days(merge_days(load_day(live, day), load_day(restored, day)), stored);
        if (!merged) {
            result.rejected++;
            continue;
        }
        // Deleted categories are removed from the disk copy as well.
        apply_cuts(merged, cuts);
        // Skip unchanged days to keep disk writes to a minimum.
        if (original == sprintf('%J', merged)) continue;
        if (save_day(disk, merged)) result.written++;
        else result.ok = false;
    }
    result.removed = prune(disk, now, keep);
    prune(restored, now, keep);
    result.days = length(list_days(disk));
} else {
    exit(2);
}

const status = restored + '/status.json';
writefile(status + '.new', sprintf('%J', result));
rename(status + '.new', status);
exit(result.ok ? 0 : 1);
