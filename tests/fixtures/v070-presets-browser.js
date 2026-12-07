async page => {
  const origin = "http://127.0.0.1:8768";
  const devicePages = {
    status: "applied", order: "012345679abcdefgh8", visible: 262143, effective: 262143,
    home: 0, page: 0, rotate: 0, shift: 60, dim: 25, sensors: "0".repeat(84),
  };
  const object = {schema: 1, kind: "dwell", key: 17, seconds: 60, pinned: true};
  const library = {schema: 1, revision: 4, objects: [object]};
  const device = {...object, seconds: 0, pinned: false, boot: 7, revision: 2, storage: "ram"};
  const clockDevice = {schema: 1, kind: "clock", key: 0, footer: 0, show_time: true};
  const palette = {schema:1,kind:"palette",key:0,rgb:65280,enabled:false};
  const layoutDevice = {schema:1,kind:"layout",key:18,name:"",layout:0,widgets:"",before:8,visible:false,rotate:false,home:false};
  const writes = [];
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route(origin + "/api/**", async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    let json = {};
    if (path.endsWith("/overview")) {
      const now = Math.floor(Date.now() / 1000);
      json = {broker_connected: true, generated_at: now,
        status: {state: "fresh", sample_at: now, data: {state: "online", fw: "0.7.0", custom_schema: 1, custom_types: 15}}};
    } else if (path.endsWith("/session")) json = {csrf: "fixture"};
    else if (path.endsWith("/control/state")) json = devicePages;
    else if (path.endsWith("/customization")) {
      if (request.method() === "POST") {
        const saved = request.postDataJSON();
        if (saved.revision !== library.revision || saved.csrf !== "fixture")
          return route.fulfill({status: 409, json: {}});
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
        writes.push("device");
        if (body.boot !== device.boot || body.revision !== device.revision)
          return route.fulfill({json: {status: "blocked", reason: "conflict"}});
        if (body.kind === "layout") {
          for (const key of Object.keys(layoutDevice)) layoutDevice[key] = body[key];
        } else if (body.kind === "palette") Object.assign(palette,{rgb:body.rgb,enabled:body.enabled});
        else if (body.kind === "clock") Object.assign(clockDevice, {footer: body.footer, show_time: body.show_time});
        else Object.assign(device, {seconds: body.seconds, pinned: body.pinned});
        device.revision++;
      }
      if (["custom_set", "custom_read"].includes(body.op))
        json = {...(body.kind === "palette" ? palette : body.kind === "layout" ? layoutDevice : body.kind === "clock" ? clockDevice : device), boot: device.boot, revision: device.revision,
          storage: "ram", op: body.op, status: "applied"};
    }
    return route.fulfill({json});
  });
  await page.goto(origin + "/#pages");
  await page.locator("#page-mode").selectOption("advanced");
  await page.locator("#page-cfg-17").click();
  const editor = page.getByRole("group", {name: "Rotation override"}).filter({visible: true});
  const click = name => editor.getByRole("button", {name, exact: true}).click();
  const seconds = editor.getByRole("spinbutton");
  const output = editor.locator("output");
  const message = text => output.filter({hasText: text}).waitFor();
  const check = (value, label) => { if (!value) throw new Error(label); };
  await click("Read device");
  await message("Device: global");
  await click("Read Router preset");
  await message("Router preset: 60");
  await click("Load saved values into draft");
  await click("Export draft");
  check(JSON.parse(await editor.getByRole("textbox").inputValue()).key === 17, "Export page ID");
  await editor.getByRole("textbox").fill(JSON.stringify({...object, seconds: 90}));
  await click("Preview import");
  check(await seconds.inputValue() === "90" && writes.length === 0, "Import stages draft");
  await click("Save draft on Router");
  await message("Router preset: 90");
  device.revision++;
  await click("Apply to device");
  await message("Device settings changed");
  await click("Read device");
  await message("Device: global");
  check(await seconds.inputValue() === "90", "Conflict discarded draft");
  await click("Apply to device");
  await message("Device: 90");
  await page.locator("#page-transfer summary").click();
  await page.locator("#page-transfer-export").click();
  const feedback = page.locator("#page-transfer-feedback");
  await feedback.filter({hasText: "Exported 1"}).waitFor();
  const bundle = JSON.parse(await page.locator("#page-transfer-json").inputValue());
  check(bundle.objects[0].seconds === 90, "Export omitted saved value");
  bundle.objects[0].seconds = 120;
  bundle.objects.push({...object, key: 0});
  await page.locator("#page-transfer-json").fill(JSON.stringify(bundle));
  await page.locator("#page-transfer-preview").click();
  await feedback.filter({hasText: "2 page drafts differ"}).waitFor();
  await page.locator("#page-transfer-choices input").last().uncheck();
  await page.locator("#page-transfer-stage").click();
  await feedback.filter({hasText: "Staged 1 page"}).waitFor();
  check(await seconds.inputValue() === "120", "Selected draft did not change");
  await page.locator("#page-cfg-0").click();
  const clock = page.locator("#page-row-0").getByRole("group", {name: "Rotation override"});
  check(await clock.getByRole("spinbutton").inputValue() === "0", "Unselected draft changed");
  const summary = page.getByRole("group", {name: "Clock summary"});
  await summary.getByLabel("Summary footer").selectOption("7");
  await summary.getByLabel("Show time").uncheck();
  await summary.getByRole("button", {name: "Export draft"}).click();
  const exported = JSON.parse(await summary.getByRole("textbox").inputValue());
  check(exported.footer === 7 && exported.show_time === false && exported.kind === "clock", "Clock draft export");
  await summary.getByRole("button", {name: "Read device"}).click();
  await summary.locator("output").filter({hasText: "Device: Stored layout"}).waitFor();
  await summary.getByRole("button", {name: "Apply to device"}).click();
  await summary.locator("output").filter({hasText: "Device: Active focus or timer, time hidden"}).waitFor();
  await page.locator("#widget-designer summary").click();
  const slot = page.getByRole("group", {name: "Custom page 1",exact:true});
  await slot.getByRole("button",{name:"Read device"}).click();
  await slot.locator("output").filter({hasText:"Device: Empty"}).waitFor();
  await slot.getByLabel("Starting template").selectOption("1");
  await slot.getByRole("button",{name:"Use template"}).click();
  await slot.getByLabel("Make Home").check();
  await slot.getByRole("button",{name:"Apply to device"}).click();
  await slot.locator("output").filter({hasText:"Device: Environment overview"}).waitFor({timeout:12000}).catch(async () => {
    throw new Error("Widget apply: " + await slot.locator("output").textContent() + " receipt " + JSON.stringify(layoutDevice) + " / " + errors.join());
  });
  check(layoutDevice.widgets === "fghd" && layoutDevice.home, "Widget layout apply");
  await slot.getByLabel("Preview scale").selectOption("2");
  await slot.getByLabel("Preview readings").selectOption("1");
  const preview = slot.locator("canvas");
  const sampleImage = await preview.evaluate(canvas => canvas.toDataURL());
  await slot.getByLabel("Preview readings").selectOption("2");
  check(sampleImage !== await preview.evaluate(canvas => canvas.toDataURL()), "Unavailable preview reused sample");
  await slot.getByLabel("Dim preview").check();
  await slot.getByLabel("Show safe margin").check();
  await page.setViewportSize({width: 390, height: 844});
  check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "Mobile overflow");
  await page.locator('nav.primary a[href="#lighting"]').click();
  await page.locator("#page-mode").selectOption("advanced");
  await page.locator("#palette-editor summary").click();
  const good = page.getByRole("group",{name:"Good",exact:true});
  await page.locator("#palette-preset").selectOption("night");
  await page.locator("#palette-stage").click();
  check(await good.getByLabel("Event colour").inputValue() === "#10291a", "Night scheme failed to stage");
  await good.getByRole("button",{name:"Read device"}).click();
  await good.locator("output").filter({hasText:"Device: #00ff00"}).waitFor();
  await good.getByLabel("Event colour").fill("#224466");
  await good.getByLabel("Use custom colour").check();
  await good.getByRole("button",{name:"Apply to device"}).click();
  await good.locator("output").filter({hasText:"Device: #224466, enabled"}).waitFor();
  check(writes.join() === "library,device,device,device,device,device" && !errors.length, "Unexpected writes or browser errors: " + errors);
  return "Page 17 import, export, Router save, stale revision, readback and mobile width passed";
}
