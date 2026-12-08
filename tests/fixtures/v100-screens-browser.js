// Screens view: dismissed / snoozed state and "Restore dismissed screens", end to end with synthetic data.
// Every API reply is a mock: this verifies the browser and dashboard scripts only, never the Router or the device.
// Serve integrations/dashboard on 127.0.0.1:8768, then: playwright-cli run-code --filename <this file>
async page => {
  const origin = "http://127.0.0.1:8768";
  const check = (value, message) => { if (!value) throw new Error(message); };
  const errors = [], commands = [];
  page.on("pageerror", e => errors.push(String(e)));
  const now = () => Math.floor(Date.now() / 1000);
  const world = { reported: true, dismissed: (1 << 10) | (1 << 13), snoozed: 1 << 11, control: "ok" };

  const f = data => ({ state: "fresh", sample_at: now() - 20, received_at: now() - 20, data });
  const overview = () => ({ broker_connected: true, generated_at: now(), fixture: false,
    status: f({ state: "online", fw: "1.0.0", custom_schema: 1, custom_types: 127 }),
    indoor: f({ temp: 23.5, rh: 45, co2: 640, pm25: 8, pm1: 5, pm10: 11, lvl: 6, heap: 100000 }),
    recommendation: { severity: "OK", action: "Air is comfortable", reason: "All readings are in range." } });
  const pages = () => {
    const base = { status: "applied", order: "012345679abcdefgh8", visible: 262143, effective: 262143, home: 0,
      page: 0, rotate: 0, shift: 60, dim: 25, sensors: "0".repeat(84), storage: "stored" };
    return world.reported ? { ...base, dismissed: world.dismissed, snoozed_pages: world.snoozed } : base;
  };
  const settings = () => ({ status: "applied", pm25_thresh: 25, co2_thresh: 1000, protect_mode: 0, dim_after: 2, sleep_after: 15,
    touch_wake: true, night_start: 22, night_start_m: 0, night_end: 7, night_end_m: 0, notify_on: true, notify_adv: true,
    notify_wake: true, notify_quiet: true, notify_led: true, notify_ttl: 20, pred_on: true, pred_h: 15, vent_on: true,
    n_pred: true, n_vent: false, n_act: true });

  await page.unrouteAll({ behavior: "ignoreErrors" });
  await page.route(origin + "/api/**", async route => {
    const path = new URL(route.request().url()).pathname;
    const body = path.endsWith("/control/set") ? route.request().postDataJSON() : null;
    if (body) commands.push(body.op);
    if (path.endsWith("/overview")) return route.fulfill({ json: overview() });
    if (path.endsWith("/control/state"))
      return world.control === "ok" ? route.fulfill({ json: pages() }) : route.fulfill({ status: 503, json: {} });
    if (path.endsWith("/control/session")) return route.fulfill({ json: { csrf: "fixture" } });
    if (body) {
      if (body.op === "restore_dismissed") {
        world.dismissed = 0;
        return route.fulfill({ json: { op: body.op, status: "applied", dismissed: 0 } });
      }
      const replies = { read_pages: pages(), read_settings: settings(),
        read_lighting: { status: "applied", mode: 0, scale: 0, brightness: 50, manual_brightness: 40, color: "34a853" } };
      return route.fulfill({ json: { op: body.op, ...(replies[body.op] || { status: "applied" }) } });
    }
    let json = {};
    if (path.endsWith("/productivity/state")) json = { ts: now(), sessions: { ts: now(), phase: 0, cycle: 1, sessions: Array.from({ length: 5 }, () => [0, 0, 1500, ""]) } };
    else if (path.endsWith("/productivity/schedule")) json = { revision: 1, definitions: [] };
    return route.fulfill({ json });
  });

  const text = selector => page.locator(selector).innerText();
  const open = async (width = 1280) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(origin + "/#pages");
    await page.reload();
  };
  const until = (fn, message) => page.waitForFunction(fn, null, { timeout: 15000 }).catch(() => { throw new Error(message); });

  // 1. Firmware reports dismissed and snoozed pages: summary, badges, enabled restore.
  await open();
  await until(() => /2 dismissed/.test(document.querySelector("#page-dismiss-status")?.textContent || ""), "summary shows 2 dismissed");
  check((await text("#page-dismiss-status")).includes("1 snoozed"), "summary shows 1 snoozed");
  check(await page.locator('[data-state-badge="dismissed"]').count() === 2, "two Dismissed badges");
  check(await page.locator('[data-state-badge="snoozed"]').count() === 1, "one Snoozed badge");
  check(await page.locator("#page-restore-dismissed").isEnabled(), "restore button enabled with live controls");
  await page.screenshot({ path: "screens-before-restore.png", fullPage: true });

  // 2. Restore sends exactly the restore op and the view updates without a reload.
  await page.locator("#page-restore-dismissed").click();
  for (let i = 0; i < 50 && !commands.includes("restore_dismissed"); i++) await page.waitForTimeout(100);
  check(commands.includes("restore_dismissed"), "restore_dismissed command was sent");
  await until(() => /^0 dismissed · 1 snoozed/.test(document.querySelector("#page-dismiss-status")?.textContent || ""), "summary updated after restore (0 dismissed, snoozed kept)");
  check(await page.locator('[data-state-badge="dismissed"]').count() === 0, "Dismissed badges cleared");
  check((await text("#page-restore-dismissed-result")).includes("restored"), "result text confirms the restore");
  await page.screenshot({ path: "screens-after-restore.png", fullPage: true });

  // 3. Firmware that does not report the fields: honest text, nothing invented.
  world.reported = false;
  await open();
  await until(() => /not reported by this firmware/.test(document.querySelector("#page-dismiss-status")?.textContent || ""), "unreported fields are said to be unreported");
  check(await page.locator("[data-state-badge]").count() === 0, "no badges are invented");

  // 4. Device unreachable: restore is disabled and nothing is sent.
  world.reported = true; world.dismissed = 1 << 10; world.control = "down";
  const before = commands.length;
  await open(390);
  await page.waitForTimeout(1500);
  check(await page.locator("#page-restore-dismissed").isDisabled(), "restore disabled while the device cannot be reached");
  check(commands.length === before || !commands.slice(before).includes("restore_dismissed"), "no restore sent while unreachable");
  check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "no horizontal overflow at 390 px");
  check(errors.length === 0, "no page errors: " + errors.join("; "));
  return "Screens dismissed/snoozed and restore passed (mocked APIs)";
}
