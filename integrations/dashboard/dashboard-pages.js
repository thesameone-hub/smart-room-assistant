"use strict";

/* Smart Room Assistant — Page Manager, sensor target rules, presets & wire codecs. */
(function (root) {
  const PAGE_NAMES = [
    "Clock", "Air Assistant", "PM1.0", "PM2.5", "PM10", "CO₂", "Temperature", "Humidity",
    "System Info", "Weather Forecast", "Downloads", "NAS Storage", "Router Backups", "Network"
  ];
  const SYSTEM_PAGE = 8;
  const LEGACY_ORDER = [0, 1, 9, 2, 3, 4, 5, 6, 7, 8];
  const DEFAULT_ORDER_V4 = [0, 1, 9, 2, 3, 4, 5, 6, 7, 10, 11, 12, 13, 8];
  const SENSOR_LAYOUT_NAMES = ["Classic", "Modern", "Detailed", "Minimal"];
  const SENSOR_META = [
    { name: "PM1.0", unit: "µg/m³", scale: 1, min: 0, max: 10000, step: 1, recommended: null, note: "User-defined target only (no universal regulatory limit)." },
    { name: "PM2.5", unit: "µg/m³", scale: 1, min: 0, max: 10000, step: 1, recommended: ["0", "25", "5"], note: "Recommended default: show above 25 µg/m³, hide below 20 µg/m³." },
    { name: "PM10", unit: "µg/m³", scale: 1, min: 0, max: 10000, step: 1, recommended: ["0", "50", "10"], note: "Recommended default: show above 50 µg/m³, hide below 40 µg/m³." },
    { name: "CO₂", unit: "ppm", scale: 1, min: 0, max: 10000, step: 10, recommended: ["0", "1000", "100"], note: "Recommended default: show above 1000 ppm, hide below 900 ppm." },
    { name: "Temperature", unit: "°C", scale: 10, min: -40, max: 85, step: 0.5, recommended: ["20", "26", "0.5"], note: "Recommended target range: 20–26 °C with 0.5 °C buffer." },
    { name: "Humidity", unit: "%", scale: 10, min: 0, max: 100, step: 1, recommended: ["40", "60", "3"], note: "Recommended target range: 40–60% with 3% buffer." },
  ];
  const INFRA_MODE_NAMES = ["Always", "When active", "When attention needed", "Active or attention needed", "Hidden"];
  const REASON_TEXT = {
    h: "Hidden by configuration",
    a: "Always visible",
    s: "Reading unavailable, stale, or warming up",
    d: "Waiting for confirmation sample",
    t: "Outside target or held by hysteresis",
    i: "Within target (hidden until triggered)",
    v: "Visible during evaluation",
  };
  const STORAGE_TEXT = {
    pending: "Applied · Flash save pending (5 min coalescing)",
    stored: "Saved to flash",
    error: "Flash save or readback failed",
    defaults: "Using device defaults",
  };
  const PRESET_INFO = {
    all: "Shows all supported pages in your current order.",
    core: "Shows Core pages (0–9) and hides Infrastructure OLED pages.",
    essentials: "Shows Clock, Air Assistant, PM2.5, CO₂, Temperature, Humidity, and System Info.",
    compact: "Shows Clock, Air Assistant, PM2.5, CO₂, and System Info.",
    minimal: "Shows Clock, Air Assistant, and System Info only.",
    smart: "Shows sensor pages only when outside target (populates recommended targets for unset PM2.5, PM10, CO₂, Temp, Humidity; PM1.0 stays manual).",
    alerts: "Shows Air Assistant and Infrastructure pages only when attention is needed.",
    infrastructure: "Infrastructure focus: Clock, Downloads (active/attention), NAS, Backups, Network, and System Info.",
    custom: "Custom arrangement. Edit individual pages or stage a preset above.",
  };

  const defaultSensor = () => ({ conditional: false, layout: 0, target: ["", "", ""] });
  const defaultPagesDraft = v4 => ({
    order: v4 ? [...DEFAULT_ORDER_V4] : [...LEGACY_ORDER],
    visible: v4 ? 16383 : 1023,
    rotate: (v4 ? 16383 : 1023) & ~(1 << SYSTEM_PAGE),
    home: 0,
    returnMinutes: 2,
    smart: false,
    attention: false,
    assistant: false,
    forecast: false,
    sensors: SENSOR_META.map(defaultSensor),
    infraModes: [1, 2, 2, 2],
    rotationOn: false,
    seconds: 60,
  });

  function decodeSensors(hex) {
    if (!/^[0-9a-f]{80}$/.test(hex ?? "")) return null;
    const bytes = Uint8Array.from(hex.match(/../g), b => Number.parseInt(b, 16));
    const view = new DataView(bytes.buffer);
    const sensors = SENSOR_META.map((meta, i) => {
      const layout = (view.getUint16(1, true) >> (2 * i)) & 3;
      const values = [0, 2, 4].map(n => view.getInt16(4 + i * 6 + n, true));
      const target = values.some(Boolean) ? values.map(v => String(v / meta.scale)) : ["", "", ""];
      return { conditional: Boolean(bytes[0] & (1 << i)), layout, target };
    });
    const l16 = view.getUint16(1, true);
    return {
      smart: Boolean(bytes[3] & 1),
      attention: Boolean(bytes[3] & 2),
      assistant: Boolean(bytes[3] & 4),
      forecast: Boolean(bytes[3] & 8),
      sensors,
      infraModes: [(bytes[0] >> 6) & 3, (l16 >> 12) & 3, (l16 >> 14) & 3, (bytes[3] >> 4) & 3],
    };
  }

  function decodeMeasurements(hex) {
    if (!/^[0-9a-f]{24}$/.test(hex ?? "")) return Array(6).fill(null);
    const bytes = Uint8Array.from(hex.match(/../g), b => Number.parseInt(b, 16));
    const view = new DataView(bytes.buffer);
    return SENSOR_META.map((meta, index) => {
      const raw = view.getUint16(index * 2, true);
      return raw === 65535 ? null : (raw - (index === 4 ? 32768 : 0)) / meta.scale;
    });
  }

  function hasUserTarget(sensor) {
    return sensor.target.some(v => String(v).trim() !== "");
  }

  function validateSensorTarget(sensor, i) {
    const meta = SENSOR_META[i];
    const scale = meta.scale;
    if (i < 4) {
      const highStr = String(sensor.target[1]).trim();
      const hystStr = String(sensor.target[2]).trim();
      if (highStr === "" || hystStr === "") {
        return { ok: false, error: `${meta.name} requires both Show above and Hide below values (${meta.unit}).` };
      }
      const highNum = Number(highStr);
      const hystNum = Number(hystStr);
      if (!Number.isFinite(highNum) || !Number.isFinite(hystNum)) {
        return { ok: false, error: `${meta.name} target must be numeric.` };
      }
      const high = Math.round(highNum * scale);
      const hyst = Math.round(hystNum * scale);
      if (Math.abs(highNum * scale - high) > 1e-6 || Math.abs(hystNum * scale - hyst) > 1e-6) {
        return { ok: false, error: `${meta.name} requires whole-number ${meta.unit} values.` };
      }
      if (high <= 0 || high > meta.max * scale) {
        return { ok: false, error: `${meta.name} Show above must be between 1 and ${meta.max} ${meta.unit}.` };
      }
      const hideBelow = (high - hyst) / scale;
      if (hyst <= 0 || 2 * hyst >= high) {
        const minHide = Math.floor(high / (2 * scale)) + 1;
        return { ok: false, error: `${meta.name} Hide below (${hideBelow} ${meta.unit}) must be between ${minHide} and ${high / scale - 1} ${meta.unit} (firmware hysteresis < half of Show above).` };
      }
      return { ok: true, values: [0, high, hyst] };
    }
    const lowStr = String(sensor.target[0]).trim();
    const highStr = String(sensor.target[1]).trim();
    const hystStr = String(sensor.target[2]).trim();
    if (lowStr === "" || highStr === "" || hystStr === "") {
      return { ok: false, error: `${meta.name} requires Target low, Target high, and Buffer (${meta.unit}).` };
    }
    const nums = [Number(lowStr), Number(highStr), Number(hystStr)];
    if (!nums.every(Number.isFinite)) {
      return { ok: false, error: `${meta.name} target values must be numeric.` };
    }
    const scaled = nums.map(v => Math.round(v * scale));
    if (nums.some((v, idx) => Math.abs(v * scale - scaled[idx]) > 1e-6)) {
      return { ok: false, error: `${meta.name} supports 0.1 ${meta.unit} precision.` };
    }
    const [low, high, hyst] = scaled;
    if (low < meta.min * scale || high > meta.max * scale || low >= high) {
      return { ok: false, error: `${meta.name} range must be ordered within ${meta.min} to ${meta.max} ${meta.unit}.` };
    }
    if (hyst <= 0 || 2 * hyst >= high - low) {
      return { ok: false, error: `${meta.name} buffer must be > 0 and less than half the target span.` };
    }
    return { ok: true, values: [low, high, hyst] };
  }

  function encodeSensors(pagesDraft) {
    const bytes = new Uint8Array(40);
    const view = new DataView(bytes.buffer);
    let layouts = 0;
    bytes[3] = Number(pagesDraft.smart) | (Number(pagesDraft.attention) << 1) |
      (Number(pagesDraft.assistant) << 2) | (Number(pagesDraft.forecast) << 3) |
      ((pagesDraft.infraModes[3] & 3) << 4);
    for (const [i, sensor] of pagesDraft.sensors.entries()) {
      if (sensor.conditional) bytes[0] |= 1 << i;
      layouts |= sensor.layout << (2 * i);
      if (!sensor.conditional && !hasUserTarget(sensor)) continue;
      const res = validateSensorTarget(sensor, i);
      if (!res.ok) throw new Error(res.error);
      res.values.forEach((value, n) => view.setInt16(4 + i * 6 + n * 2, value, true));
    }
    bytes[0] |= (pagesDraft.infraModes[0] & 3) << 6;
    layouts |= ((pagesDraft.infraModes[1] & 3) << 12) | ((pagesDraft.infraModes[2] & 3) << 14);
    view.setUint16(1, layouts, true);
    return [...bytes].map(v => v.toString(16).padStart(2, "0")).join("");
  }

  function validatePagesDraft(d, smartEnabled) {
    const errors = [];
    if (d.order.at(-1) !== SYSTEM_PAGE) errors.push("System Info must remain last in page order.");
    if (!(d.visible & (1 << SYSTEM_PAGE))) errors.push("System Info must remain visible.");
    if (!(d.visible & (1 << d.home))) errors.push("Selected Home page must be visible.");
    if (d.seconds < 15 || d.seconds > 300 || !Number.isInteger(Number(d.seconds))) errors.push("Rotation interval must be 15–300 s.");
    if (smartEnabled) {
      d.sensors.forEach((s, i) => {
        if (s.conditional || hasUserTarget(s)) {
          const res = validateSensorTarget(s, i);
          if (!res.ok) errors.push(res.error);
        }
      });
    }
    return errors;
  }

  function computePresetResult(baseDraft, preset) {
    const isV4 = baseDraft.order.length === 14;
    const sensorMask = 252;
    const infraMask = isV4 ? 15360 : 0;
    const smart = preset === "smart";
    const alerts = preset === "alerts";
    const infraPreset = preset === "infrastructure";
    const fixed = {
      all: isV4 ? 16383 : 1023,
      core: 1023,
      essentials: 491,
      compact: 299,
      minimal: 259,
      infrastructure: isV4 ? (1 | infraMask | (1 << SYSTEM_PAGE)) : 259,
    };
    const visible = smart ? ((baseDraft.visible & ~sensorMask) | sensorMask | (1 << SYSTEM_PAGE))
      : alerts ? ((1 << 1) | infraMask | (1 << SYSTEM_PAGE)) : (fixed[preset] ?? 1023);
    let home = baseDraft.home;
    let fallbackReason = null;
    if (!(visible & (1 << home))) {
      const nextHome = (visible & 1) ? 0 : (visible & 2) ? 1 : SYSTEM_PAGE;
      fallbackReason = `Preset hides ${PAGE_NAMES[home]}, so Home page will change to ${PAGE_NAMES[nextHome]}.`;
      home = nextHome;
    }
    const infraModes = alerts ? [2, 2, 2, 2] : infraPreset ? [3, 0, 0, 0] : [1, 2, 2, 2];
    const sensors = baseDraft.sensors.map((sensor, i) => {
      if (!smart) return { ...sensor, conditional: false };
      let nextTarget = [...sensor.target];
      if (!hasUserTarget(sensor) && SENSOR_META[i].recommended) nextTarget = [...SENSOR_META[i].recommended];
      const populated = nextTarget.some(v => String(v).trim() !== "");
      return { ...sensor, target: nextTarget, conditional: populated && validateSensorTarget({ ...sensor, target: nextTarget }, i).ok };
    });
    return {
      fallbackReason,
      draft: {
        ...baseDraft,
        visible,
        home,
        rotate: visible & ~(1 << SYSTEM_PAGE),
        smart,
        assistant: alerts || (smart && baseDraft.assistant),
        forecast: smart && baseDraft.forecast,
        infraModes,
        sensors,
      },
    };
  }

  function detectPreset(d) {
    const candidates = ["all", "core", "essentials", "compact", "minimal", "smart", "alerts"];
    if (d.order.length === 14) candidates.push("infrastructure");
    for (const name of candidates) {
      const sim = computePresetResult(d, name).draft;
      const sameSensors = sim.sensors.every((s, i) => s.conditional === d.sensors[i].conditional);
      const sameInfra = sim.infraModes.every((m, i) => m === d.infraModes[i]);
      if (sim.visible === d.visible && sim.smart === d.smart && sim.assistant === d.assistant &&
          sim.forecast === d.forecast && sameSensors && sameInfra) {
        return name;
      }
    }
    return "custom";
  }

  function effectiveSummaryForPage(page, ctx) {
    const bit = 1 << page;
    const inDraft = Boolean(ctx.draft.pages.visible & bit);
    if (!ctx.liveSmartPages) {
      return { shown: inDraft, tone: inDraft ? "ok" : "", badge: inDraft ? "Visible" : "Hidden", reason: inDraft ? "Always shown" : "Hidden in draft" };
    }
    const idx = page >= 2 && page <= 7 ? page - 2 : (page >= 10 && page <= 13 ? 6 + (page - 10) : -1);
    const onDeviceEff = Boolean(ctx.effectivePages & bit);
    const code = idx >= 0 ? ctx.deviceReasons[idx] : null;
    if (!inDraft) return { shown: false, tone: "", badge: "Hidden (draft)", reason: "Hidden by configuration" };
    if (ctx.isPagesDirty()) {
      return {
        shown: onDeviceEff,
        tone: onDeviceEff ? "info" : "warn",
        badge: onDeviceEff ? "Device: Shown" : "Device: Skipped",
        reason: (code && REASON_TEXT[code]) ? `${REASON_TEXT[code]} · Unsaved draft` : "Apply changes to evaluate on device",
      };
    }
    return {
      shown: onDeviceEff,
      tone: onDeviceEff ? "ok" : "",
      badge: onDeviceEff ? "Shown on OLED" : "Skipped on OLED",
      reason: (code && REASON_TEXT[code]) || (onDeviceEff ? "Visible when active" : "Waiting for trigger"),
    };
  }

  function formatSensorExplanation(sensor, i) {
    const meta = SENSOR_META[i];
    const check = validateSensorTarget(sensor, i);
    if (!check.ok) return { ok: false, text: check.error };
    if (i < 4) {
      const high = Number(sensor.target[1]);
      const hyst = Number(sensor.target[2]);
      return { ok: true, text: `Effective visibility: Shown when ${meta.name} rises above ${high} ${meta.unit} (30 s confirm); hidden again below ${high - hyst} ${meta.unit} (60 s confirm).` };
    }
    const lo = Number(sensor.target[0]), hi = Number(sensor.target[1]), hy = Number(sensor.target[2]);
    return { ok: true, text: `Effective visibility: Shown outside ${lo}–${hi} ${meta.unit}; hidden when inside ${lo + hy}–${hi - hy} ${meta.unit}.` };
  }

  function renderPageDrawer(page, ctx) {
    const drawer = document.createElement("div");
    drawer.className = "pm-drawer";
    drawer.hidden = !ctx.expandedPages.has(page);
    const smartSensor = (ctx.fixturePages || ctx.liveSmartPages) && page >= 2 && page <= 7;
    const infraPage = page >= 10 && page <= 13;

    if (page === ctx.draft.pages.home) {
      const homeNote = document.createElement("p");
      homeNote.className = "context";
      homeNote.textContent = "This is currently your Home page. Choose another Home page above before hiding it.";
      drawer.append(homeNote);
    }

    if (smartSensor) {
      const i = page - 2;
      const sensor = ctx.draft.pages.sensors[i];
      const meta = SENSOR_META[i];
      const val = ctx.liveSensorReading(i);
      const liveBadge = document.createElement("p");
      liveBadge.className = "context";
      liveBadge.textContent = `Current measured value: ${val != null ? `${val} ${meta.unit}` : "Unavailable"} · ${meta.note}`;
      drawer.append(liveBadge);

      const grid = document.createElement("div");
      grid.className = "pm-target-grid";

      const layoutWrap = document.createElement("label");
      layoutWrap.textContent = "OLED layout style";
      const layoutSel = document.createElement("select");
      layoutSel.id = `page-layout-${page}`;
      SENSOR_LAYOUT_NAMES.forEach((name, idx) => layoutSel.add(new Option(name, String(idx))));
      layoutSel.value = String(sensor.layout);
      layoutSel.onchange = () => {
        sensor.layout = Number(layoutSel.value);
        ctx.updatePagesOledPreview(page);
        renderPageManagerChrome(ctx);
      };
      layoutWrap.append(layoutSel);
      grid.append(layoutWrap);

      const explain = document.createElement("p");
      const updateExplain = () => {
        const res = formatSensorExplanation(sensor, i);
        explain.className = res.ok ? "context" : "banner banner-danger";
        explain.textContent = res.text;
      };

      if (sensor.conditional) {
        if (i < 4) {
          const showWrap = document.createElement("label");
          showWrap.textContent = `Show above (${meta.unit})`;
          const showIn = document.createElement("input");
          showIn.type = "number"; showIn.step = String(meta.step); showIn.min = "1"; showIn.max = String(meta.max);
          showIn.value = sensor.target[1];
          showIn.id = `page-show-above-${page}`;

          const hideWrap = document.createElement("label");
          hideWrap.textContent = `Hide below (${meta.unit})`;
          const hideIn = document.createElement("input");
          hideIn.type = "number"; hideIn.step = String(meta.step); hideIn.min = "1"; hideIn.max = String(meta.max);
          hideIn.value = sensor.target[1] !== "" && sensor.target[2] !== "" ? String(Number(sensor.target[1]) - Number(sensor.target[2])) : "";
          hideIn.id = `page-hide-below-${page}`;

          const sync = () => {
            const sStr = showIn.value.trim(), hStr = hideIn.value.trim();
            sensor.target[0] = "0";
            sensor.target[1] = sStr;
            sensor.target[2] = (sStr !== "" && hStr !== "" && Number.isFinite(Number(sStr)) && Number.isFinite(Number(hStr)))
              ? String(Number(sStr) - Number(hStr)) : "";
            updateExplain();
            renderPageManagerChrome(ctx);
            ctx.updatePagesOledPreview(page);
          };
          showIn.oninput = sync;
          hideIn.oninput = sync;
          showWrap.append(showIn);
          hideWrap.append(hideIn);
          grid.append(showWrap, hideWrap);
        } else {
          ["Target low", "Target high", "Recovery buffer"].forEach((lbl, n) => {
            const wrap = document.createElement("label");
            wrap.textContent = `${lbl} (${meta.unit})`;
            const inp = document.createElement("input");
            inp.type = "number"; inp.step = String(meta.step);
            inp.min = String(n === 2 ? 0.1 : meta.min); inp.max = String(meta.max);
            inp.value = sensor.target[n];
            inp.id = `page-target-${n}-${page}`;
            inp.oninput = () => {
              sensor.target[n] = inp.value.trim();
              updateExplain();
              renderPageManagerChrome(ctx);
              ctx.updatePagesOledPreview(page);
            };
            wrap.append(inp);
            grid.append(wrap);
          });
        }
      }
      drawer.append(grid);

      if (sensor.conditional) {
        updateExplain();
        drawer.append(explain);
        const tActions = document.createElement("div");
        tActions.className = "btn-row";
        if (meta.recommended) {
          const recBtn = document.createElement("button");
          recBtn.type = "button";
          recBtn.className = "btn-secondary btn-sm";
          recBtn.textContent = "Restore recommended";
          recBtn.onclick = () => { sensor.target = [...meta.recommended]; renderPageDraft(ctx); };
          tActions.append(recBtn);
        }
        if (i === 1 || i === 3) {
          const followBtn = document.createElement("button");
          followBtn.type = "button";
          followBtn.className = "btn-secondary btn-sm";
          const advVal = i === 1 ? (ctx.draft.settings.pm25_thresh || 25) : (ctx.draft.settings.co2_thresh || 1000);
          followBtn.textContent = `Follow Air Assistant (${advVal} ${meta.unit})`;
          followBtn.onclick = () => {
            const hyst = i === 1 ? Math.min(5, Math.max(1, Math.ceil(advVal / 2) - 1)) : 100;
            sensor.target = ["0", String(advVal), String(hyst)];
            renderPageDraft(ctx);
          };
          tActions.append(followBtn);
        }
        if (tActions.children.length) drawer.append(tActions);
      }
    }

    if (page === 0) {
      const clkGrid = document.createElement("div");
      clkGrid.className = "pm-target-grid";
      const styleLbl = document.createElement("label");
      styleLbl.textContent = "Clock style";
      const styleSel = document.createElement("select");
      ["Weather", "Classic", "Minimal", "Air quality"].forEach((n, idx) => styleSel.add(new Option(n, String(idx))));
      styleSel.value = String(ctx.draft.display.style);
      styleSel.onchange = () => {
        const s = Number(styleSel.value);
        const defs = [31, 7, 0, 7], footers = [0, 1, 3, 2];
        ctx.draft.display.style = s;
        ctx.draft.display.fields = defs[s];
        ctx.draft.display.row = footers[s];
        ctx.renderDisplayView();
        renderPageManagerChrome(ctx);
        ctx.updatePagesOledPreview(0);
      };
      styleLbl.append(styleSel);
      const fmtLbl = document.createElement("label");
      fmtLbl.className = "inline-check";
      const fmtCb = document.createElement("input");
      fmtCb.type = "checkbox";
      fmtCb.checked = ctx.draft.display.format24;
      fmtCb.onchange = () => {
        ctx.draft.display.format24 = fmtCb.checked;
        ctx.renderDisplayView();
        renderPageManagerChrome(ctx);
        ctx.updatePagesOledPreview(0);
      };
      fmtLbl.append(fmtCb, "24-hour clock");
      const link = document.createElement("a");
      link.className = "action"; link.href = "#display";
      link.textContent = "All clock fields under Display →";
      clkGrid.append(styleLbl, fmtLbl, link);
      drawer.append(clkGrid);
    }

    if ((ctx.fixturePages || ctx.liveSmartPages) && (page === 1 || page === 9)) {
      const field = page === 1 ? "assistant" : "forecast";
      const lbl = document.createElement("label");
      lbl.className = "inline-check";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.id = `page-${field}-${page}`;
      cb.checked = ctx.draft.pages[field];
      cb.disabled = !(ctx.draft.pages.visible & (1 << page));
      cb.onchange = () => { ctx.draft.pages[field] = cb.checked; renderPageManagerChrome(ctx); };
      lbl.append(cb, page === 1 ? "Only show Air Assistant when an unsnoozed advisory is active" : "Only show Weather Forecast when fresh forecast data exists");
      drawer.append(lbl);
    }

    if (infraPage) {
      const note = document.createElement("p");
      note.className = "context";
      note.textContent = page === 10
        ? "Downloads can stay visible always, only while torrents are active/queued, only on errors, or hidden."
        : "NAS, Router Backups, and Network appear when visible or when attention/faults occur.";
      drawer.append(note);
    }

    const footer = document.createElement("div");
    footer.className = "pm-drawer-footer";
    const leftBtns = document.createElement("div");
    leftBtns.className = "btn-row";

    const prevBtn = document.createElement("button");
    prevBtn.type = "button";
    prevBtn.className = "btn-secondary btn-sm";
    prevBtn.textContent = "Preview";
    prevBtn.onclick = () => {
      ctx.updatePagesOledPreview(page);
      document.querySelector("#page-preview").textContent = `Previewing ${PAGE_NAMES[page]} (physical OLED unchanged).`;
    };

    const showBtn = document.createElement("button");
    showBtn.type = "button";
    showBtn.className = "btn-secondary btn-sm";
    showBtn.textContent = "Show on device";
    showBtn.disabled = !ctx.liveControls || !(ctx.deviceVisiblePages & (1 << page));
    showBtn.onclick = () => ctx.showPageOnDevice(page, document.querySelector("#page-preview"));

    const resetBtn = document.createElement("button");
    resetBtn.type = "button";
    resetBtn.className = "btn-ghost";
    resetBtn.textContent = "Reset page";
    resetBtn.onclick = () => {
      const defs = defaultPagesDraft(ctx.supportsV4Firmware);
      const bit = 1 << page;
      if (smartSensor) ctx.draft.pages.sensors[page - 2] = defaultSensor();
      if (infraPage) ctx.draft.pages.infraModes[page - 10] = defs.infraModes[page - 10];
      if (page === 1) ctx.draft.pages.assistant = false;
      if (page === 9) ctx.draft.pages.forecast = false;
      ctx.draft.pages.visible |= bit;
      ctx.draft.pages.rotate = (ctx.draft.pages.rotate & ~bit) | (defs.rotate & bit);
      renderPageDraft(ctx);
    };

    leftBtns.append(prevBtn, showBtn, resetBtn);
    footer.append(leftBtns);
    drawer.append(footer);
    return drawer;
  }

  function renderPageManagerChrome(ctx) {
    const smart = ctx.fixturePages || ctx.liveSmartPages;
    const presetSelect = document.querySelector("#page-preset");
    for (const v of ["smart", "alerts"]) presetSelect.querySelector(`option[value="${v}"]`).disabled = !smart;
    presetSelect.querySelector("option[value='core']").hidden = ctx.draft.pages.order.length !== 14;
    presetSelect.querySelector("option[value='infrastructure']").hidden = ctx.draft.pages.order.length !== 14;

    const detected = detectPreset(ctx.draft.pages);
    const presetBadge = document.querySelector("#page-preset-badge");
    if (detected !== "custom") {
      presetBadge.textContent = `Matches: ${presetSelect.querySelector(`option[value="${detected}"]`)?.textContent || detected}`;
      presetBadge.dataset.tone = "ok";
    } else if (ctx.lastStagedPreset && ctx.lastStagedPreset !== "custom") {
      const label = presetSelect.querySelector(`option[value="${ctx.lastStagedPreset}"]`)?.textContent || ctx.lastStagedPreset;
      presetBadge.textContent = `Custom (modified from ${label})`;
      presetBadge.dataset.tone = "warn";
    } else {
      presetBadge.textContent = "Custom";
      presetBadge.dataset.tone = "";
    }

    const countMask = m => ctx.draft.pages.order.filter(p => m & (1 << p)).length;
    document.querySelector("#page-count").textContent = `${countMask(ctx.draft.pages.visible)} configured` +
      (ctx.liveSmartPages ? ` · ${countMask(ctx.deviceVisiblePages)} on device · ${countMask(ctx.effectivePages)} active now` : "");
    document.querySelector("#page-current-badge").textContent = ctx.livePages ? `Device page: ${PAGE_NAMES[ctx.devicePage]}` : "Fixture mode";

    const dirty = ctx.isPagesDirty();
    const errors = validatePagesDraft(ctx.draft.pages, smart);
    const pill = document.querySelector("#page-draft-pill");
    const saveState = document.querySelector("#page-save-state");
    const applyBtn = document.querySelector("#page-apply");
    const discardBtn = document.querySelector("#page-discard");

    if (errors.length) {
      pill.textContent = "Invalid input";
      pill.dataset.tone = "danger";
      saveState.textContent = errors[0];
    } else if (ctx.lastResultMsg?.pages) {
      pill.textContent = dirty ? "Unsaved changes" : "Synced";
      pill.dataset.tone = dirty ? "warn" : "ok";
      saveState.textContent = ctx.lastResultMsg.pages;
    } else if (dirty) {
      pill.textContent = "Unsaved changes";
      pill.dataset.tone = "warn";
      saveState.textContent = ctx.liveControls ? "Review changes below, then Apply to send to device." : "Local draft (connect device to apply).";
    } else {
      pill.textContent = "Synced";
      pill.dataset.tone = "ok";
      saveState.textContent = ctx.liveControls ? (STORAGE_TEXT[ctx.auth.pages?.storage] || "Matches device") : "Matches local state";
    }

    if (applyBtn) applyBtn.disabled = !ctx.liveControls || !dirty || errors.length > 0;
    if (discardBtn) discardBtn.disabled = !dirty || !ctx.auth.pages;
    document.querySelector("#pages-conflict").hidden = !ctx.conflict.pages;
  }

  function renderPageDraft(ctx, focusId) {
    const smart = ctx.fixturePages || ctx.liveSmartPages;
    const pageList = document.querySelector("#page-order");
    const pageHome = document.querySelector("#page-home");
    const pageReturn = document.querySelector("#page-return");
    const pmRotMode = document.querySelector("#pm-rotation-mode");
    const pmRotSec = document.querySelector("#pm-rotation-seconds");

    document.querySelector("#attention-setting").hidden = !smart;
    document.querySelector("#attention-visit").checked = ctx.draft.pages.attention;
    pmRotMode.value = ctx.draft.pages.rotationOn ? (ctx.draft.pages.smart ? "smart" : "standard") : "off";
    pmRotSec.value = ctx.draft.pages.seconds;
    pmRotSec.disabled = !ctx.draft.pages.rotationOn;

    pageHome.replaceChildren(...ctx.draft.pages.order.filter(p => ctx.draft.pages.visible & (1 << p)).map(p => {
      const opt = new Option(PAGE_NAMES[p], String(p));
      opt.selected = p === ctx.draft.pages.home;
      return opt;
    }));
    pageReturn.value = String(ctx.draft.pages.returnMinutes);

    let draggedPage = null;
    const rows = ctx.draft.pages.order.map((page, index) => {
      const li = document.createElement("li");
      li.className = "pm-row";
      li.id = `page-row-${page}`;
      const main = document.createElement("div");
      main.className = "pm-row-main";
      const bit = 1 << page;
      const visible = Boolean(ctx.draft.pages.visible & bit);
      const smartSensor = smart && page >= 2 && page <= 7;
      const infraPage = page >= 10 && page <= 13;

      const handle = document.createElement("span");
      handle.className = "page-drag-handle";
      handle.textContent = page === SYSTEM_PAGE ? "🔒" : "⋮⋮";
      handle.title = page === SYSTEM_PAGE ? "System Info stays permanently last" : "Drag to reorder";
      if (page !== SYSTEM_PAGE) {
        handle.draggable = true;
        handle.addEventListener("dragstart", ev => {
          draggedPage = page;
          ev.dataTransfer.setData("text/plain", PAGE_NAMES[page]);
          ev.dataTransfer.effectAllowed = "move";
        });
        handle.addEventListener("dragend", () => { draggedPage = null; });
        li.addEventListener("dragover", ev => { if (draggedPage !== null) ev.preventDefault(); });
        li.addEventListener("drop", ev => {
          ev.preventDefault();
          if (draggedPage === null || draggedPage === page) return;
          ctx.draft.pages.order.splice(ctx.draft.pages.order.indexOf(draggedPage), 1);
          ctx.draft.pages.order.splice(index, 0, draggedPage);
          draggedPage = null;
          renderPageDraft(ctx);
        });
      }

      const nameWrap = document.createElement("div");
      nameWrap.className = "pm-row-name";
      const titleBtn = document.createElement("button");
      titleBtn.type = "button";
      titleBtn.className = "btn-ghost";
      titleBtn.textContent = PAGE_NAMES[page];
      titleBtn.title = "Click to preview on OLED";
      titleBtn.onclick = () => ctx.updatePagesOledPreview(page);
      nameWrap.append(titleBtn);
      if (page === ctx.draft.pages.home) {
        const b = document.createElement("span");
        b.className = "pill pill-info";
        b.textContent = "Home";
        nameWrap.append(b);
      }
      if (ctx.livePages && page === ctx.devicePage) {
        const b = document.createElement("span");
        b.className = "pill pill-ok";
        b.textContent = "Active";
        nameWrap.append(b);
      }

      const visSel = document.createElement("select");
      visSel.className = "pm-vis-select";
      visSel.id = `page-vis-${page}`;
      visSel.setAttribute("aria-label", `${PAGE_NAMES[page]} visibility`);
      if (page === SYSTEM_PAGE) {
        visSel.add(new Option("Always visible (pinned)", "always"));
        visSel.value = "always";
        visSel.disabled = true;
      } else if (infraPage) {
        const idx = page - 10;
        (idx === 0 ? [0, 1, 2, 3, 4] : [0, 2, 4]).forEach(m => {
          const opt = new Option(INFRA_MODE_NAMES[m], String(m));
          if (m === 4 && page === ctx.draft.pages.home) opt.disabled = true;
          visSel.add(opt);
        });
        visSel.value = visible ? String(ctx.draft.pages.infraModes[idx]) : "4";
        visSel.onchange = () => {
          const m = Number(visSel.value);
          if (m === 4) { ctx.draft.pages.visible &= ~bit; ctx.draft.pages.rotate &= ~bit; }
          else { ctx.draft.pages.visible |= bit; ctx.draft.pages.infraModes[idx] = m; }
          renderPageDraft(ctx, visSel.id);
        };
      } else if (smartSensor) {
        visSel.add(new Option("Always", "0"));
        visSel.add(new Option("Outside target", "1"));
        const hideOpt = new Option("Hidden", "2");
        hideOpt.disabled = page === ctx.draft.pages.home;
        visSel.add(hideOpt);
        const s = ctx.draft.pages.sensors[page - 2];
        visSel.value = !visible ? "2" : s.conditional ? "1" : "0";
        visSel.onchange = () => {
          const m = Number(visSel.value);
          if (m === 2) {
            ctx.draft.pages.visible &= ~bit; ctx.draft.pages.rotate &= ~bit; s.conditional = false;
          } else {
            ctx.draft.pages.visible |= bit; s.conditional = m === 1;
            if (m === 1) {
              if (!hasUserTarget(s) && SENSOR_META[page - 2].recommended) s.target = [...SENSOR_META[page - 2].recommended];
              ctx.expandedPages.add(page);
            }
          }
          renderPageDraft(ctx, visSel.id);
        };
      } else {
        visSel.add(new Option("Visible", "1"));
        const hideOpt = new Option("Hidden", "0");
        hideOpt.disabled = page === ctx.draft.pages.home;
        visSel.add(hideOpt);
        visSel.value = visible ? "1" : "0";
        visSel.onchange = () => {
          if (visSel.value === "1") ctx.draft.pages.visible |= bit;
          else { ctx.draft.pages.visible &= ~bit; ctx.draft.pages.rotate &= ~bit; }
          renderPageDraft(ctx, visSel.id);
        };
      }

      const rotLabel = document.createElement("label");
      rotLabel.className = "inline-check";
      const rotCb = document.createElement("input");
      rotCb.type = "checkbox";
      rotCb.id = `page-rotate-${page}`;
      rotCb.checked = Boolean(ctx.draft.pages.rotate & bit);
      rotCb.disabled = !visible;
      rotCb.setAttribute("aria-label", `${PAGE_NAMES[page]} participate in rotation`);
      rotCb.onchange = () => {
        if (rotCb.checked) ctx.draft.pages.rotate |= bit;
        else ctx.draft.pages.rotate &= ~bit;
        renderPageManagerChrome(ctx);
      };
      rotLabel.append(rotCb, "Rotate");

      const effCell = document.createElement("div");
      effCell.className = "pm-eff-cell";
      const effInfo = effectiveSummaryForPage(page, ctx);
      const effPill = document.createElement("span");
      effPill.className = "pill";
      if (effInfo.tone) effPill.dataset.tone = effInfo.tone;
      effPill.textContent = effInfo.badge;
      const effReason = document.createElement("span");
      effReason.className = "pm-reason";
      effReason.textContent = effInfo.reason;
      effCell.append(effPill, effReason);

      const orderBtns = document.createElement("div");
      orderBtns.className = "pm-order-btns";
      const mkOrderBtn = (key, text, label, disabled, delta) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.id = `page-${key}-${page}`;
        btn.textContent = text;
        btn.disabled = disabled;
        btn.setAttribute("aria-label", `${label}: ${PAGE_NAMES[page]}`);
        btn.onclick = () => {
          const other = index + delta;
          [ctx.draft.pages.order[index], ctx.draft.pages.order[other]] = [ctx.draft.pages.order[other], page];
          renderPageDraft(ctx, btn.id);
        };
        return btn;
      };
      orderBtns.append(
        mkOrderBtn("up", "↑", "Move up", index === 0 || page === SYSTEM_PAGE, -1),
        mkOrderBtn("down", "↓", "Move down", index >= ctx.draft.pages.order.length - 2 || page === SYSTEM_PAGE, 1),
      );
      const cfgBtn = document.createElement("button");
      cfgBtn.type = "button";
      cfgBtn.className = "btn-secondary btn-sm";
      cfgBtn.id = `page-cfg-${page}`;
      cfgBtn.setAttribute("aria-expanded", String(ctx.expandedPages.has(page)));
      cfgBtn.textContent = ctx.expandedPages.has(page) ? "Close ▴" : "Configure ▾";
      cfgBtn.onclick = () => {
        if (ctx.expandedPages.has(page)) ctx.expandedPages.delete(page);
        else ctx.expandedPages.add(page);
        renderPageDraft(ctx, cfgBtn.id);
      };
      orderBtns.append(cfgBtn);

      main.append(handle, nameWrap, visSel, rotLabel, effCell, orderBtns);
      li.append(main, renderPageDrawer(page, ctx));
      return li;
    });

    pageList.replaceChildren(...rows);
    renderPageManagerChrome(ctx);
    ctx.updatePagesOledPreview(ctx.previewedPage);
    if (focusId) {
      const el = document.getElementById(focusId);
      if (el) el.focus();
    }
  }

  root.Cgdn1Pages = {
    PAGE_NAMES, SYSTEM_PAGE, LEGACY_ORDER, DEFAULT_ORDER_V4, SENSOR_META, STORAGE_TEXT, PRESET_INFO,
    defaultPagesDraft, decodeSensors, decodeMeasurements, encodeSensors, validatePagesDraft,
    computePresetResult, detectPreset, renderPageManagerChrome, renderPageDraft,
  };
})(window);
