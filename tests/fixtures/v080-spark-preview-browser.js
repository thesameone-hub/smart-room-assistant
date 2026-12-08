async page => {
  // Serve integrations/dashboard on 8768. Renders the sparkline widgets through the real preview module.
  const origin = "http://127.0.0.1:8768";
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  await page.route(origin + "/api/**", route => route.fulfill({ status: 503, json: {} }));
  await page.goto(origin + "/#overview");
  const lit = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 320; canvas.height = 256; canvas.id = "spark-qa";
    canvas.style.width = "640px";
    document.body.prepend(canvas);
    const labels = new Array(24).fill("x").concat(["CO2 6h", "PM2.5 6h"]);
    const count = mode => {
      window.Cgdn1OledPreview.renderWidgets(canvas, { name: "History", widgets: "yz", layout: 1 }, labels, false,
        { appearance: undefined, indoor: {} }, mode);
      return canvas.getContext("2d").getImageData(0, 0, 320, 256).data.filter((v, i) => i % 4 === 1 && v > 120).length;
    };
    return { unavailable: count(2), sample: count(1) };
  });
  if (!(lit.sample > lit.unavailable)) throw Error("Sample sparkline not drawn: " + JSON.stringify(lit));
  await page.locator("#spark-qa").screenshot({ path: "spark.png" });
  if (errors.length) throw Error(errors.join("; "));
  return lit;
}
