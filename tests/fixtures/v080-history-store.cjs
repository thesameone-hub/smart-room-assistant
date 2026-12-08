// Behavioural checks for router/history_store.uc and history_archive.uc through the Node shim.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { load } = require("./ucode-shim.cjs");

const router = path.join(__dirname, "../../integrations/dashboard/router");
const store = load(path.join(router, "history_store.uc"));
const root = fs.mkdtempSync(path.join(os.tmpdir(), "cgdn1-history-"));
const dir = name => { const d = path.join(root, name); fs.mkdirSync(d, { recursive: true }); return d; };

const DAY = 20400, T0 = DAY * 86400;
const sample = (co2, extra = {}) => ({ co2, pm25: 12.4, temp: -1.25, rh: 55, heap: 90000, sev: "OK", ...extra });

try {
  // Rollups: minute dedupe, half-hour rows, threshold counts and tenths scaling.
  const live = dir("live");
  const observe = store.recorder(live, 90);
  observe("indoor", T0 + 1, sample(700));
  observe("indoor", T0 + 30, sample(5000));           // same minute, ignored
  observe("indoor", T0 + 60, sample(1200, { heap: 80000 }));
  observe("indoor", T0 + 30 * 60, sample(null, { pm25: 40 }));
  let doc = store.load_day(live, DAY);
  assert.equal(doc.rows.length, 2);
  assert.deepEqual(doc.rows[0].slice(0, 2), [T0, 2]);
  assert.deepEqual(doc.rows[0][2], [2, 7000, 12000, 19000, 1, 1, 1, 0]);
  assert.deepEqual(doc.rows[0][4], [2, -13, -13, -26]);
  assert.equal(doc.rows[0][6], 80000);
  assert.equal(doc.rows[1][2], null);                 // unknown stays a gap, never zero
  assert.equal(doc.rows[0].length, 10);
  // All six indoor measurements are rolled up.
  observe("indoor", T0 + 3000, sample(650, { pm1: 4.2, pm10: 21.5 }));
  doc = store.load_day(live, DAY);
  assert.deepEqual(doc.rows[1].slice(7, 9), [[1, 42, 42, 42], [1, 215, 215, 215]]);
  // Retained outdoor messages replayed with the same timestamp count once.
  for (let i = 0; i < 3; i++) {
    observe("weather", T0 + 100, { temp_c: 31.5, rh: 70 });
    observe("aqi", T0 + 120, { pm25: 55, pm10: 90, us_aqi: 151 });
  }
  assert.deepEqual(store.load_day(live, DAY).rows[0][9],
    [[1, 315, 315, 315], [1, 700, 700, 700], [1, 550, 550, 550], [1, 900, 900, 900], [1, 1510, 1510, 1510]]);
  assert.deepEqual(doc.rows[1][3].slice(4), [1, 1, 1, 0]);

  // Transitions emit only on change; the first observation is a baseline.
  observe("status", T0 + 100, { state: "online", fw: "0.8.0" });
  observe("status", T0 + 110, { state: "online", fw: "0.8.0" });
  observe("status", T0 + 120, { state: "offline", fw: "0.8.0" });
  const kinds = () => store.load_day(live, DAY).events.map(e => e[1]);
  assert.deepEqual(kinds(), ["dev"]);

  // The collector process restarts about every 80 s; observer state must survive it.
  store.recorder(live, 90)("status", T0 + 200, { state: "online", fw: "0.8.0" });
  assert.deepEqual(kinds(), ["dev", "dev"]);

  // Productivity: a finished session and a reminder that came due.
  const work = dir("work");
  const session = state => ({ phase: 0, cycle: 1, sessions: [[state, 1500, 1500, "t"], [0, 0, 0, ""]] });
  store.recorder(work, 90)("productivity_sessions", T0 + 10, session(1));
  store.recorder(work, 90)("productivity_sessions", T0 + 100, session(3));
  store.recorder(work, 90)("productivity_events", T0 + 10, { events: [["a", T0, 0, 3]] });
  store.recorder(work, 90)("productivity_events", T0 + 100, { events: [["a", T0, 1, 3]] });
  assert.deepEqual(store.load_day(work, DAY).events.map(e => [e[1], e[2]]),
    [["agenda", [3, 1]], ["session", [0, 3, 1500, 1500]]]);   // canonical order for equal timestamps

  // Focus phases: logged only while a focus session runs, pauses or waits.
  const focus = dir("focus");
  const idle = [0, 0, 0, ""];
  const engine = (phase, state) => ({ phase, cycle: 1, sessions: [idle, idle, idle, idle, [state, 0, 1500, "Focus"]] });
  const record = store.recorder(focus, 90);
  record("productivity_sessions", T0 + 10, engine(0, 1));
  record("productivity_sessions", T0 + 20, engine(1, 5));   // focus finished, break waiting
  record("productivity_sessions", T0 + 30, engine(0, 0));   // reset or device restart
  record("productivity_sessions", T0 + 40, engine(0, 1));   // a real new start
  assert.deepEqual(store.load_day(focus, DAY).events.filter(e => e[1] === "focus").map(e => [e[0] - T0, e[2]]),
    [[20, [1, 1]], [40, [0, 1]]]);

  // Prediction scoring: one hit, one miss with coverage, one unscored gap.
  const events = dir("events");
  const watch = store.recorder(events, 90);
  const approaching = (ts, extra = {}) => watch("intel", ts, { pred: "approaching", pm: 1, pt: 1000, plo: 2, phi: 10, ...extra });
  const clear = ts => watch("intel", ts, { pred: "none" });
  approaching(T0 + 10);
  watch("indoor", T0 + 70, sample(900));
  watch("indoor", T0 + 250, sample(1010));
  clear(T0 + 300);
  approaching(T0 + 600);
  for (let m = 1; m <= 16; m++) watch("indoor", T0 + 600 + m * 60, sample(900));
  clear(T0 + 1700);
  approaching(T0 + 2000);
  watch("indoor", T0 + 4000, sample(900));
  const scored = store.load_day(events, DAY).events.filter(e => e[1] === "predeval").map(e => e[2][1]);
  assert.deepEqual(scored, ["hit", "miss", "unscored"]);

  // Action completion.
  const act = (ts, st, e) => watch("intel", ts, { pred: "none", act_id: "a1", act_st: st, act_e: e, act_b: 1200, act_c: 900 });
  act(T0 + 5000, "Tracking", 60);
  act(T0 + 5060, "Improving", 120);
  act(T0 + 5120, "Target reached", 150);
  act(T0 + 5180, "Target reached", 150);
  act(T0 + 5240, "Target reached", 150);
  const byKind = k => store.load_day(events, DAY).events.filter(e => e[1] === k).map(e => e[2]);
  assert.deepEqual(byKind("action"), [["Target reached", 1200, 900, 150]]);

  // Device record feed: replay, restart of the collector, overflow, device restart and loss.
  const ring = dir("ring");
  const feed = (ts, boot, next, r) => store.recorder(ring, 90)("history_log", ts, { boot, next, night: [1350, 390], r });
  const records = k => store.load_day(ring, DAY).events.filter(e => e[1] === k);
  const rule = (seq, age = 0) => [seq, 1, 2, 1, 0, age];
  feed(T0 + 600, 7, 3, [rule(1, 100), rule(2, 40)]);
  feed(T0 + 660, 7, 3, [rule(1, 160), rule(2, 100)]);             // replayed ring, no duplicates
  assert.deepEqual(records("rule").map(e => [e[0], e[2][3]]), [[T0 + 500, 1], [T0 + 560, 2]]);
  assert.equal(records("gap").length, 0);
  feed(T0 + 900, 7, 8, [rule(3, 200), rule(4, 150), rule(5), rule(6), rule(7)]); // five missed minutes recovered
  assert.equal(records("rule").length, 7);
  feed(T0 + 960, 7, 30, [rule(28), rule(29)]);                    // ring overflowed
  assert.deepEqual(records("gap").map(e => e[2]), [["overflow", 20]]);
  feed(T0 + 1200, 9, 4, [[2, 2, 1, 1, 0, 5], [3, 1, 4, 1, 0, 1]]); // reboot, record 1 lost
  assert.deepEqual(records("gap").map(e => e[2]), [["overflow", 20], ["overflow", 1], ["restart", null]]);
  assert.deepEqual(records("profile").map(e => e[2]), [[1, 1, 0, 2, 9]]);
  assert.equal(records("rule").filter(e => e[2][4] === 9).length, 1);
  assert.deepEqual(store.load_state(ring).feed.night, [1350, 390]);
  // A first contact that already lost records says so.
  const late = dir("late");
  store.recorder(late, 90)("history_log", T0 + 100, { boot: 1, next: 6, night: [0, 0], r: [rule(4), rule(5)] });
  assert.deepEqual(store.load_day(late, DAY).events.find(e => e[1] === "gap")[2], ["unreceived", 3]);
  // A recovery merge of copies with different timestamps keeps one record per sequence number.
  const copy = store.load_day(ring, DAY);
  const shifted = JSON.parse(JSON.stringify(copy));
  shifted.events.forEach(e => { if (e[1] === "rule") e[0] += 1; });
  assert.equal(store.merge_days(copy, shifted).events.filter(e => e[1] === "rule").length,
    copy.events.filter(e => e[1] === "rule").length);
  // A flapping source cannot crowd out other kinds or grow without bound.
  const flood = dir("flood");
  const noisy = store.recorder(flood, 90);
  for (let i = 0; i < 200; i++) noisy("indoor", T0 + i * 60, sample(500, { sev: i % 2 ? "OK" : "MOD" }));
  assert.equal(store.load_day(flood, DAY).events.length, 64);
  assert.equal(store.load_day(flood, DAY).dropped, 199 - 64);      // excess is counted, not silent
  assert.equal(store.query([flood], T0 + 90000, 7, 90).dropped, 199 - 64);
  assert.ok(fs.statSync(path.join(flood, `day.${DAY}.json`)).size < 49152);

  // Corrupt, truncated and foreign files are rejected without throwing.
  const bad = dir("bad");
  fs.writeFileSync(path.join(bad, `day.${DAY}.json`), '{"v":1,"day":');
  assert.equal(store.load_day(bad, DAY), null);
  fs.writeFileSync(path.join(bad, `day.${DAY}.json`), JSON.stringify({ ...doc, day: DAY + 1 }));
  assert.equal(store.load_day(bad, DAY), null);
  fs.writeFileSync(path.join(bad, `day.${DAY}.json`), JSON.stringify({ ...doc, rows: [[T0 + 1, 1, null, null, null, null, null, null, null, null]] }));
  assert.equal(store.load_day(bad, DAY), null);

  // Retention rotation removes only expired day files.
  const old = dir("old");
  for (const day of [DAY - 10, DAY - 2, DAY])
    store.save_day(old, { v: 1, day, last: 0, wlast: 0, alast: 0, dropped: 0, rows: [], events: [] });
  fs.writeFileSync(path.join(old, "notes.txt"), "keep");
  assert.equal(store.prune(old, T0 + 10, 3), 1);
  assert.deepEqual(store.list_days(old), [DAY - 2, DAY]);
  assert.ok(fs.existsSync(path.join(old, "notes.txt")));

  // Flush, simulated reboot, restore, then flush again: no loss and no double counting.
  const now = T0 + 7200;
  const archive = (mode, l, r, d, cuts) => {
    let code = 0;
    const done = {};
    try {
      load(path.join(router, "history_archive.uc"), {
        ...store, ARGV: [mode, l, r, d, "90", cuts], time: () => now,
        exit: c => { code = c; throw done; },
      });
    } catch (error) { if (error !== done) throw error; }
    assert.equal(code, 0);
    return JSON.parse(fs.readFileSync(path.join(r, "status.json"), "utf8"));
  };
  const disk = dir("disk"), restored = dir("restored");
  assert.equal(archive("flush", live, restored, disk).written, 1);
  assert.equal(archive("flush", live, restored, disk).written, 0);   // unchanged days are not rewritten
  const reboot = dir("reboot"), restored2 = dir("restored2");
  assert.equal(archive("restore", reboot, restored2, disk).written, 1);
  const after = store.recorder(reboot, 90);
  after("indoor", T0 + 3600, sample(800));
  const view = store.query([reboot, restored2], now, 7, 90);
  assert.deepEqual(view.rows.map(r => r[1]), [2, 2, 1]);
  assert.equal(view.stored_days, 1);
  archive("flush", reboot, restored2, disk);
  assert.deepEqual(store.load_day(disk, DAY).rows.map(r => r[1]), [2, 2, 1]);
  fs.writeFileSync(path.join(disk, `day.${DAY - 1}.json`), "garbage");
  assert.equal(archive("restore", reboot, dir("restored3"), disk).rejected, 1);

  // Interrupted write: a leftover temporary file never replaces or hides the good copy.
  fs.writeFileSync(path.join(disk, `day.${DAY}.json.new`), '{"v":1,');
  assert.ok(store.load_day(disk, DAY));
  assert.deepEqual(store.list_days(disk), [DAY - 1, DAY]);

  // Category deletion hides data at once, reaches disk on the next flush and stays deleted.
  const cutFile = path.join(root, "deleted.json");
  fs.writeFileSync(cutFile, JSON.stringify({ outdoor: now, environment: now, device: now }));
  const cuts = store.load_cuts(cutFile);
  const hidden = store.query([disk], now, 7, 90, cuts);
  assert.ok(hidden.rows.every(r => r[9] === null && r[6] === null && r[2] !== null));
  assert.equal(hidden.events.length, 0);
  assert.ok(store.load_day(disk, DAY).rows[0][9]);
  assert.equal(archive("flush", dir("empty-live"), dir("empty-restored"), disk, cutFile).written, 1);
  assert.ok(store.load_day(disk, DAY).rows.every(r => r[9] === null));
  fs.writeFileSync(cutFile, JSON.stringify({ indoor: now, outdoor: now, device: now, environment: now }));
  assert.equal(store.scrub(disk, store.load_cuts(cutFile)), 1);
  assert.equal(store.load_day(disk, DAY).rows.length, 0);
  const gone = dir("gone");
  fs.writeFileSync(path.join(root, "all.json"), JSON.stringify({ indoor: T0 + 10000 }));
  const guarded = store.recorder(gone, 90, path.join(root, "all.json"));
  guarded("indoor", T0 + 60, sample(900));
  assert.equal(store.load_day(gone, DAY), null);                    // older data is not re-recorded

  console.log("History rollups, events, prediction scoring, bounds, corruption, rotation and recovery passed.");
} finally {
  fs.rmSync(root, { recursive: true, force: true });
}
