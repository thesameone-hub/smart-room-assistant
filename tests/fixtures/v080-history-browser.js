async page => {
  const origin = "http://127.0.0.1:8768";
  const time = await page.evaluate(() => new Date(2026,11,5,6,0).getTime()/1000);
  await page.route(origin+"/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/history/indoor")) return route.fulfill({json:{metric:"indoor", generated_at:time,
      points:[[time-120,800,12,22,50],[time-60,1200,null,20,null]]}});
    if (path.includes("/history/")) return route.fulfill({json:{points:[],available:false}});
    return route.fulfill({status:503,json:{}});
  });
  await page.goto(origin+"/#overview");
  await page.locator("#room-history summary").click();
  await page.locator("#room-history-stats").getByText("1000 / 1200 ppm",{exact:false}).waitFor();
  await page.locator("#room-history-period").selectOption("night");
  await page.locator("#room-history-stats").getByText("1/480 observed minutes",{exact:false}).first().waitFor();
  const exported = page.waitForEvent("download");
  await page.locator("#room-history-export").click();
  if ((await exported).suggestedFilename() !== "room-night.csv") throw Error("Missing CSV download");
  for (const width of [390,1280]) {
    await page.setViewportSize({width,height:844});
    if (await page.evaluate(()=>document.documentElement.scrollWidth > innerWidth)) throw Error("Overflow at "+width);
  }
  return "Daily and overnight report, partial coverage and CSV export passed";
}
