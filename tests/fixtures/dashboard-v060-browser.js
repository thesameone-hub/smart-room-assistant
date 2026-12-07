async (page) => {
  const base = "http://127.0.0.1:8769";
  const assert = (pass, label) => { if (!pass) throw new Error(label); };
  const now = 1750000000;
  const faults = [], commands = [];
  page.on("pageerror", error => faults.push(error.message));
  await page.addInitScript(() => { window.confirm = () => true; });
  let sessions = Array.from({length: 5}, () => [0, 0, 0, ""]);
  let connected = true, revision = 0, definitions = [];
  const schedule = () => ({ v: 1, ts: now, revision, definitions, upcoming: definitions.map(item =>
    ({ due: item.start, title: item.title, kind: item.kind })) });
  await page.route(base + "/api/**", async route => {
    const path = new URL(route.request().url()).pathname;
    let result = {}, status = 200;
    if (path === "/api/v1/overview") result = { generated_at: now, broker_connected: connected,
      status: { state: "fresh", data: { fw: "0.6.0", state: "online" } },
      indoor: { state: "fresh", sample_at: now, data: { temp: 26, rh: 52, co2: 842, pm25: 18, pm1: 3, pm10: 24 } } };
    if (path === "/api/v1/productivity/state") result = { ts: now, sessions: connected ?
      { ts: now, sessions, phase: 0, cycle: 1, rev: 1, policy: [7, 7, 7, 7, 15, 15, 15] } : null, events: { events: [] } };
    if (path === "/api/v1/productivity/schedule") {
      if (route.request().method() === "POST") {
        const body = route.request().postDataJSON();
        if (body.csrf !== "synthetic") status = 403;
        else if (body.revision !== revision) status = 409;
        else if (body.op === "save") { definitions = [{ ...body.item, id: 1 }]; revision++; }
      }
      result = schedule();
    }
    if (path === "/api/v1/control/session") result = { csrf: "synthetic" };
    if (path === "/api/v1/control/set") {
      const body = route.request().postDataJSON();
      if (body.csrf !== "synthetic") status = 403;
      else if (body.op === "productivity") {
        commands.push(body.command);
        if (body.command === "timer start 0 300") sessions[0] = [1, 0, 300, ""];
        if (body.command === "timer pause 0") sessions[0] = [2, 12, 300, ""];
        if (body.command.startsWith("focus start")) sessions[4] = [1, 0, 1500, ""];
        result = { status: "applied", op: "productivity" };
      } else result = { status: "blocked" };
    }
    await route.fulfill({ status, json: result });
  });
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto(base + "/?fixture=v060#productivity");
  await page.evaluate(() => { window.confirm = () => true; });
  const q = selector => page.locator(selector);
  const wait = async predicate => {
    for (let i = 0; i < 120; i++) { if (await predicate()) return; await page.waitForTimeout(100); }
    throw new Error(`Timed out. ${await q("#productivity-status").textContent()} ${faults.join(", ")}`);
  };
  const quick = q("#productivity-presets").getByRole("button", { name: "5 min", exact: true });
  await quick.click();
  await q("#productivity-timers").getByRole("button", { name: "Pause" }).click();
  await wait(async () => (await q("#productivity-timers").textContent()).includes("Paused"));
  assert(commands.includes("timer pause 0"), "Pause was not sent");
  await q("#productivity-focus").getByRole("button", { name: "Start focus" }).click();
  await wait(async () => (await q("#productivity-focus-session").textContent()).includes("Running"));
  const initialCount = commands.length;
  await q("#page-mode").selectOption("advanced");
  assert(await q("#productivity-policy").isVisible(), "Advanced policies unavailable");
  await q("#productivity-new-reminder > summary").click();
  await q("#productivity-schedule [name=title]").fill("Stretch");
  await q("#productivity-schedule [name=repeat]").selectOption("weekdays");
  await q("#productivity-schedule button[type=submit]").click();
  assert((await q("#productivity-feedback").textContent()).includes("weekdays"), "Missing weekday validation");
  await q("#productivity-days input").nth(1).check();
  await q("#page-mode").selectOption("basic");
  assert((await q("#productivity-schedule [name=title]").inputValue()) === "Stretch", "Mode discarded draft");
  assert(commands.length === initialCount, "Mode issued device commands");
  await q("#page-mode").selectOption("advanced");
  revision++;
  await q("#productivity-schedule button[type=submit]").click();
  await wait(async () => (await q("#productivity-feedback").textContent()).includes("draft was kept"));
  assert((await q("#productivity-schedule [name=title]").inputValue()) === "Stretch", "Conflict discarded draft");
  await q("#productivity-schedule button[type=submit]").click();
  await wait(async () => (await q("#productivity-agenda").textContent()).includes("Stretch"));
  await page.screenshot({ path: "desktop.png", fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await q("#page-mode").selectOption("basic");
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "Mobile overflow");
  await page.screenshot({ path: "mobile.png", fullPage: true });
  connected = false;
  await wait(async () => (await q("#productivity-status").textContent()).includes("unavailable"));
  assert(await quick.isDisabled(), "Offline timer control enabled");
  assert(faults.length === 0, faults.join(", "));
  await page.evaluate(() => { document.documentElement.dataset.productivityFixture = "passed"; });
  return "V0.6 browser checks passed";
}
