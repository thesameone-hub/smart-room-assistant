async page => {
  // Serve integrations/dashboard on 8768 and generate the archive first:
  //   CGDN1_ARCHIVE_OUT=integrations/dashboard/.qa-archive.json node tests/fixtures/v080-analytics.cjs
  const origin = "http://127.0.0.1:8768";
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  const response = await page.request.get(origin + "/.qa-archive.json");
  const archive = await response.json();
  const posts = [];
  await page.route(origin + "/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/v1/archive/0") return route.fulfill({ json: archive });
    if (path === "/api/v1/control/session") return route.fulfill({ json: { csrf: "a".repeat(32) } });
    if (path === "/api/v1/report-config" && route.request().method() === "POST") {
      const body = route.request().postDataJSON();
      posts.push([path, body]);
      archive.report.windows = { mode: "custom", source: "custom", day: body.day, night: body.night };
      return route.fulfill({ json: archive.report });
    }
    if (path === "/api/v1/report-config") return route.fulfill({ json: archive.report });
    if (path === "/api/v1/archive-delete") {
      posts.push([path, route.request().postDataJSON()]);
      return route.fulfill({ json: { deleted: {} } });
    }
    return route.fulfill({ status: 503, json: {} });
  });
  await page.goto(origin + "/#history");
  await page.locator("#page-mode").selectOption("advanced");
  await page.locator("#archive-status").getByText("half-hour records", { exact: false }).waitFor();
  const expect = (id, text) => page.locator(id).getByText(text, { exact: false }).first().waitFor();
  await expect("#archive-patterns", "07:00 is usually higher");
  await expect("#archive-threshold", "Days exceeded");
  await expect("#archive-predictions", "1 reached");
  await expect("#archive-actions", "Improving: 1");
  await expect("#archive-activity", "KiB");
  await expect("#archive-storage", "history is lost when the Router restarts");
  await page.locator("#archive-filter").selectOption("infrastructure");
  if (await page.locator("#archive-timeline li").count() !== 1) throw Error("Timeline filter");
  await page.locator("#archive-metric").selectOption("temp");
  await expect("#archive-threshold", "Available for CO");
  await page.locator("#archive-metric").selectOption("co2");
  await page.locator("#archive-level").selectOption("3");
  await expect("#archive-threshold", "0 of");
  await page.locator("#archive-report-kind").selectOption("night");
  await expect("#archive-report-range", "minutes observed");
  await expect("#archive-scheduled", "Overnight");
  await page.locator("summary", { hasText: "Reporting windows" }).click();
  if (!(await page.locator("#archive-night-start").isDisabled())) throw Error("Device mode must not be editable");
  await page.locator("#archive-window-mode").selectOption("custom");
  await page.locator("#archive-night-start").fill("23:30");
  await page.locator("#archive-window-save").click();
  await expect("#archive-window-status", "Independent windows saved");
  await expect("#archive-report-range", "11:30");
  if (posts[0][1].night[0] !== 1410 || posts[0][1].csrf.length !== 32) throw Error("Window request body");
  await page.locator("#archive-report-kind").selectOption("week");
  await expect("#archive-report-range", "incomplete");
  if (await page.locator("#archive-report-back option").count() !== 12) throw Error("Weekly history selector");
  // The Overview report follows the same saved window.
  await page.evaluate(() => { location.hash = "#overview"; });
  const window = await page.evaluate(() => window.Cgdn1Views.reportWindow("night", new Date(2026, 10, 6, 10).getTime() / 1000,
    { windows: { day: [0, 0], night: [1410, 420] } }).map(t => new Date(t * 1000).getHours() * 60 + new Date(t * 1000).getMinutes()));
  if (window[0] !== 1410 || window[1] !== 420) throw Error("Overview window differs: " + window);
  await page.evaluate(() => { location.hash = "#history"; });
  await page.locator("#archive-delete-category").selectOption("outdoor");
  await page.evaluate(() => { window.confirm = () => false; });
  await page.locator("#archive-delete").click();
  if (posts.length !== 1) throw Error("Deleted without confirmation");
  await page.evaluate(() => { window.confirm = () => true; });
  await page.locator("#archive-delete").click();
  await expect("#archive-delete-status", "Deleted outdoor");
  if (posts[1][1].confirm !== "outdoor") throw Error("Delete request body");
  await page.locator("#archive-metric").selectOption("out_temp");
  await expect("#archive-chart-range", "Outdoor temperature");
  for (const [button, suffix] of [["#archive-export-csv", ".csv"], ["#archive-export-events", ".csv"], ["#archive-export-json", ".json"]]) {
    const wait = page.waitForEvent("download");
    await page.locator(button).click();
    if (!(await wait).suggestedFilename().endsWith(suffix)) throw Error("Export " + button);
  }
  for (const width of [390, 1280]) {
    await page.setViewportSize({ width, height: 844 });
    if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)) throw Error("Overflow at " + width);
    await page.screenshot({ path: `history-${width}.png`, fullPage: true });
  }
  await page.unroute(origin + "/api/**");
  await page.route(origin + "/api/**", route => route.fulfill({ status: 503, json: {} }));
  await page.locator("#archive-refresh").click();
  await expect("#archive-status", "unavailable");
  if (errors.length) throw Error(errors.join("; "));
  return "History view: analytics, filters, windows, exports, layout and unavailable state passed";
}
