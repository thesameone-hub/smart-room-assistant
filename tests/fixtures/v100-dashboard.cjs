// B1 host checks for the connection model, brightness store, command errors and
// action-bar rule. Replies are mocks: nothing here talks to a Router or device.
const assert = require("node:assert/strict");
globalThis.window = globalThis;
require("../../integrations/dashboard/dashboard-shell.js");
require("../../integrations/dashboard/dashboard-settings.js");
const { connection, createTransport, health, setDirty } = globalThis.Cgdn1Shell;
const { createBrightness } = globalThis.Cgdn1Settings;

// Connection: one answer, and only "online" unlocks controls.
const snap = (state, extra = {}) => ({ broker_connected: true, status: { data: { state, fw: "0.9.0" } }, ...extra });
const cases = [
  [undefined, "pending", "connecting"], [null, "ok", "unavailable"],
  [snap("online", { broker_connected: false }), "ok", "unavailable"], [snap("offline"), "ok", "offline"],
  [{ broker_connected: true }, "ok", "connecting"], [snap("online"), "pending", "connecting"],
  [snap("online"), "failed", "unavailable"], [snap("online"), "ok", "online"],
  [snap("online", { fixture: true }), "ok", "sample"],
];
for (const [snapshot, check, key] of cases) {
  const result = connection(snapshot, check);
  assert.equal(result.key, key, `${JSON.stringify(snapshot)} ${check}`);
  assert.equal(result.ready, key === "online");
  assert.equal(result.help === "", key === "online");
}

// A missing router is reported, never counted as healthy.
const network = routers => health({ generated_at: 100, broker_connected: true,
  network: { state: "fresh", data: {} }, routers: { data: routers } }).find(row => row.key === "network");
assert.equal(network({ online: 4, total: 4, r1: "ok", r2: "ok", r3: "ok", r4: "ok" }).level, "good");
assert.equal(network({ online: 4, total: 4, r1: "ok", r3: "ok", r4: "ok" }).word, "Router report incomplete");
assert.equal(network({ online: "?" }).word, "Router report incomplete");

// Brightness store.
const state = { auth: { settings: null }, draft: { settings: {} } };
let reply, changes = 0;
const store = createBrightness(state, async () => { if (reply instanceof Error) throw reply; return reply; }, () => changes++);
const sample = (lvl, sampleAt, at = sampleAt) => ({ generated_at: at, indoor: { sample_at: sampleAt, data: { lvl } } });
assert.equal(store.view().reported, null);
assert.match(store.describe(), /not reported/);
store.observe(sample(9, 1000));
assert.equal(store.view().reported, null, "out-of-range level is ignored");
store.observe(sample(6, 1000));
assert.equal(store.view().reported, 6);
store.setDraft(2);
assert.equal(store.view().draft, 2);
assert.match(store.describe(), /Not applied yet\. Device is at level 6\./);
store.setDraft(6);
assert.equal(store.view().draft, null, "a draft equal to the device is no draft");
store.confirm({ op: "brightness" }, { status: "applied", value: 3 });
assert.equal(store.view().reported, 3);
store.observe(sample(6, 1000, 1015));
assert.equal(store.view().reported, 3, "an older sample cannot undo a confirmed change");
store.observe(sample(5, 1100));
assert.equal(store.view().reported, 5, "a newer sample wins");
store.confirm({ op: "brightness" }, { status: "replayed_or_busy" });
assert.equal(store.view().reported, 5);
store.confirm({ op: "display" }, { status: "blocked", display_level: 4 });
assert.equal(store.view().reported, 4, "any device reply carrying the level counts");

(async () => {
  store.setDraft(2);
  reply = { status: "blocked" };
  await store.apply(2);
  assert.equal(store.view().draft, 2);
  assert.match(store.describe(), /^Not applied \(blocked\)\./);
  reply = new Error("No confirmation.");
  await assert.rejects(store.apply(2));
  assert.equal(store.view().applying, null);
  assert.match(store.describe(), /^No confirmation\. Not applied yet\./);
  reply = { status: "applied" };
  const pending = store.apply(2);
  assert.match(store.describe(), /Applying level 2/);
  await pending;
  assert.equal(store.view().draft, null);
  assert.ok(changes > 3);

  // Command failures are explained in plain words and classified.
  const replies = [];
  const send = createTransport((fields, body) => replies.push(body));
  const failWith = async (session, set, code) => {
    globalThis.fetch = async url => {
      const result = url.endsWith("/session") ? session : set;
      if (result === "throw") throw new TypeError("Failed to fetch");
      return { ok: result === 200, status: result, json: async () => ({ csrf: "x", status: "applied" }) };
    };
    if (!code) return send({ op: "display" });
    await assert.rejects(send({ op: "display" }), error => {
      assert.equal(error.code, code);
      assert.doesNotMatch(error.message, /fetch|Gateway|Unconfirmed|api/i);
      return true;
    });
  };
  await failWith(503, 200, "unsent");
  await failWith("throw", 200, "unsent");
  await failWith(200, "throw", "unconfirmed");
  await failWith(200, 500, "unconfirmed");
  await failWith(200, 429, "busy");
  await failWith(200, 403, "rejected");
  assert.equal(replies.length, 0, "failures never count as device replies");
  await failWith(200, 200);
  assert.equal(replies.length, 1);

  // Action bar: the flag drives visibility.
  globalThis.document = { activeElement: null };
  const bar = { dataset: { dirty: "false" }, contains: () => false };
  setDirty(bar, 1);
  assert.equal(bar.dataset.dirty, "true");
  setDirty(bar, undefined);
  assert.equal(bar.dataset.dirty, "false");
  console.log("B1 connection, brightness, transport and action-bar checks passed.");
})().catch(error => { console.error(error); process.exit(1); });
