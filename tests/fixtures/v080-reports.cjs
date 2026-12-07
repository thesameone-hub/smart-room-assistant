// Scheduled reports, canonical windows and guarded history actions through the Node shim.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { load } = require("./ucode-shim.cjs");

const router = path.join(__dirname, "../../integrations/dashboard/router");
const store = load(path.join(router, "history_store.uc"));
const report = load(path.join(router, "history_report.uc"), { ...store });
const root = fs.mkdtempSync(path.join(os.tmpdir(), "cgdn1-reports-"));
const dir = name => { const d = path.join(root, name); fs.mkdirSync(d, { recursive: true }); return d; };
const local = (day, hour, minute = 0) => new Date(2026, 10, day, hour, minute).getTime() / 1000;

try {
  // Window inheritance and independence.
  assert.deepEqual(report.effective_windows(null, null), { mode: "device", source: "default", day: [0, 0], night: [1320, 420] });
  assert.deepEqual(report.effective_windows(null, [1355, 394]), { mode: "device", source: "device", day: [390, 1350], night: [1350, 390] });
  const custom = { mode: "custom", day: [540, 1080], night: [0, 360] };
  assert.deepEqual(report.effective_windows(custom, [1320, 420]).night, [0, 360]);
  assert.equal(report.effective_windows({ mode: "custom", day: [541, 0], night: [0, 0] }, [1320, 420]).source, "device");
  assert.deepEqual(report.ended_window(local(6, 3), [1320, 420], 0), [local(4, 22), local(5, 7)]);
  assert.deepEqual(report.ended_window(local(6, 7), [1320, 420], 0), [local(5, 22), local(6, 7)]);
  assert.deepEqual(report.ended_window(local(6, 7), [1320, 420], 2), [local(3, 22), local(4, 7)]);
  assert.deepEqual(report.ended_window(local(6, 0), [0, 0], 0), [local(5, 0), local(6, 0)]);

  // Overnight reporting across the 04:00 restart: tmpfs before the reboot, restored copy plus
  // new live data after it, with the downtime reported as missing coverage.
  const before = dir("before"), restored = dir("restored"), after = dir("after"), config = dir("config");
  const record = (where, from, to, co2) => {
    const observe = store.recorder(where, 90);
    for (let t = from; t < to; t += 60) observe("indoor", t, { co2, pm25: 8, temp: 20, rh: 50, sev: "OK" });
  };
  record(before, local(5, 22), local(6, 3, 45), 800);
  for (const day of store.list_days(before)) store.save_day(restored, store.load_day(before, day));
  record(after, local(6, 4, 5), local(6, 7), 600);
  report.run(after, restored, config, local(6, 7, 30));
  const out = JSON.parse(fs.readFileSync(path.join(after, "reports.json"), "utf8"));
  const night = out.reports.find(r => r.kind === "night" && r.end === local(6, 7));
  assert.equal(night.minutes, 540);
  assert.equal(night.observed, 345 + 175);                  // 03:45-04:05 stays missing
  assert.equal(night.stats.co2[0], 520);
  assert.equal(night.stats.co2[1], 6000);
  assert.equal(night.stats.pm10, undefined);                // unrecorded metrics are absent, not zero
  assert.ok(out.reports.some(r => r.kind === "week"));
  assert.ok(out.reports.every(r => r.samples > 0));
  assert.ok(fs.statSync(path.join(after, "reports.json")).size < 32768);

  // A deletion marker is applied to live files on the next scheduled run.
  fs.writeFileSync(path.join(config, "deleted.json"), JSON.stringify({ indoor: local(6, 8) }));
  report.run(after, restored, config, local(6, 8, 30));
  assert.equal(JSON.parse(fs.readFileSync(path.join(after, "reports.json"), "utf8")).reports.length, 0);
  assert.ok(store.list_days(after).every(day => store.load_day(after, day).rows.length === 0));

  // Guarded actions.
  const files = { "/tmp/cgdn1-dashboard-control/enabled": "1\n", "/tmp/cgdn1-dashboard-control/csrf": "a".repeat(32) };
  let env = {}, body = "";
  const admin = load(path.join(router, "history_admin.uc"), {
    ...store, ...report, time: () => 2000000000, getenv: name => env[name] ?? null,
    readfile: p => p === "/dev/stdin" ? body : files[p] ?? null,
    writefile: (p, text) => { files[p] = text; return text.length; },
    rename: (a, b) => { files[b] = files[a]; delete files[a]; return true; },
  });
  const call = (route, fields, over = {}) => {
    body = JSON.stringify(fields);
    env = { HTTP_ORIGIN: "http://192.0.2.1", CONTENT_LENGTH: String(body.length), CONTENT_TYPE: "application/json", ...over };
    const [status, , text] = admin.history_admin("POST", route, "http://192.0.2.1", root);
    return [status.slice(0, 3), JSON.parse(text)];
  };
  const del = { csrf: "a".repeat(32), category: "indoor", confirm: "indoor" };
  assert.equal(call("/api/v1/archive-delete", del, { HTTP_ORIGIN: "http://example.invalid" })[0], "403");
  assert.equal(call("/api/v1/archive-delete", { ...del, csrf: "b".repeat(32) })[0], "403");
  assert.equal(call("/api/v1/archive-delete", del, { CONTENT_TYPE: "text/plain" })[0], "415");
  assert.equal(call("/api/v1/archive-delete", { ...del, confirm: "device" })[0], "400");
  assert.equal(call("/api/v1/archive-delete", { ...del, category: "all", confirm: "all" })[0], "400");
  assert.equal(files["/etc/cgdn1-history/deleted.json"], undefined);
  assert.deepEqual(call("/api/v1/archive-delete", del), ["200", { deleted: { indoor: 2000000000 } }]);
  assert.equal(call("/api/v1/report-config", { csrf: del.csrf, mode: "custom", day: [1, 2], night: [0, 0] })[0], "400");
  assert.equal(call("/api/v1/report-config", { csrf: del.csrf, mode: "custom", day: [540, 1080], night: [0, 360] })[0], "200");
  assert.equal(JSON.parse(files["/etc/cgdn1-history/report.json"]).mode, "custom");
  files["/tmp/cgdn1-dashboard-control/enabled"] = "0\n";
  assert.equal(call("/api/v1/archive-delete", del)[0], "405");

  console.log("Windows, scheduled reports, restart coverage and guarded actions passed.");
} finally {
  fs.rmSync(root, { recursive: true, force: true });
}
