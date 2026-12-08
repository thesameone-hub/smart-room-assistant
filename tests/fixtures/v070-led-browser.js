async page => {
  // Serve integrations/dashboard on 127.0.0.1:8768 (python -m http.server); all /api calls are synthetic.
  const origin = "http://127.0.0.1:8768";
  const devicePages = {status: "applied", order: "012345679abcdefgh8", visible: 262143, effective: 262143,
    home: 0, page: 0, rotate: 0, shift: 60, dim: 25, sensors: "0".repeat(84)};
  const led = {schema: 1, kind: "led_effect", key: 0, source: 0, effect: 0, period: 4, quiet_pct: 100};
  const palette = {schema: 1, kind: "palette", key: 0, rgb: 65280, enabled: false};
  const library = {schema: 1, revision: 4, objects: []};
  const device = {boot: 7, revision: 2};
  const writes = [], errors = [];
  page.on("pageerror", e => errors.push(e.message));
  await page.route(origin + "/api/**", async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    let json = {};
    if (path.endsWith("/overview")) {
      const now = Math.floor(Date.now() / 1000);
      json = {broker_connected: true, generated_at: now,
        status: {state: "fresh", sample_at: now, data: {state: "online", fw: "0.7.0", custom_schema: 1, custom_types: 31}}};
    } else if (path.endsWith("/session")) json = {csrf: "fixture"};
    else if (path.endsWith("/control/state")) json = devicePages;
    else if (path.endsWith("/customization")) {
      if (request.method() === "POST") {
        const saved = request.postDataJSON();
        if (saved.revision !== library.revision || saved.csrf !== "fixture") return route.fulfill({status: 409, json: {}});
        library.objects = library.objects.filter(o => o.kind !== saved.object.kind || o.key !== saved.object.key);
        library.objects.push(saved.object);
        library.revision++;
        writes.push("library");
      }
      json = library;
    } else if (path.endsWith("/control/set")) {
      const body = request.postDataJSON();
      if (body.op === "read_pages") json = {...devicePages, op: body.op};
      if (body.op === "custom_set") {
        writes.push("device:" + body.kind);
        if (body.boot !== device.boot || body.revision !== device.revision)
          return route.fulfill({json: {status: "blocked", reason: "conflict"}});
        if (body.kind === "led_effect") for (const k of ["source", "effect", "period", "quiet_pct"]) led[k] = body[k];
        else if (body.kind === "palette") Object.assign(palette, {rgb: body.rgb, enabled: body.enabled});
        device.revision++;
      }
      if (["custom_set", "custom_read"].includes(body.op))
        json = {...(body.kind === "led_effect" ? led : palette), boot: device.boot, revision: device.revision,
          storage: "ram", op: body.op, status: "applied"};
    }
    return route.fulfill({json});
  });
  const check = (v, label) => { if (!v) throw new Error(label); };
  await page.goto(origin + "/#lighting");
  check(await page.locator("#palette-editor").isHidden(), "Basic mode must hide LED advanced controls");
  await page.locator("#page-mode").selectOption("advanced");
  await page.locator("#palette-editor summary").click();
  const group = page.getByRole("group", {name: "Automatic LED behaviour", exact: true}).filter({visible: true});
  page.setDefaultTimeout(8000);
  const click = name => group.getByRole("button", {name, exact: true}).click().catch(e => { throw new Error("click " + name + ": " + e.message.split("\n")[0]); });
  const out = group.locator("output");
  const source = group.getByLabel("Colour source"), effect = group.locator("select").nth(1);
  const period = group.getByLabel("Effect period (seconds)"), quiet = group.getByLabel("Night brightness (%)");
  await group.waitFor();
  check(await source.locator("option").count() === 10 && await effect.locator("option").count() === 4, "Option counts " + await source.locator("option").count() + "/" + await effect.locator("option").count() + " groups " + await page.getByRole("group").evaluateAll(g=>g.map(x=>x.textContent.slice(0,25)).join("|")));
  await click("Read device");
  await out.filter({hasText: "Device:"}).waitFor();
  check(await source.inputValue() === "0" && await period.inputValue() === "4", "Device readback");
  // Invalid period must not reach the device.
  await source.selectOption("5"); await effect.selectOption("2");
  await period.fill("11"); await quiet.fill("25");
  const before = writes.length;
  await click("Apply to device");
  await page.waitForTimeout(500);
  check(writes.length === before && led.period === 4, "Invalid period reached device");
  await period.fill("1");
  await click("Apply to device"); await page.waitForTimeout(300);
  check(writes.length === before, "Low period reached device");
  await period.fill("3");
  // Export / import
  await click("Export draft");
  const exported = JSON.parse(await group.getByRole("textbox").inputValue());
  check(exported.kind === "led_effect" && exported.source === 5 && exported.effect === 2 && exported.period === 3 && exported.quiet_pct === 25, "Export content");
  await group.getByRole("textbox").fill(JSON.stringify({...exported, quiet_pct: 40}));
  await click("Preview import");
  check(await quiet.inputValue() === "40" && writes.length === before, "Import must stage without writing");
  await click("Read Router preset");
  await out.filter({hasText: "Router preset"}).waitFor();
  await click("Save draft on Router");
  await out.filter({hasText: "Router preset"}).waitFor();
  for (let i = 0; i < 40 && !library.objects.length; i++) await page.waitForTimeout(100);
  check(library.objects.some(o => o.kind === "led_effect" && o.quiet_pct === 40), "Router save " + JSON.stringify(library) + await out.textContent());
  // Revision conflict keeps the draft.
  device.revision++;
  await click("Apply to device");
  await page.waitForTimeout(500);
  check(led.source === 0, "Conflict wrote to device");
  check(await quiet.inputValue() === "40" && await period.inputValue() === "3", "Conflict discarded draft");
  await click("Read device");
  await out.filter({hasText: "Device:"}).waitFor();
  await source.selectOption("5"); await effect.selectOption("2"); await period.fill("3"); await quiet.fill("40");
  await click("Apply to device");
  await page.waitForFunction(() => true);
  for (let i = 0; i < 40 && led.source !== 5; i++) await page.waitForTimeout(100);
  check(led.source === 5 && led.effect === 2 && led.period === 3 && led.quiet_pct === 40, "Authoritative apply");
  await click("Read device");
  await out.filter({hasText: "Device:"}).waitFor();
  check(await quiet.inputValue() === "40" && await source.inputValue() === "5", "Authoritative readback");
  // Palette interaction in the same drawer.
  const good = page.getByRole("group", {name: "Good", exact: true});
  await good.getByRole("button", {name: "Read device"}).click();
  await good.locator("output").filter({hasText: "Device: #00ff00"}).waitFor();
  await good.getByLabel("Event colour").fill("#224466");
  await good.getByLabel("Use custom colour").check();
  await good.getByRole("button", {name: "Apply to device"}).click();
  await good.locator("output").filter({hasText: "Device: #224466, enabled"}).waitFor();
  check(led.source === 5, "Palette write disturbed LED behaviour");
  // Mobile layout
  await page.setViewportSize({width: 390, height: 844});
  check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "Mobile overflow");
  await page.setViewportSize({width: 1280, height: 720});
  check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "Desktop overflow");
  check(!errors.length, "Browser errors: " + errors);
  return "LED behaviour: validation, import/export, conflict draft, readback, palette, desktop/mobile passed; writes " + writes.join();
}
