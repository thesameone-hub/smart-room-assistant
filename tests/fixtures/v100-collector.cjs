// Runs the shipped collect.uc and history_store.uc through the Node shim as one long-lived
// process, which is how the continuous subscription uses them.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { load } = require("./ucode-shim.cjs");

const router = process.env.CGDN1_ROUTER_DIR || path.join(__dirname, "../../integrations/dashboard/router");
const root = fs.mkdtempSync(path.join(os.tmpdir(), "cgdn1-collect-"));
const cache = path.join(root, "cache"), history = path.join(cache, "history");
const cutsFile = path.join(root, "deleted.json");
fs.mkdirSync(history, { recursive: true });

const DAY = 20400;
let now = DAY * 86400 + 3600;
const store = load(path.join(router, "history_store.uc"));

const summary = (co2, ts = now) => JSON.stringify({
  topic: "cgdn1/telemetry/summary",
  payload: JSON.stringify({ v: 1, ts, temp: 21.5, rh: 48, co2, pm25: 18, pm10: 25, pm1: 9,
    snoozed: false, act: "None", rsn: "None", heap: 90000, sev: "OK" }),
});
const rows = () => (store.load_day(history, DAY) || { rows: [] }).rows.map(r => r[0]);
const read = name => JSON.parse(fs.readFileSync(path.join(cache, name), "utf8"));
const exists = name => fs.existsSync(path.join(cache, name));

// ucode's `value in array` tests membership; JavaScript's tests indexes. Translate a copy.
const script = path.join(root, "collect.uc");
fs.writeFileSync(script, fs.readFileSync(path.join(router, "collect.uc"), "utf8")
  .replace(/\b([\w.]+) in (\[[^\]]*\]|wmo\b)/g, (all, value, list) =>
    /\bfor \(let /.test(value) ? all : `${list}.includes(${value})`));

// Strings are broker lines; functions run between them, while the process stays alive.
function collect(steps) {
  let built = 0;
  const open = (file, mode) => mode === "w" ? {
    write: body => fs.writeFileSync(file, body),
    close() {},
  } : {
    read() {
      while (steps.length) {
        const step = steps.shift();
        if (typeof step === "string") return step;
        step();
      }
      return null;
    },
  };
  load(script, {
    ARGV: [cache], open, time: () => now, CUTS_PATH: cutsFile, display_text: () => true,
    retention_days: store.retention_days,
    recorder: (dir, keep) => (built++, store.recorder(dir, keep, cutsFile)),
  });
  return built;
}

try {
  let first;
  const built = collect([
    summary(700),
    () => {
      assert.ok(exists("connected"), "marker set while the input is open");
      first = rows();
      assert.equal(first.length, 1);
      now += 10;
    },
    summary(710),
    () => {
      // The operator deletes indoor history: the CGI writes the cut, the report run scrubs.
      now += 3600;
      fs.writeFileSync(cutsFile, JSON.stringify({ indoor: now - 5, device: now - 5 }));
      store.scrub(history, store.load_cuts(cutsFile));
      assert.equal(rows().length, 0, "scrubbed");
      now = DAY * 86400 + 9100;  // the next half-hour bucket
    },
    summary(720, DAY * 86400 + 9100),
    () => {
      assert.ok(!rows().includes(first[0]), "deleted rows must not be written back");
      assert.equal(rows().length, 1, "new samples are still recorded");
      assert.ok(exists("connected"));
      assert.equal(read("indoor").value.co2, 720);
    },
  ]);
  assert.equal(built, 2, "rebuilt once for the deletion, not per message");
  assert.ok(!exists("connected"), "end of input clears the marker");

  // Retention and cached day files are refreshed on the former 80 s cadence.
  now += 100;
  assert.equal(collect([summary(700), () => { now += 30; }, summary(701), () => { now += 60; }, summary(702)]), 2);

  // A Router clock that jumped forward and back must not silence a topic until it catches up.
  const real = now;
  collect([
    () => { now = real + 86400; },
    summary(800, real + 86400),
    () => { now = real + 5; },
    summary(801, real + 5),
    () => assert.equal(read("indoor").value.co2, 801, "accepted after the clock was corrected"),
  ]);
  console.log("collector: continuous-run behaviour passed");
} finally {
  fs.rmSync(root, { recursive: true, force: true });
}
