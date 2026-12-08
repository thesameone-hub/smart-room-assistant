// Reapplies acknowledged customizations to a device that restarted.
// The device's custom revision is 0 only on a fresh boot that nothing has changed, so a
// newer change from any client always wins. An interrupted pass resumes only when the
// device still shows the exact boot and revision this script left behind.
import { readfile, writefile, chmod } from 'fs';
import { dispatch, parse_settings, inspect_applied, validate_backup_doc, crc32_hex, canonical_objects_json } from './control.uc';
import { valid_custom_object } from './custom_library.uc';

const report = '/tmp/cgdn1-dashboard-control/restore.json';

function command(fields) {
    const data = parse_settings(sprintf('%J', fields), null);
    if (!data) return null;
    for (let attempt = 0; attempt < 3; attempt++) {
        sleep(attempt ? 5000 : 2500);
        const result = dispatch(data);
        if (substr(result[0], 0, 3) == '429') continue;
        if (substr(result[0], 0, 3) != '200') return null;
        try { return json(result[2]); } catch (e) { return null; }
    }
    return null;
}

function load_source(file_path) {
    if (!file_path) return inspect_applied(valid_custom_object, null);
    const raw = readfile(file_path, 12289);
    return validate_backup_doc(raw, valid_custom_object, true);
}

function object_diff(desired, live) {
    const changes = {};
    for (let k in desired) {
        if (k in ['schema', 'kind', 'key']) continue;
        if (live[k] !== desired[k]) changes[k] = { current: live[k], target: desired[k] };
    }
    return changes;
}

function export_backup(out_path) {
    const src = inspect_applied(valid_custom_object, null);
    if (!src.ok) return sprintf('%J', { ok: false, reason: src.reason });
    const env = {
        format: 'cgdn1-custom-backup',
        schema: 1,
        exported_at: time(),
        checksum: crc32_hex(canonical_objects_json(src.objects)),
        objects: src.objects,
    };
    const body = sprintf('%J', env);
    if (out_path) {
        if (length(body) > 12288 || writefile(out_path, body) != length(body) || !chmod(out_path, 0600))
            return sprintf('%J', { ok: false, reason: 'write_failed' });
        return sprintf('%J', { ok: true, count: length(src.objects), checksum: env.checksum });
    }
    return body;
}

function dry_run(file_path) {
    const src = load_source(file_path);
    if (!src.ok) return sprintf('%J', { ok: false, reason: src.reason });
    if (readfile('/tmp/cgdn1-dashboard-control/enabled', 2) != '1\n')
        return sprintf('%J', { ok: false, reason: 'disabled' });
    const diff = [];
    for (let obj in src.objects) {
        const live = command({ op: 'custom_read', schema: 1, kind: obj.kind, key: obj.key });
        if (live?.status != 'applied') {
            push(diff, { kind: obj.kind, key: obj.key, action: 'unreachable' });
            continue;
        }
        const changes = object_diff(obj, live);
        push(diff, {
            kind: obj.kind, key: obj.key,
            action: length(keys(changes)) ? 'update' : 'unchanged',
            changes,
        });
    }
    return sprintf('%J', { ok: true, dry_run: true, schema: src.schema, checksum: src.checksum, diff });
}

function run() {
    // Opt-in is enforced by the init script (control enabled AND /etc/cgdn1-dashboard-control/restore).
    if (readfile('/tmp/cgdn1-dashboard-control/enabled', 2) != '1\n') return 'disabled';
    const src = inspect_applied(valid_custom_object, null);
    if (!src.ok) {
        writefile(report, sprintf('%J', { ts: time(), outcome: src.reason, restored: 0, skipped: 0, total: 0 }));
        return src.reason;
    }
    const objects = src.objects;
    if (!length(objects)) return 'nothing';
    const probe = command({ op: 'custom_read', schema: 1, kind: 'clock', key: 0 });
    if (probe?.status != 'applied' || type(probe.boot) != 'int') return 'unreachable';
    let previous = null;
    try { previous = json(readfile(report, 512) || 'null'); } catch (e) {}
    const resume = previous?.outcome == 'incomplete' && previous.boot === probe.boot &&
        previous.revision === probe.revision && previous.total === length(objects);
    if (probe.revision !== 0 && !resume) return 'unchanged';
    let revision = probe.revision, restored = resume ? previous.restored : 0;
    let skipped = resume ? previous.skipped : 0, outcome = null;
    const attempts = resume ? previous.attempts + 1 : 1;
    for (let i = restored + skipped; i < length(objects); i++) {
        const ack = command({ op: 'custom_set', ...objects[i], revision, boot: probe.boot });
        if (ack?.status == 'applied') { revision = ack.revision; restored++; }
        else if (ack?.status == 'blocked' && ack.reason != 'conflict') skipped++;
        else { outcome = ack?.status == 'blocked' ? 'conflict' : 'incomplete'; break; }
    }
    outcome ??= skipped ? 'partial' : 'restored';
    // A command the device never answers must not be retried forever.
    if (outcome == 'incomplete' && attempts >= 3) outcome = 'stopped';
    writefile(report, sprintf('%J', { ts: time(), outcome, restored, skipped, total: length(objects),
        boot: probe.boot, revision, attempts }));
    return outcome;
}

const mode = ARGV[0] || '';
if (mode == '--export') print(export_backup(ARGV[1] || null), '\n');
else if (mode == '--validate') {
    const res = load_source(ARGV[1] || null);
    print(sprintf('%J', { ok: res.ok, reason: res.reason, count: length(res.objects), checksum: res.checksum || null }), '\n');
} else if (mode == '--dry-run') print(dry_run(ARGV[1] || null), '\n');
else print(run(), '\n');
