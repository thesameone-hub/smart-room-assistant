// B1 dashboard correctness regressions. Every API reply is a mock: this verifies the
// browser only, never the Router or the device.
// Serve integrations/dashboard on 127.0.0.1:8768, then run-code this file with playwright-cli.
async page => {
  const origin = "http://127.0.0.1:8768";
  const check = (value, message) => { if (!value) throw new Error(message); };
  const errors = [], commands = [];
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  page.on("pageerror", e => errors.push(String(e)));
  const now = () => Math.floor(Date.now() / 1000);

  let world;
  const reset = () => {
    world = { level: 6, sampleAge: 30, device: "online", broker: true, overview: "ok", control: "ok",
      indoor: "fresh", set: "applied", patch: null, hold: {} };
  };
  reset();
  // Hold a request until the test releases it.
  const gate = name => { let release; world.hold[name] = new Promise(r => { release = r; }); return () => { delete world.hold[name]; release(); }; };

  const overview = () => {
    const ts = now();
    const f = (data, age = 20) => ({ state: "fresh", sample_at: ts - age, received_at: ts - age, data });
    const o = {
      broker_connected: world.broker, generated_at: ts, fixture: false,
      status: f({ state: world.device, fw: "0.9.0", custom_schema: 1, custom_types: 127 }),
      indoor: f({ temp: 23.5, rh: 45, co2: 640, pm25: 8, pm1: 5, pm10: 11, lvl: world.level, heap: 100000 }, world.sampleAge),
      recommendation: { severity: "OK", action: "Air is comfortable", reason: "All readings are in range." },
      weather: f({ temp_c: 31, rh: 70, wmo: 3, src: "open-meteo" }),
      aqi: f({ pm25: 62, pm10: 90, us_aqi: 154, src: "open-meteo" }),
      transmission: f({ src: "transmission", avail: true, err: null, active: 1, queued: 0, down_bps: 100, up_bps: 10, progress: 40, failed: 0 }),
      nas: f({ src: "nas", mounted: true, disk_ok: true, power: "active", smart: "passed", used_pct: 42, avail_gb: 100, total_gb: 200 }),
      backup: f({ src: "backup", state: "unknown", r_ok: 0, r_total: 4, routers: "" }),
      network: f({ gw: "ok", inet: "ok", dns: "ok", mqtt: "ok", ts_online: true, ts_state: "Running", svc_down: 0, maint: false, err: null, load: 0.2, ram_pct: 30, up_s: 5000, iface: "br-lan" }),
      routers: f({ online: 4, total: 4, r1: "ok", r2: "ok", r3: "ok", r4: "ok" }),
    };
    if (world.indoor === "stale") o.indoor = { state: "stale", sample_at: ts - 900, received_at: ts - 900, data: null };
    if (world.indoor === "missing") o.indoor = { state: "missing", data: null };
    if (world.device === "offline") o.recommendation = null;
    world.patch?.(o);
    return o;
  };
  const pages = () => ({ status: "applied", order: "012345679abcdefgh8", visible: 262143, effective: 262143, home: 0,
    page: 0, rotate: 0, shift: 60, dim: 25, sensors: "0".repeat(84), storage: "stored" });
  const settings = () => ({ status: "applied", pm25_thresh: 25, co2_thresh: 1000, protect_mode: 0, dim_after: 2, sleep_after: 15,
    touch_wake: true, night_start: 22, night_start_m: 0, night_end: 7, night_end_m: 0, notify_on: true, notify_adv: true,
    notify_wake: true, notify_quiet: true, notify_led: true, notify_ttl: 20, pred_on: true, pred_h: 15, vent_on: true,
    n_pred: true, n_vent: false, n_act: true });

  await page.unrouteAll({ behavior: "ignoreErrors" });
  await page.route(origin + "/api/**", async route => {
    const path = new URL(route.request().url()).pathname, ts = now();
    const body = path.endsWith("/control/set") ? route.request().postDataJSON() : null;
    const name = body ? body.op : path.split("/").pop();
    if (body) commands.push(body);
    if (world.hold[name]) await world.hold[name];
    if (path.endsWith("/overview")) {
      if (world.overview === "down") return route.abort();
      return route.fulfill({ json: overview() });
    }
    if (path.endsWith("/control/state"))
      return world.control === "ok" ? route.fulfill({ json: pages() }) : route.fulfill({ status: 503, json: {} });
    if (path.endsWith("/control/session")) return route.fulfill({ json: { csrf: "fixture" } });
    if (body) {
      if (body.op === "brightness") {
        if (world.set === "lost") return route.abort();
        if (world.set === "applied") world.level = body.value;
        // The next telemetry sample is not due yet, so it still carries the old level.
        return route.fulfill({ json: { op: body.op, status: world.set, value: world.level, display_level: world.level } });
      }
      const replies = { read_pages: pages(), read_settings: settings(),
        read_lighting: { status: "applied", mode: 0, scale: 0, brightness: 50, manual_brightness: 40, color: "34a853" } };
      return route.fulfill({ json: { op: body.op, ...(replies[body.op] || { status: "applied" }) } });
    }
    let json = {};
    if (path.endsWith("/productivity/state")) json = { ts, sessions: { ts, phase: 0, cycle: 1, sessions: Array.from({ length: 5 }, () => [0, 0, 1500, ""]) } };
    else if (path.endsWith("/productivity/schedule")) json = { revision: 1, definitions: [] };
    else if (path.endsWith("/archive/0")) json = { rows: [], events: [], stored_days: 2, disk: { policy: "awake", last: { ok: true, ts } } };
    return route.fulfill({ json });
  });

  const text = selector => page.locator(selector).innerText();
  const until = (selector, expected) => page.waitForFunction(([s, e]) => document.querySelector(s)?.textContent.includes(e), [selector, expected], { timeout: 20000 });
  const poll = () => page.evaluate(async () => render(await (await fetch("/api/v1/overview", { cache: "no-store" })).json()));
  const open = async (hash, width = 1280, height = 900) => {
    await page.setViewportSize({ width, height });
    await page.goto(origin + "/#" + hash);
    await page.reload();
  };
  const enabledQuick = () => page.locator("#quick-swatches button:not([disabled]), [data-quick-timer]:not([disabled]), #quick-brightness:not([disabled])").count();

  await page.goto(origin + "/#overview");
  await page.evaluate(() => localStorage.clear());

  // ---- B1.4 connection states ----
  const releaseOverview = gate("overview");
  await open("overview");
  check(await text("#connection") === "Connecting…", "first load says Connecting");
  check(await enabledQuick() === 0, "nothing is enabled before the first reply");
  const releaseState = gate("state");
  releaseOverview();
  await until("#connection", "Connecting to controls…");
  check(await enabledQuick() === 0, "online header never precedes enabled controls");
  check((await text("#quick-unavailable")).startsWith("Connecting"), "connecting is explained");
  const releaseSettings = gate("read_settings");
  releaseState();
  await until("#connection", "Device online (0.9.0)");
  await page.locator("#quick-brightness:not([disabled])").waitFor({ timeout: 3000 });
  releaseSettings();
  check(await page.locator("#quick-unavailable").isHidden(), "no unavailable note when ready");

  const states = [
    [{ device: "offline" }, "Device offline", "offline"],
    [{ broker: false }, "Message service disconnected", "unavailable"],
    [{ control: "down" }, "Online · controls unavailable", "unavailable"],
    [{ overview: "down" }, "Dashboard unavailable", "unavailable"],
  ];
  for (const [change, label, key] of states) {
    reset(); Object.assign(world, change);
    const before = commands.length;
    await open("overview");
    await until("#connection", label);
    check(await page.locator("#connection").getAttribute("data-state") === key, `${label} state key`);
    check(await enabledQuick() === 0, `${label}: controls stay disabled`);
    check(commands.length === before, `${label}: no command is sent`);
  }
  for (const indoor of ["stale", "missing"]) {
    reset(); world.indoor = indoor;
    await open("display");
    await until("#connection", "Device online");
    await until("#live-brightness-val", "–");
    check((await text("#live-brightness-state")).includes("not reported"), `${indoor}: level is not invented`);
    check(await page.locator("#brightness-control button").isDisabled(), `${indoor}: nothing to apply`);
  }

  // ---- B1.1 brightness ----
  errors.length = 0;
  reset();
  await open("display");
  await until("#live-brightness-val", "6");
  const slider = page.locator("#live-brightness"), apply = page.locator("#brightness-control button");
  await page.locator("#live-brightness:not([disabled])").waitFor();
  check(await slider.inputValue() === "6", "slider shows the device level");
  check(await apply.isDisabled(), "no draft, nothing to apply");
  await slider.focus();
  await page.keyboard.press("ArrowLeft");
  await page.keyboard.press("ArrowLeft");
  check((await text("#live-brightness-state")).includes("Not applied yet. Device is at level 6."), "draft is labelled");
  await poll();
  check(await slider.inputValue() === "4", "polling keeps the draft");
  const releaseSet = gate("brightness");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await until("#live-brightness-state", "Applying level 4…");
  check(await apply.isDisabled() && await slider.isDisabled(), "locked while applying");
  releaseSet();
  await until("#live-brightness-state", "Applied. Device is at level 4.");
  await poll();
  check(await slider.inputValue() === "4", "older telemetry does not undo a confirmed change");
  check(commands.filter(c => c.op === "brightness").at(-1).value === 4, "applied the chosen level");
  check(await page.locator("#set-protect-brightness").inputValue() === "4", "Settings agrees");
  check((await page.locator("#oled-auth-state").textContent()).includes("4/6"), "screen line agrees");
  await page.goto(origin + "/#overview");
  check(await page.locator("#quick-brightness").inputValue() === "4", "Home agrees");

  // Home quick control must not snap back to the previous sample.
  await page.locator("#quick-brightness:not([disabled])").focus();
  await page.keyboard.press("ArrowLeft");
  await page.getByText("Screen brightness is 3. Confirmed by the device.").waitFor({ timeout: 15000 });
  await poll();
  check(await page.locator("#quick-brightness").inputValue() === "3", "Home keeps the confirmed level");
  // A newer sample reports a change made elsewhere.
  world.level = 2; world.sampleAge = -5;
  await poll();
  check(await page.locator("#quick-brightness").inputValue() === "2", "newer telemetry wins");

  await page.goto(origin + "/#display");
  for (const [mode, message] of [["blocked", "Not applied (blocked)."], ["lost", "No confirmation from the device."]]) {
    world.set = mode;
    await slider.fill("5");
    await apply.click();
    await until("#live-brightness-state", message);
    check(await slider.inputValue() === "5" && (await text("#live-brightness-state")).includes("Not applied yet"), `${mode}: draft survives`);
    await slider.fill("2");
  }
  errors.splice(0, errors.length, ...errors.filter(e => !e.includes("ERR_FAILED")));
  check(errors.length === 0, "console errors: " + errors.join(" | "));

  // ---- B1.2 malformed records ----
  reset();
  await open("system");
  await until("#connection", "Device online");
  world.patch = o => {
    Object.assign(o.transmission.data, { last_event: "completed", last_event_ts: "garbage" });
    o.routers.data = { online: "?", r1: 7, r3: "ok" };
    o.network.data.load = "high";
    o.network.data.inet = 5;
    delete o.network.data.ts_state;
  };
  errors.length = 0;
  await poll();
  await poll();
  check((await text("#connection")).startsWith("Device online"), "header survives a bad record");
  check(await page.locator("#infra-transmission > .render-error").isVisible(), "the broken card says so");
  check(await page.locator("#infra-nas > .render-error, #infra-network > .render-error").count() === 0, "other cards draw");
  const routers = await text("#network-router-rows");
  check(routers.includes("NO DATA") && routers.includes("Reachable"), "missing routers are shown as missing");
  check((await page.locator("#health-rows").innerText()).includes("Router report incomplete"), "health explains it");
  check(await page.locator("#infra-network").getAttribute("data-state") === "fault", "an incomplete report is never shown as healthy");
  check(errors.filter(e => e.startsWith("Dashboard section failed: Downloads")).length === 1, "reported once, not per poll: " + errors.join(" | "));
  check(errors.every(e => e.startsWith("Dashboard section failed:")), "only isolated section faults: " + errors.join(" | "));
  await page.goto(origin + "/#overview");
  check((await text("#indoor-readings")).includes("640"), "room readings unaffected");
  check(await enabledQuick() > 0, "controls unaffected");
  world.patch = null;
  await poll();
  check(await page.locator(".render-error").count() === 0, "notice clears when data recovers");

  // ---- B1.3 action bars ----
  errors.length = 0;
  reset();
  const bars = [
    ["settings", "#settings-action-bar", "#settings-apply", "#settings-discard", async () => page.locator("#set-co2-thresh").fill("1100")],
    ["display", "#display-action-bar", "#display-apply", "#display-discard", async () => page.locator("#clock-format24").click()],
    ["lighting", "#lighting-form .action-bar", "#lighting-apply", "#lighting-discard", async () => page.locator("#lighting-mode").selectOption("2")],
    ["pages", "#pages-action-bar", "#page-apply", "#page-discard", async () => page.locator('#page-order input[type="checkbox"]:not([disabled])').first().click()],
  ];
  // Advanced detail shows every field, which is the tallest and widest case.
  await page.evaluate(() => localStorage.setItem("cgdn1-dashboard-detail", JSON.stringify({ global: "advanced" })));
  const sizes = [[320, 568], [390, 844], [430, 932], [820, 1100], [1280, 900]];
  for (const [hash, bar, applyId, discardId, change] of bars) {
    await open(hash, 390, 844);
    await page.locator(bar).waitFor({ timeout: 25000 });
    await page.evaluate(() => { for (const d of document.querySelectorAll("main details")) d.open = true; });
    check(await page.locator(applyId).isHidden() && await page.locator(discardId).isHidden(), `${hash}: clean bar has no Apply or Discard`);
    check(await page.locator(bar).evaluate(e => getComputedStyle(e).position) === "static", `${hash}: clean bar does not float`);
    await change();
    await page.locator(applyId).waitFor({ state: "visible", timeout: 5000 });
    check(await page.locator(discardId).isVisible(), `${hash}: Discard appears with Apply`);
    for (const [width, height] of sizes) {
      await page.setViewportSize({ width, height });
      check(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth) <= 0, `${hash} overflows at ${width}`);
      if (width > 760) continue;
      for (const position of [0, 0.5, 1]) {
        const covered = await page.evaluate(([selector, at]) => {
          scrollTo(0, (document.documentElement.scrollHeight - innerHeight) * at);
          const box = document.querySelector(selector).getBoundingClientRect();
          const nav = document.querySelector(".sidebar").getBoundingClientRect();
          // A sticky bar can only rise as far as its own section reaches.
          const room = document.querySelector(selector).parentElement.getBoundingClientRect().top < nav.top - box.height;
          if (box.height > innerHeight * 0.4) return `bar is ${Math.round(box.height)}px tall`;
          return room && box.bottom > nav.top + 1 && box.top < innerHeight ? `bar ${Math.round(box.top)}-${Math.round(box.bottom)} of ${getComputedStyle(document.querySelector(selector)).position}, nav ${Math.round(nav.top)}, view ${innerHeight}` : "";
        }, [bar, position]);
        check(!covered, `${hash} ${width}: bar overlaps navigation: ${covered}`);
      }
      const hidden = await page.evaluate(() => {
        scrollTo(0, document.documentElement.scrollHeight);
        const view = [...document.querySelectorAll("main .view")].find(v => !v.hidden);
        const nav = document.querySelector(".sidebar").getBoundingClientRect();
        return view.getBoundingClientRect().bottom - nav.top;
      });
      check(hidden <= 1, `${hash} ${width}: page end is covered by ${hidden}px`);
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await page.locator(discardId).focus();
    await page.keyboard.press("Enter");
    await page.locator(applyId).waitFor({ state: "hidden", timeout: 5000 });
    check(await page.evaluate(s => document.querySelector(s).contains(document.activeElement), bar), `${hash}: focus stays in the bar`);
  }

  // ---- B1.5 wording ----
  for (const hash of ["overview", "insights", "weather", "display", "pages", "lighting", "system", "settings", "notifications", "productivity", "history"]) {
    await open(hash);
    await until("#connection", "Device online");
    await page.waitForTimeout(500);
    const found = await page.evaluate(() => document.querySelector("main").innerText
      .match(/V0\.\d|\/api\/|Authoritative|telemetry|collector|[Gg]ateway|1-bpp|rollups/g));
    check(!found, `${hash} shows internal wording: ${found}`);
    for (const [width, height] of [[390, 844], [820, 1100]]) {
      await page.setViewportSize({ width, height });
      check(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth) <= 0, `${hash} overflows at ${width}`);
    }
  }
  check(errors.length === 0, "console errors: " + errors.join(" | "));

  await open("display", 390, 844);
  await until("#live-brightness-val", "6");
  await page.screenshot({ path: "b1-display-mobile.png", fullPage: true });
  await page.goto(origin + "/#settings");
  await page.locator("#set-co2-thresh").fill("1100");
  await page.screenshot({ path: "b1-settings-dirty-mobile.png" });
  world.patch = o => { Object.assign(o.transmission.data, { last_event: "completed", last_event_ts: "garbage" }); delete o.routers.data.r2; };
  await open("system", 1280, 900);
  await page.locator(".render-error").waitFor();
  await page.screenshot({ path: "b1-health-malformed.png", fullPage: true });
  return "B1 dashboard regressions passed (mocked APIs)";
}
