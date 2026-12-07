async (page) => {
  const base = "http://127.0.0.1:8769";
  const failures = [], writes = [], calls = [];
  page.on("pageerror", e => failures.push(e.message));
  const pages = { status: "applied", order: "019234567abcdefg8", visible: 131071, effective: 131071, home: 0, page: 0,
    rotate: 130815, shift: 60, dim: 25, night: false, sensors: "0".repeat(84) };
  let appearance = { status: "applied", shift_on: true, shift_dist: 1, shift_x: 0, shift_y: 0, pattern: "off" };
  let settings = { status: "applied", protect_mode: 0, dim_after: 2, sleep_after: 15, touch_wake: true,
    pm25_thresh: 25, co2_thresh: 1000, notify_on: true, notify_wake: false, notify_ttl: 20 };
  let lighting = { status: "applied", mode: 0, scale: 0, brightness: 80, manual_brightness: 50, color: "34a853",
    regional: 3, pm_targets: [35,50,15,54,15,45,30,50], pm25_buffer: 5, pm10_buffer: 10 };
  await page.route(base + "/api/**", async route => {
    const path = new URL(route.request().url()).pathname;
    let json = {};
    if (path === "/api/v1/overview") json = { broker_connected: true,
      status: { state: "fresh", sample_at: 1750000000, data: { state: "online", fw: "0.5.3" } },
      indoor: { state: "fresh", sample_at: 1750000000, data: { lvl: 6, pm25: 22, pm10: 37, temp: 26, rh: 53, co2: 625, pm1: 13 } },
      generated_at: 1750000000 };
    if (path === "/api/v1/control/state") json = pages;
    if (path === "/api/v1/control/session") json = { csrf: "synthetic" };
    if (path === "/api/v1/control/set") {
      const body = route.request().postDataJSON();
      calls.push(body.op);
      if (body.op === "read_pages") json = pages;
      else if (body.op === "read_settings") json = settings;
      else if (body.op === "read_lighting") json = lighting;
      else if (body.op === "read_appearance") json = appearance;
      else {
        writes.push(body);
        if (body.op === "oled_timers") json = settings = { ...settings, ...body };
        if (body.op === "protection") {
          Object.assign(pages, { shift: body.shift, dim: body.dim });
          appearance = { ...appearance, shift_on: body.shift_on, shift_dist: body.shift_dist };
          json = pages;
        }
        if (body.op === "brightness") json = { status: "blocked" };
      }
    }
    await route.fulfill({ json });
  });
  const q = selector => page.locator(selector);
  const require = (condition, message) => { if (!condition) throw new Error(message); };
  const idle = async predicate => { for (let i=0; i<120; i++) { if (await predicate()) return; await new Promise(r => setTimeout(r,100)); } throw new Error(`Timed out. calls=${calls}; failures=${failures}; status=${await q("#connection").textContent()}; preset=${await q("#protection-preset").isEnabled()}; feedback=${await q("#settings-feedback").textContent()}`); };
  await page.setViewportSize({width: 1280,height: 720});
  await page.goto(base + "/#settings");
  await idle(async () => await q("#protection-preset").isVisible() && await q("#protection-preset").isEnabled());
  await q("#dashboard-mode").selectOption("advanced");
  require(await q("#set-shift-dist").inputValue() === "1", "Device readback 1 px was not displayed");
  await q("#protection-preset").selectOption("balanced");
  require(await q("#set-shift-dist").inputValue() === "2", "Balanced did not stage 2 px");
  require((await q("#protection-changes").innerText()).includes("1 px → 2 px"), "Change summary missing");
  await q("#page-mode").selectOption("basic");
  require(!await q("#set-shift-dist").isVisible(), "Page override did not hide technical control");
  await q("#page-mode").selectOption("inherit");
  require(await q("#set-shift-dist").inputValue() === "2", "Disclosure lost draft");
  require(writes.length === 0, "Staging or disclosure sent a command");
  await page.screenshot({path: "v053-desktop.png", fullPage: true});
  await q("#settings-apply").click();
  await idle(async () => (await q("#settings-feedback").innerText()).includes("Partially applied"));
  require(!writes.some(body => "notify_wake" in body), "Protection apply carried notification permissions");
  require(await q("#set-shift-dist").inputValue() === "2", "Pixel shift readback failed");
  require(await q("#set-protect-brightness").inputValue() === "3", "Rejected brightness draft was lost");
  await page.setViewportSize({width: 390,height: 844});
  await q("#page-mode").selectOption("basic");
  require(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "Mobile horizontal overflow");
  await page.screenshot({path: "v053-mobile.png", fullPage: true});
  await page.reload();
  await q("#protection-preset").waitFor({state:"visible"});
  require(await q("#dashboard-mode").inputValue() === "advanced" && await q("#page-mode").inputValue() === "basic", "Modes did not persist");
  await page.locator('nav a[href="#lighting"]').click();
  await q("#lighting-scale").selectOption("2");
  require((await q("#lighting-regional-summary").innerText()).includes("35 µg/m³ → 15 µg/m³"), "Regional change summary incorrect");
  await page.locator('nav a[href="#pages"]').click();
  await q("#page-vis-2").selectOption("1");
  require((await q("#page-save-state").innerText()).includes("Enter both PM1.0 levels"), "PM1.0 setup guidance missing");
  require(await q("#page-apply").isDisabled(), "Incomplete PM1.0 target can be applied");
  require(failures.length === 0, failures.join(" | "));
  console.log("Readback, staged presets, partial failure, disclosure, mobile bounds, regional summary and PM1.0 passed");
}
