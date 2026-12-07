// Capture 12 deterministic synthetic dashboard views at desktop (1280px) and mobile (390px)
// via `playwright-cli run-code --filename screenshot_views.js`.
// All /api/** calls are mocked locally; no router, MQTT broker, or live device is contacted.
async page => {
  const origin = new URL(page.url()).origin;
  const FIXED_SEC = 1796638500; // 2026-12-07T10:15:00Z
  const FIXED_MS = FIXED_SEC * 1000;
  const errors = [];
  page.on("pageerror", e => errors.push(String(e)));

  await page.addInitScript(fixedMs => {
    const RealDate = Date;
    class FrozenDate extends RealDate {
      constructor(...args) {
        if (args.length === 0) super(fixedMs);
        else super(...args);
      }
      static now() { return fixedMs; }
    }
    FrozenDate.UTC = RealDate.UTC;
    FrozenDate.parse = RealDate.parse;
    window.Date = FrozenDate;
  }, FIXED_MS);

  const fresh = (data, age = 15) => ({
    state: "fresh",
    sample_at: FIXED_SEC - age,
    received_at: FIXED_SEC - age,
    data,
  });

  const buildOverview = () => {
    const hourBase = FIXED_SEC - (FIXED_SEC % 3600) + 3600;
    const hourly = Array.from({ length: 24 }, (_, i) => {
      const t = Math.round(16 + 5 * Math.sin(((i + 8) / 24) * Math.PI * 2));
      const p = i >= 14 && i <= 17 ? 25 : 0;
      const w = p > 0 ? 61 : (i % 5 === 0 ? 2 : 0);
      const day = ((Math.floor(hourBase / 3600) + i) % 24 >= 6 && (Math.floor(hourBase / 3600) + i) % 24 < 18) ? "1" : "0";
      return `${String(t + 40).padStart(3, "0")}${String(w).padStart(2, "0")}${day}${String(p).padStart(3, "0")}`;
    }).join("");
    return {
      broker_connected: true,
      generated_at: FIXED_SEC,
      fixture: false,
      device_webui_url: "http://192.0.2.50/",
      status: fresh({ state: "online", fw: "1.0.0-rc3", custom_schema: 1, custom_types: 127 }, 10),
      indoor: fresh({ temp: 22.8, rh: 52.0, co2: 1085, pm25: 19, pm1: 14, pm10: 24, lvl: 4, heap: 118400 }, 14),
      recommendation: {
        severity: "HIGH",
        action: "Open a window",
        reason: "CO2 1085 ppm (rising); outdoor air is cleaner than indoors.",
        snoozed: false,
      },
      weather: fresh({ src: "open-meteo", temp_c: 20.4, rh: 61, wmo: 2 }, 320),
      aqi: fresh({ src: "open-meteo", pm25: 11.2, pm10: 18.0, us_aqi: 47 }, 320),
      forecast: fresh({
        v: 1, ts: FIXED_SEC - 320, src: "open-meteo",
        base: hourBase,
        until: hourBase + 23 * 3600,
        hi: 24,
        lo: 14,
        hourly,
      }, 320),
      transmission: fresh({
        src: "transmission", avail: true, err: null, active: 1, queued: 1,
        down_bps: 2450000, up_bps: 180000, progress: 64, failed: 2,
      }, 18),
      nas: fresh({
        src: "nas", mounted: true, disk_ok: true, power: "standby", smart: "passed",
        used_pct: 42, avail_gb: 580, total_gb: 1000, temp_c: 34,
      }, 45),
      backup: fresh({
        src: "backup", state: "completed", last_attempt_ts: FIXED_SEC - 21600,
        last_success_ts: FIXED_SEC - 21570, duration_s: 28, next_ts: FIXED_SEC + 583200,
        r_ok: 4, r_total: 4, routers: "r1:ok,r2:ok,r3:ok,r4:ok",
        last_event: "completed", last_event_ts: FIXED_SEC - 21570,
      }, 45),
      network: fresh({
        gw: "ok", inet: "ok", dns: "ok", mqtt: "ok", ts_online: true, ts_state: "Running",
        svc_down: 0, maint: false, err: null, load: 0.18, ram_pct: 36, temp_c: 54,
        up_s: 172800, iface: "br-lan", rx_kbs: 42.5, tx_kbs: 11.2,
      }, 20),
      routers: fresh({
        online: 4, total: 4, r1: "ok", r2: "ok", r3: "ok", r4: "ok",
        r1_ms: 2, r1_f: 0, r2_ms: 4, r2_f: 0, r3_ms: 1, r3_f: 0, r4_ms: 3, r4_f: 0,
      }, 20),
    };
  };

  const buildHistory = metric => {
    const start = FIXED_SEC - 21600;
    const pts = [];
    for (let ts = start - (start % 60); ts <= FIXED_SEC; ts += 300) {
      const i = (ts - start) / 300;
      const co2 = Math.round(740 + i * 4.8 + 45 * Math.sin(i / 6));
      const pm25 = Math.round((14 + 4 * Math.cos(i / 8)) * 10) / 10;
      const temp = Math.round((22.2 + 0.6 * Math.sin(i / 10)) * 10) / 10;
      const rh = Math.round(50 + 4 * Math.cos(i / 9));
      if (metric === "indoor") pts.push([ts, co2, pm25, temp, rh]);
      else pts.push([ts, metric === "co2" ? co2 : metric === "pm25" ? pm25 : metric === "temp" ? temp : rh]);
    }
    return { metric, points: pts, generated_at: FIXED_SEC, available: true };
  };

  const buildArchive = () => {
    const slotBase = FIXED_SEC - (FIXED_SEC % 1800) - 48 * 1800;
    const rows = Array.from({ length: 48 }, (_, idx) => {
      const t = slotBase + idx * 1800;
      const cMean = Math.round(740 + (idx % 24) * 14);
      const pMean = Math.round(145 + (idx % 12) * 4);
      const p1Mean = Math.round(105 + (idx % 10) * 3);
      const p10Mean = Math.round(210 + (idx % 12) * 5);
      return [
        t, 30,
        [30, (cMean - 40) * 10, (cMean + 55) * 10, cMean * 300, idx > 8 ? 15 : 0, idx > 14 ? 8 : 0, 0, 0],
        [30, 120, 240, pMean * 30, 8, 0, 0, 0],
        [30, 218, 234, 226 * 30],
        [30, 490, 560, 520 * 30],
        118400,
        [30, 95, 160, p1Mean * 30],
        [30, 190, 290, p10Mean * 30],
        [[30, 180, 220, 200 * 30], [30, 580, 640, 610 * 30], [30, 100, 130, 112 * 30], [30, 170, 200, 180 * 30], [30, 440, 490, 470 * 30]],
      ];
    });
    return {
      v: 1,
      generated_at: FIXED_SEC,
      page: 0,
      pages: 1,
      retention_days: 30,
      stored_days: 7,
      dropped: 0,
      disk: { policy: "awake", daily_wake_approved: false, last: { ok: true, mode: "awake", rejected: 0, ts: FIXED_SEC - 3600 } },
      deleted: {},
      report: {
        tz_offset_min: 0,
        windows: { mode: "device", source: "device", day: [0, 0], night: [1320, 420] },
        reports: [
          {
            kind: "day",
            start: FIXED_SEC - 86400,
            end: FIXED_SEC - 3600,
            observed: 1380,
            minutes: 1440,
            stats: {
              co2: [1380, 6200, 11400, 845 * 13800],
              pm25: [1380, 110, 240, 164 * 1380],
              temp: [1380, 214, 236, 224 * 1380],
              rh: [1380, 460, 560, 510 * 1380],
            },
          },
        ],
      },
      rows,
      events: [
        [FIXED_SEC - 1800, "sev", ["HIGH"]],
        [FIXED_SEC - 3600, "action", ["Target reached", 1180, 820, 480]],
        [FIXED_SEC - 5400, "focus", [0, 2]],
        [FIXED_SEC - 7200, "pred", [1, 1000, 12, 18]],
        [FIXED_SEC - 8400, "predeval", [1, "hit", 14, 1]],
        [FIXED_SEC - 10800, "rule", [1, 1]],
        [FIXED_SEC - 14400, "profile", [1, 1, 0]],
        [FIXED_SEC - 18000, "nas", [true, true, "passed"]],
        [FIXED_SEC - 21600, "routers", [4, 4]],
      ],
    };
  };

  const pagesPayload = () => ({
    status: "applied",
    order: "012345679abcdefgh8",
    visible: 262143,
    effective: 262143,
    home: 0,
    page: 0,
    rotate: 0,
    shift: 60,
    dim: 25,
    sensors: "0".repeat(84),
    storage: "stored",
    dismissed: (1 << 10) | (1 << 13),
    snoozed_pages: 1 << 11,
  });

  const appearancePayload = () => ({
    status: "applied",
    profile: 1,
    clock_font: 0,
    sensor_font: 0,
    body_font: 0,
    diag_font: 2,
    text_size: 1,
    num_weight: 0,
    num_style: 0,
    indicator: 1,
    icon_style: 0,
    shift_on: true,
    shift_dist: 2,
    shift_x: 1,
    shift_y: -1,
    overrides: "",
  });

  const lightingPayload = () => ({
    status: "applied",
    mode: 0,
    scale: 1,
    brightness: 60,
    manual_brightness: 45,
    color: "34a853",
    regional: 0,
    pm_targets: [15, 25, 35, 50, 15, 45, 30, 50],
    pm25_buffer: 5,
    pm10_buffer: 10,
  });

  const settingsPayload = () => ({
    status: "applied",
    pm25_thresh: 25,
    co2_thresh: 1000,
    protect_mode: 0,
    dim_after: 2,
    sleep_after: 15,
    touch_wake: true,
    night_start: 22,
    night_start_m: 0,
    night_end: 7,
    night_end_m: 0,
    notify_on: true,
    notify_adv: true,
    notify_wake: true,
    notify_quiet: true,
    notify_led: true,
    notify_ttl: 20,
    pred_on: true,
    pred_h: 15,
    vent_on: true,
    n_pred: true,
    n_vent: true,
    n_act: true,
  });

  const trend = (current, direction, rate, delta15) => ({
    current,
    direction,
    rate_per_min: rate,
    delta_15m: delta15,
    coverage_pct: 100,
    sample_count: 60,
    confidence: "high",
    fresh: true,
    ready: true,
  });

  await page.unrouteAll({ behavior: "ignoreErrors" });
  await page.route(origin + "/api/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/overview")) return route.fulfill({ json: buildOverview() });
    if (path.endsWith("/control/session")) return route.fulfill({ json: { csrf: "synthetic-demo-token" } });
    if (path.endsWith("/control/state")) return route.fulfill({ json: pagesPayload() });
    if (path.startsWith("/api/v1/history/")) {
      const metric = path.split("/").pop();
      return route.fulfill({ json: buildHistory(metric) });
    }
    if (path.startsWith("/api/v1/archive/")) return route.fulfill({ json: buildArchive() });
    if (path.endsWith("/intel")) {
      const hourBase = FIXED_SEC - (FIXED_SEC % 3600) + 3600;
      return route.fulfill({
        json: {
          generated_at: FIXED_SEC,
          source: "device_v05",
          summary: {
            severity: "HIGH", tier: 4, predictive: true, confidence: "high",
            headline: "CO2 rising steadily", reason: "Estimated 14-22 min to 1,200 ppm threshold.",
          },
          trends: {
            co2: trend(1085, "rising", 6.4, 96),
            pm25: trend(19.0, "stable", 0.1, 1.2),
            pm10: trend(24.0, "stable", 0.1, 1.5),
            temp: trend(22.8, "stable", 0.01, 0.2),
            rh: trend(52.0, "falling", -0.05, -0.8),
            pm1: trend(14.0, "stable", 0.0, 0.5),
          },
          prediction: {
            state: "approaching",
            metric: "co2",
            label: "CO2",
            current: 1085,
            target: 1200,
            rate_per_min: 6.4,
            eta_low_min: 14,
            eta_high_min: 22,
            confidence: "high",
            summary: "CO2 approaching 1,200 ppm.",
          },
          ventilation: {
            state: "favorable", conflict: false, favorable: true, pm25_diff: 7.8, temp_delta_c: -2.4,
            outdoor_trend: "stable", opportunity_in_hours: 0, headline: "Good window to ventilate",
          },
          aqi_forecast: {
            available: true,
            hours: Array.from({ length: 12 }, (_, i) => ({
              ts: hourBase + i * 3600,
              pm25: 11 + (i % 4) * 2,
              us_aqi: 46 + (i % 4) * 5,
            })),
          },
          action: { active: false, recent_visible: false },
        },
      });
    }
    if (path.endsWith("/transmission/failures")) {
      return route.fulfill({
        json: {
          v: 1, ts: FIXED_SEC - 12, state: "fresh", avail: true, ack_enabled: true, err: null,
          web_port: 9091, total_failed: 2, unacked_failed: 1, acked_failed: 1, truncated: false,
          items: [
            {
              tid: "0123456789abcdef", ack_key: "0123456789abcdef:3",
              name: "debian-13.0.0-amd64-netinst.iso", short_name: "debian-13.0.0-amd64-netinst.iso",
              error_code: 3, error_kind: "local_error", error_msg: "Permission denied writing target directory",
              status: 0, progress: 64, detected_ts: FIXED_SEC - 900, activity_ts: FIXED_SEC - 600, acked: false, acked_ts: null,
            },
            {
              tid: "fedcba9876543210", ack_key: "fedcba9876543210:2",
              name: "ubuntu-24.04.2-live-server-amd64.iso", short_name: "ubuntu-24.04.2-live-server-amd64.iso",
              error_code: 2, error_kind: "tracker_error", error_msg: "Tracker returned HTTP 503",
              status: 4, progress: 18, detected_ts: FIXED_SEC - 2400, activity_ts: FIXED_SEC - 1800, acked: true, acked_ts: FIXED_SEC - 1200,
            },
          ],
        },
      });
    }
    if (path.endsWith("/customization")) {
      return route.fulfill({
        json: {
          version: 1,
          revision: 1,
          profiles: [{ key: 1, name: "Workday", values: "-,-,4,-,1,-,-,-,-,-,-,-,-,-" }],
          touch: { left: 0, centre: 1, right: 2 },
          dwell: {},
          palettes: {},
          led_effects: {},
          rules: [],
          layouts: [{ key: 18, name: "Desk Mix", layout: 4, widgets: "fghd", before: 8, visible: true, rotate: true, home: false }],
          clock: { show_time: true, footer: 0 },
        },
      });
    }
    if (path.endsWith("/productivity/state")) {
      return route.fulfill({
        json: {
          ts: FIXED_SEC,
          sessions: {
            ts: FIXED_SEC,
            phase: 0,
            cycle: 2,
            laps_ms: [42500, 91200],
            sessions: [
              [1, 180, 900, "Tea steep"],
              [0, 0, 0, ""],
              [0, 0, 0, ""],
              [1, 142, 0, "Stopwatch"],
              [1, 600, 1500, "Focus Sprint"],
            ],
          },
        },
      });
    }
    if (path.endsWith("/productivity/schedule")) {
      return route.fulfill({
        json: {
          revision: 1,
          zone: "UTC",
          definitions: [
            { id: "def-1", title: "Evening ventilation", kind: "reminder", repeat: "daily", enabled: true, next_ts: FIXED_SEC + 7200 },
          ],
        },
      });
    }
    if (path.endsWith("/control/set")) {
      const body = route.request().postDataJSON() || {};
      const replies = {
        read_pages: pagesPayload(),
        read_appearance: appearancePayload(),
        read_lighting: lightingPayload(),
        read_settings: settingsPayload(),
      };
      return route.fulfill({ json: { op: body.op, ...(replies[body.op] || { status: "applied" }) } });
    }
    return route.fulfill({ json: {} });
  });

  const settle = async () => {
    await page.evaluate(() => document.fonts.ready);
    await page.waitForTimeout(350);
  };

  const openRoute = async (hash, width, height) => {
    await page.setViewportSize({ width, height });
    await page.goto(origin + "/#" + hash);
    await page.reload();
    await page.waitForFunction(() => !document.querySelector("#connection")?.textContent.includes("Connecting"), null, { timeout: 10000 });
    await settle();
  };

  const assertCleanText = async (slug, viewRootSelector) => {
    const text = await page.locator(viewRootSelector).innerText();
    for (const forbidden of ["undefined", "NaN", "unavailable from this server", "Awaiting device update"]) {
      if (text.includes(forbidden)) {
        throw new Error(`${slug}: unexpected text "${forbidden}" rendered in ${viewRootSelector}`);
      }
    }
    return text;
  };

  const views = [
    {
      slug: "home",
      hash: "overview",
      root: "#overview",
      prepare: async () => {
        await page.waitForFunction(() => {
          const el = document.querySelector("#overview-intel-chips");
          return el && el.children.length >= 3;
        }, null, { timeout: 10000 });
        await assertCleanText("home", "#overview");
      },
    },
    {
      slug: "insights",
      hash: "insights",
      root: "#insights",
      prepare: async () => {
        await page.waitForFunction(() => /Coverage 100%/.test(document.querySelector("#insights")?.innerText || ""), null, { timeout: 10000 });
        const t = await assertCleanText("insights", "#insights");
        if (t.includes("Coverage 0%") || t.includes("PM10\nUnknown")) {
          throw new Error("insights: missing full metric trend data");
        }
      },
    },
    {
      slug: "history",
      hash: "history",
      root: "#history",
      prepare: async () => {
        await page.waitForSelector("#archive-chart:not([hidden])", { timeout: 10000 });
        const count = await page.locator("#archive-timeline li").count();
        if (count < 1) throw new Error("history: expected populated timeline");
        await assertCleanText("history", "#history");
      },
    },
    {
      slug: "activity",
      hash: "productivity",
      root: "#productivity",
      prepare: async () => {
        await page.waitForFunction(() => /02:22/.test(document.querySelector("#productivity-stopwatch")?.innerText || ""), null, { timeout: 10000 });
        const t = await assertCleanText("activity", "#productivity");
        if (!t.includes("Times shown in UTC")) {
          throw new Error("activity: expected UTC timezone display");
        }
      },
    },
    {
      slug: "notification-composer",
      hash: "productivity",
      element: "#send-notification",
      prepare: async () => {
        await page.waitForSelector("#notification-fixture:not([hidden])", { timeout: 10000 });
        await page.locator("#message-title").fill("Room air check");
        await page.locator("#message").fill("Open window for 10 min.");
        await settle();
        await assertCleanText("notification-composer", "#send-notification");
      },
    },
    {
      slug: "screens",
      hash: "pages",
      root: "#pages",
      prepare: async () => {
        await page.waitForSelector("#page-manager:not([hidden])", { timeout: 10000 });
        await settle();
        await assertCleanText("screens", "#pages");
      },
    },
    {
      slug: "custom-screen",
      hash: "pages",
      element: "#widget-designer",
      prepare: async () => {
        await page.waitForSelector("#widget-designer:not([hidden])", { timeout: 10000 });
        const designer = page.locator("#widget-designer");
        await designer.evaluate(el => { el.open = true; });
        const template = designer.getByLabel("Starting template").first();
        await template.selectOption("1");
        await designer.getByRole("button", { name: "Use template" }).first().click();
        await settle();
        await designer.locator('canvas[aria-label="Custom page layout preview"]').first().waitFor();
        await assertCleanText("custom-screen", "#widget-designer");
      },
    },
    {
      slug: "display",
      hash: "display",
      root: "#display",
      prepare: async () => {
        await page.waitForSelector("#display-oled-canvas", { timeout: 10000 });
        await settle();
        await assertCleanText("display", "#display");
      },
    },
    {
      slug: "lighting",
      hash: "lighting",
      root: "#lighting",
      prepare: async () => {
        await page.waitForSelector("#lighting-form:not([hidden])", { timeout: 15000 });
        await settle();
        await assertCleanText("lighting", "#lighting");
      },
    },
    {
      slug: "system",
      hash: "system",
      root: "#system",
      prepare: async () => {
        await page.waitForSelector("#infra-network", { timeout: 10000 });
        await assertCleanText("system", "#system");
      },
    },
    {
      slug: "download-failures",
      hash: "system",
      element: "#infra-transmission",
      prepare: async () => {
        await page.waitForSelector("#transmission-failures:not([hidden])", { timeout: 10000 });
        await settle();
        await assertCleanText("download-failures", "#infra-transmission");
      },
    },
    {
      slug: "settings",
      hash: "settings",
      root: "#settings",
      prepare: async () => {
        await page.waitForSelector("#settings-form:not([hidden])", { timeout: 15000 });
        await settle();
        await assertCleanText("settings", "#settings");
      },
    },
  ];

  await page.goto(origin + "/#overview");
  await page.evaluate(() => localStorage.clear());

  const written = [];
  for (const view of views) {
    for (const [label, w, h] of [["desktop", 1280, 900], ["mobile", 390, 844]]) {
      await openRoute(view.hash, w, h);
      if (view.prepare) await view.prepare();
      const filename = `${view.slug}-${label}.png`;
      // Grow the viewport to the whole document so the fixed mobile navigation stays
      // at the bottom instead of covering the middle of the capture.
      const full = await page.evaluate(() => document.documentElement.scrollHeight);
      const viewportOnly = label === "mobile" && view.slug === "screens";
      if (label === "mobile" && !viewportOnly) {
        await page.setViewportSize({ width: w, height: Math.max(h, full + 120) });
      }
      await page.evaluate(() => window.scrollTo(0, 0));
      await settle();
      if (view.element) {
        await page.locator(view.element).screenshot({ path: filename });
      } else {
        await page.screenshot({ path: filename, fullPage: !viewportOnly });
      }
      written.push(filename);
    }
  }

  if (errors.length) throw new Error("Page errors during capture: " + errors.join("; "));
  return `Captured ${written.length} views deterministically`;
}
