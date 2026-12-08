const assert = require("node:assert/strict");
require("../../integrations/dashboard/dashboard-shell.js");
const { route, health, historyRow, verdict, bannerFor, VIEWS, SWATCHES } = globalThis.Cgdn1Shell;

// Every earlier address still opens the matching destination.
const places = { overview: "home", insights: "home", weather: "home", productivity: "activity", history: "history",
  pages: "screens", display: "display", lighting: "lighting", system: "system", infrastructure: "system",
  settings: "settings", notifications: "settings" };
for (const [hash, destination] of Object.entries(places)) {
  assert.equal(route(`#${hash}`).destination, destination, hash);
  assert.ok(VIEWS.includes(`#${hash}`), hash);
}
assert.equal(route("#nonsense").active, "#overview");
assert.deepEqual(route("#infrastructure").views, ["#system", "#infrastructure"]);
// Retired aliases still land on the right view.
assert.equal(route("#screens").active, "#pages");
assert.equal(route("#health").active, "#system");
assert.equal(route("#activity").destination, "activity");
assert.equal(SWATCHES.length, 6);

const now = 10000;
const fresh = data => ({ state: "fresh", sample_at: now - 5, received_at: now - 5, data });
const healthy = { generated_at: now, broker_connected: true, status: fresh({ state: "online", fw: "0.9.0" }),
  indoor: fresh({}), weather: fresh({}), aqi: fresh({}), transmission: fresh({ avail: true, active: 0 }),
  nas: fresh({ mounted: true, disk_ok: true, used_pct: 40, power: "standby" }),
  backup: fresh({ state: "completed", r_ok: 4, r_total: 4 }), network: fresh({}), routers: fresh({ online: 4, total: 4 }) };
const rows = snapshot => Object.fromEntries(health(snapshot).map(row => [row.key, row]));

assert.equal(verdict(health(healthy)).level, "good");
assert.equal(bannerFor(healthy), null);
assert.equal(rows(healthy).nas.word, "Sleeping");

const unreachable = health(null);
assert.equal(unreachable.length, 1);
assert.equal(unreachable[0].level, "bad");
assert.match(bannerFor(null).text, /cannot be reached/);

const offline = { ...healthy, status: { ...fresh({ state: "offline" }), received_at: now - 600 } };
assert.equal(rows(offline).device.word, "Offline");
assert.match(rows(offline).device.detail, /10 min ago/);
assert.match(rows(offline).device.help, /USB power/);
assert.match(bannerFor(offline).text, /offline/);

// A lost broker means the device state is unknown, not offline.
const broken = { ...healthy, broker_connected: false };
assert.equal(rows(broken).broker.level, "bad");
assert.equal(rows(broken).device.level, "unknown");

const stale = { ...healthy, indoor: { state: "stale", sample_at: now - 400, data: {} } };
assert.equal(rows(stale).indoor.level, "warn");
assert.equal(bannerFor(stale).level, "warn");

const faults = { ...healthy, nas: fresh({ mounted: false }), routers: fresh({ online: 3, total: 4 }),
  backup: { state: "missing", data: null } };
assert.equal(rows(faults).nas.level, "bad");
assert.equal(rows(faults).network.level, "warn");
assert.equal(rows(faults).backup.word, "No data yet");
assert.equal(verdict(health(faults)).level, "bad");

assert.equal(historyRow(null).level, "unknown");
assert.equal(historyRow({ disk: {} }).word, "Memory only");
assert.equal(historyRow({ disk: { policy: "awake", last: { ok: false } } }).level, "bad");
assert.equal(historyRow({ disk: { policy: "awake", last: { ok: true } } }).word, "Saved to disk");
const { restoreRow } = globalThis.Cgdn1Shell;
assert.equal(restoreRow(null), null);
assert.equal(restoreRow({ outcome: "restored", restored: 3, total: 3 }).level, "good");
assert.equal(restoreRow({ outcome: "conflict", restored: 1, total: 3 }).level, "warn");
console.log("V0.9 shell routing and health model passed.");
