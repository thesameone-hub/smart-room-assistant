// Analytics checks. Rows are produced by the shipped Router store so both sides share one format.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { load } = require("./ucode-shim.cjs");

global.window = {};
require("../../integrations/dashboard/dashboard-history.js");
const H = window.Cgdn1History;
const store = load(path.join(__dirname, "../../integrations/dashboard/router/history_store.uc"));
const root = fs.mkdtempSync(path.join(os.tmpdir(), "cgdn1-analytics-"));
const local = (day, hour, minute = 0) => new Date(2026, 10, day, hour, minute).getTime() / 1000;

try {
  // Five days, CO2 at 600 except a daily 1250 ppm hour from 07:00.
  const observe = store.recorder(root, 90);
  for (let t = local(1, 0); t < local(6, 0); t += 60) {
    const peak = new Date(t * 1000).getHours() === 7;
    observe("indoor", t, { co2: peak ? 1250 : 600, pm25: 10, pm1: 5, pm10: 18, temp: 22, rh: 50, heap: 90000, sev: "OK" });
    if (t % 1800 === 0) observe("weather", t, { temp_c: 30, rh: 60 });
  }
  const now = local(6, 0);
  const archive = store.query([root], now, 90, 90);
  const rows = H.decodeRows(archive.rows);
  assert.equal(rows.length, 5 * 48);
  assert.equal(H.combine(rows, "co2").n, 5 * 1440);
  assert.equal(H.combine(rows, "co2").max, 1250);
  assert.equal(H.decodeRows([[0, 1, [0], null, null, null, null, null, null, null], "junk"]).length, 1);

  // Configurable windows, including midnight crossing, previous periods and invalid input.
  assert.deepEqual(H.windowAt(local(5, 10), "22:00", "07:00"), [local(4, 22), local(5, 7)]);
  assert.deepEqual(H.windowAt(local(5, 23), "22:00", "07:00"), [local(5, 22), local(6, 7)]);
  assert.deepEqual(H.windowAt(local(5, 10), "22:00", "07:00", 1), [local(3, 22), local(4, 7)]);
  assert.deepEqual(H.windowAt(local(5, 10), "00:00", "00:00"), [local(5, 0), local(6, 0)]);
  assert.deepEqual(H.windowAt(local(5, 0), "00:00", "00:00"), [local(4, 0), local(5, 0)]);
  assert.deepEqual(H.windowAt(local(5, 10), "09:30", "17:00"), [local(5, 9, 30), local(5, 17)]);
  assert.deepEqual(H.sanitizeWindows({ day: ["08:00", "20:00"], night: ["25:00", "07:15"] }),
    { day: ["08:00", "20:00"], night: ["22:00", "07:00"] });

  const day = H.report(rows, [local(5, 6), local(5, 9)], now);
  assert.equal(day.observed, 180);
  assert.equal(day.stats.co2.above[1], 60);
  const partial = H.report(rows, [local(5, 22), local(6, 7)], local(5, 23));
  assert.deepEqual([partial.minutes, partial.observed], [60, 60]);
  assert.equal(H.report([], [0, 3600], 7200).stats.co2, null);
  assert.equal(H.dailySummaries(rows).length, 5);

  assert.deepEqual([H.combine(rows, "pm1").max, H.combine(rows, "pm10").mean, H.combine(rows, "out_temp").max], [5, 18, 30]);
  assert.equal(H.combine(rows, "out_aqi"), null);

  // Canonical windows: server minutes, whole fallback, Router UTC offset and weekly history.
  assert.deepEqual(H.windowsFrom({ windows: { day: [390, 1350], night: [1350, 390] } }), { day: ["06:30", "22:30"], night: ["22:30", "06:30"] });
  assert.deepEqual(H.windowsFrom(null), { day: ["00:00", "00:00"], night: ["22:00", "07:00"] });
  const utc = (day, hour, minute = 0) => Date.UTC(2026, 10, day, hour, minute) / 1000;
  assert.deepEqual(H.windowAt(utc(5, 4), "22:00", "07:00", 0, 330), [utc(4, 16, 30), utc(5, 1, 30)]);
  assert.deepEqual(H.windowAt(utc(5, 20), "00:00", "00:00", 0, 330), [utc(5, 18, 30), utc(6, 18, 30)]);
  assert.deepEqual(H.weekWindow(local(20, 10)), [local(13, 0), local(20, 0)]);
  assert.deepEqual(H.weekWindow(local(20, 10), 1), [local(6, 0), local(13, 0)]);
  assert.deepEqual(H.weekWindow(utc(20, 10), 0, 330), [utc(12, 18, 30), utc(19, 18, 30)]);

  const hours = H.recurringHours(rows, "co2");
  assert.deepEqual(hours.filter(h => h.pattern === "higher").map(h => h.hour), [7]);
  assert.equal(hours.filter(h => h.pattern === "lower").length, 0);
  assert.equal(H.recurringHours(rows.slice(0, 96), "co2").filter(h => h.pattern).length, 0); // two days only

  const threshold = H.thresholdSummary(rows, "co2", 1);
  assert.deepEqual([threshold.above, threshold.episodes, threshold.longestMinutes, threshold.daysExceeded, threshold.usualStartHour],
    [300, 5, 60, 5, 7]);
  assert.equal(H.weekdayProfile(rows, "co2").reduce((s, w) => s + w.days, 0), 5);

  const gaps = H.bins([rows[0], rows[4]], "co2", rows[0].t, rows[0].t + 9000, 1800);
  assert.deepEqual(gaps.map(b => b.stat && b.stat.n), [30, null, null, null, 30]);

  const events = H.cleanEvents([
    [30, "predeval", [1, "hit", 12, 0]], [20, "predeval", [1, "miss", 20, 1]], [40, "predeval", [1, "unscored", 20, 0]],
    [50, "action", ["Improving", 1200, 900, 600]], [60, "action", ["Improving", 1000, 900, 300]],
    [70, "focus", [0, 1]], [80, "focus", [1, 1]], [90, "focus", [0, 2]], [91, "focus", [2, 2]],
    [95, "rule", [2, 1, 0]], [96, "rule", [2, 7, 0]], [97, "dev", ["offline"]],
    [99, "unknown", []], "junk",
  ]);
  assert.equal(events.length, 12);
  assert.equal(events[0][0], 20);
  const predictions = H.predictionSummary(events);
  assert.deepEqual([predictions.co2.hit, predictions.co2.miss, predictions.co2.unscored, predictions.co2.precision,
    predictions.co2.leadMinutes, predictions.co2.intervened], [1, 1, 1, 0.5, 12, 1]);
  assert.equal(predictions.pm25.precision, null);
  assert.deepEqual(H.actionSummary(events), [{ outcome: "Improving", count: 2, medianChangePct: -17.5, medianMinutes: 7.5 }]);
  const activity = H.activitySummary(rows, events);
  assert.deepEqual([activity.focusEnded, activity.rulesFired, activity.rulesLimited, activity.disconnects, activity.lowestHeap],
    [2, 1, 1, 1, 90000]);

  assert.equal(H.csvCell('=HYPERLINK("x")'), '"\'=HYPERLINK(""x"")"');
  assert.equal(H.csvCell(-3.5), "-3.5");
  const csv = H.rowsCsv(rows.slice(0, 1)).split("\r\n");
  assert.equal(csv.length, 2);
  assert.equal(csv[0].split(",").length, csv[1].split(",").length);
  assert.match(H.eventsCsv(events), /prediction was reached/);

  // Optional: write the synthetic archive for the browser fixture.
  if (process.env.CGDN1_ARCHIVE_OUT) {
    const mid = local(3, 12);
    archive.events = [[mid, "predeval", [1, "hit", 12, 0]], [mid + 60, "action", ["Improving", 1200, 900, 600]],
      [mid + 120, "rule", [2, 1, 0]], [mid + 180, "nas", [1, 1, "passed"]], [mid + 240, "dev", ["offline"]]];
    archive.disk = { policy: "ram", daily_wake_approved: false, last: null };
    archive.report = { windows: { mode: "device", source: "device", day: [420, 1320], night: [1320, 420] }, tz_offset_min: null,
      reports: [{ kind: "night", start: local(5, 22) - 86400, end: local(5, 7), minutes: 540, observed: 540, stats: { co2: [540, 6000, 6000, 3240000] } }] };
    fs.writeFileSync(process.env.CGDN1_ARCHIVE_OUT, JSON.stringify(archive));
  }
  console.log("Windows, reports, patterns, thresholds, predictions, actions, activity and exports passed.");
} finally {
  fs.rmSync(root, { recursive: true, force: true });
}
