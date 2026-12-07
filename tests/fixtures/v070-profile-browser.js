async page => {
  const origin = "http://127.0.0.1:8768", current = "1000,25,3,0,0,0,65280,0,1320,420,1,1,3,1";
  let slot = {name:"",values:Array(14).fill("-").join(",")}, revision = 1, applied = 0;
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  await page.route(origin + "/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    let json = {};
    if (path.endsWith("/overview")) json = {broker_connected:true,generated_at:Math.floor(Date.now()/1000),status:{state:"fresh",data:{state:"online",fw:"0.7.0",custom_schema:1,custom_types:127}}};
    if (path.endsWith("/control/state")) json = {order:"012345679abcdefgh8",visible:262143,effective:262143,home:0,page:0,rotate:0,shift:60,dim:25,sensors:"0".repeat(84)};
    if (path.endsWith("/session")) json = {csrf:"fixture"};
    if (path.endsWith("/control/set")) {
      const body = route.request().postDataJSON();
      if (body.op === "custom_set") {
        if (body.revision !== revision || body.boot !== 7) throw Error("Unexpected lease");
        slot = {name:body.name,values:body.values}; revision++;
      }
      if (body.op === "profile_apply") {
        if (body.expected !== current || body.revision !== revision || body.boot !== 7) throw Error("Stale review");
        applied++; revision++;
      }
      if (body.op === "read_pages") return route.fulfill({json:{op:body.op,status:"applied",order:"012345679abcdefgh8",visible:262143,effective:262143,home:0,page:0,rotate:0,shift:60,dim:25,sensors:"0".repeat(84)}});
      json = {...slot, schema:1,key:1,kind:"profile",id:"f".repeat(32),op:body.op,status:"applied",
        active:applied,failed:0,current,revision,boot:7,storage:"ram"};
    }
    return route.fulfill({json});
  });
  await page.goto(origin+"/#lighting");
  await page.locator("#page-mode").selectOption("advanced");
  await page.locator("#profile-editor summary").click();
  const slot1 = page.getByRole("group",{name:"Room profile 1",exact:true});
  const button = name => slot1.getByRole("button",{name,exact:true});
  await button("Read device").click();
  await slot1.locator("output").filter({hasText:"Last activated"}).waitFor();
  await slot1.getByLabel("Starting template").selectOption("Work");
  await button("Stage template").click();
  await button("Store definition on device").click();
  await slot1.locator("output").filter({hasText:"3 → 4"}).waitFor();
  if (slot.values !== "-,-,4,-,1,-,-,-,-,-,-,-,-,-") throw Error("Ownership changed");
  await button("Activate reviewed profile").click();
  await slot1.locator("output").filter({hasText:"All owned fields applied"}).waitFor();
  if (applied !== 1) throw Error("Activation count");
  for (const width of [1280,390]) {
    await page.setViewportSize({width,height:844});
    if (await page.evaluate(()=>document.documentElement.scrollWidth > innerWidth)) throw Error("Horizontal overflow at "+width);
  }
  if (errors.length) throw Error(errors.join(", "));
  return "Profile draft, readback, review and activation passed at desktop and mobile widths";
}
