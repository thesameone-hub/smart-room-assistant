async page => {
  const origin = new URL(page.url()).origin;
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("console", line => { if (line.type() === "error") errors.push(line.text()); });
  const views = ["overview", "weather", "display", "pages", "notifications", "lighting",
    "settings", "infrastructure", "system"];
  const verified = [];
  for (const [name, width, height] of [["desktop", 1280, 720], ["mobile", 390, 844]]) {
    await page.setViewportSize({width, height});
    await page.goto(origin + "/");
    await page.getByText("Sample data", {exact: false}).waitFor();
    const navigation = await page.locator("nav a[href^='#']").evaluateAll(nodes => nodes.map(node => node.hash.slice(1)));
    if (navigation.join(",") !== views.join(",")) throw new Error("Dashboard navigation differs");
    for (const view of views) {
      await page.locator("nav a[href='#" + view + "']").click();
      await page.locator("#" + view + ".view").waitFor({state: "visible"});
      const widths = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
      if (widths[0] > widths[1] + 1) throw new Error(name + " horizontal overflow on " + view);
      verified.push(name + " " + view);
    }
    await page.locator("nav a[href='#weather']").click();
    await page.getByRole("link", {name: "Weather data by Open-Meteo"}).first().waitFor({state: "visible"});
    await page.getByRole("link", {name: "CAMS", exact: true}).waitFor({state: "visible"});
    await page.getByRole("link", {name: "Open-Meteo and CAMS data credits"}).click();
    await page.getByRole("heading", {name: "Weather and air quality credits"}).waitFor();
    await page.getByRole("link", {name: "Back to Weather"}).click();
    await page.locator("#weather.view").waitFor({state: "visible"});
  }
  if (errors.length) throw new Error(JSON.stringify(errors));
  return verified;
}
