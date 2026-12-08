"use strict";

/* Smart Room Assistant — Page Manager, sensor target rules, presets & wire codecs. */
(function (root) {
  const PAGE_NAMES = [
    "Clock", "Air Assistant", "PM1.0", "PM2.5", "PM10", "CO₂", "Temperature", "Humidity",
    "System Info", "Weather Forecast", "Downloads", "NAS Storage", "Router Backups", "Network",
    "Environmental Outlook", "Ventilation", "Action Progress", "Productivity",
  ];
  const SYSTEM_PAGE = 8;
  const LEGACY_ORDER = [0, 1, 9, 2, 3, 4, 5, 6, 7, 8];
  const DEFAULT_ORDER_V4 = [0, 1, 9, 2, 3, 4, 5, 6, 7, 10, 11, 12, 13, 8];
  const DEFAULT_ORDER_V5 = [0, 1, 9, 2, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14, 15, 16, 8];
  const INTEL_MODE_NAMES = [
    [[0, "Always"], [1, "When prediction warns"], [3, "Hidden"]],
    [[0, "Always"], [1, "When relevant"], [2, "When opportunity exists"], [3, "Hidden"]],
    [[0, "Always"], [1, "While tracking"], [2, "While tracking or recent"], [3, "Hidden"]],
  ];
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
  const defaultPagesDraft = (v4, v5) => {
    const order = v5 ? [...DEFAULT_ORDER_V5] : (v4 ? [...DEFAULT_ORDER_V4] : [...LEGACY_ORDER]);
    const visible = v5 ? 131071 : (v4 ? 16383 : 1023);
    return {
      order,
      visible,
      rotate: visible & ~(1 << SYSTEM_PAGE),
      home: 0,
      returnMinutes: 2,
      smart: false,
      attention: false,
      assistant: false,
      forecast: false,
      sensors: SENSOR_META.map(defaultSensor),
      infraModes: [1, 2, 2, 2],
      intelModes: [1, 1, 2],
      followPm25: false,
      followCo2: false,
      predEnabled: true,
      predHorizonIdx: 1,
      notifyPred: true,
      notifyVent: false,
      notifyAction: true,
      ventGuidance: true,
      rotationOn: false,
      seconds: 60,
    };
  };

  function decodeSensors(hex) {
    if (!/^[0-9a-f]{80}([0-9a-f]{4})?$/.test(hex ?? "")) return null;
    const bytes = Uint8Array.from(hex.match(/../g), b => Number.parseInt(b, 16));
    const view = new DataView(bytes.buffer);
    const sensors = SENSOR_META.map((meta, i) => {
      const layout = (view.getUint16(1, true) >> (2 * i)) & 3;
      const values = [0, 2, 4].map(n => view.getInt16(4 + i * 6 + n, true));
      const target = values.some(Boolean) ? values.map(v => String(v / meta.scale)) : ["", "", ""];
      return { conditional: Boolean(bytes[0] & (1 << i)), layout, target };
    });
    const l16 = view.getUint16(1, true);
    const hasV5 = bytes.length >= 42;
    const b40 = hasV5 ? bytes[40] : 0;
    const b41 = hasV5 ? bytes[41] : 0;
    return {
      smart: Boolean(bytes[3] & 1),
      attention: Boolean(bytes[3] & 2),
      assistant: Boolean(bytes[3] & 4),
      forecast: Boolean(bytes[3] & 8),
      sensors,
      infraModes: [(bytes[0] >> 6) & 3, (l16 >> 12) & 3, (l16 >> 14) & 3, (bytes[3] >> 4) & 3],
      intelModes: hasV5 ? [b40 & 3, (b40 >> 2) & 3, (b40 >> 4) & 3] : [1, 1, 2],
      followPm25: hasV5 && Boolean(b40 & 64),
      followCo2: hasV5 && Boolean(b40 & 128),
      predEnabled: !hasV5 || Boolean(b41 & 1),
      predHorizonIdx: hasV5 ? Math.min(2, (b41 >> 1) & 3) : 1,
      notifyPred: !hasV5 || Boolean(b41 & 8),
      notifyVent: hasV5 && Boolean(b41 & 16),
      notifyAction: !hasV5 || Boolean(b41 & 32),
      ventGuidance: !hasV5 || Boolean(b41 & 64),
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

  function encodeSensors(pagesDraft, isV5) {
    const useV5 = Boolean(isV5 || pagesDraft?.order?.length >= 17);
    const bytes = new Uint8Array(useV5 ? 42 : 40);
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
    if (useV5) {
      const im = pagesDraft.intelModes || [1, 1, 2];
      bytes[40] = (im[0] & 3) | ((im[1] & 3) << 2) | ((im[2] & 3) << 4) |
        (pagesDraft.followPm25 ? 64 : 0) | (pagesDraft.followCo2 ? 128 : 0);
      bytes[41] = (pagesDraft.predEnabled !== false ? 1 : 0) |
        (((pagesDraft.predHorizonIdx ?? 1) & 3) << 1) |
        (pagesDraft.notifyPred !== false ? 8 : 0) |
        (pagesDraft.notifyVent ? 16 : 0) |
        (pagesDraft.notifyAction !== false ? 32 : 0) |
        (pagesDraft.ventGuidance !== false ? 64 : 0);
    }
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
    const isV5 = baseDraft.order.length >= 17;
    const isV4 = isV5 || baseDraft.order.length === 14;
    const sensorMask = 252;
    const infraMask = isV4 ? 15360 : 0;
    const intelMask = isV5 ? 114688 : 0;
    const smart = preset === "smart";
    const alerts = preset === "alerts";
    const infraPreset = preset === "infrastructure";
    const fixed = {
      all: (1 << baseDraft.order.length) - 1,
      core: 1023,
      essentials: 491,
      compact: 299,
      minimal: 259,
      infrastructure: isV4 ? (1 | infraMask | (1 << SYSTEM_PAGE)) : 259,
    };
    const visible = smart ? ((baseDraft.visible & ~sensorMask) | sensorMask | intelMask | (1 << SYSTEM_PAGE))
      : alerts ? ((1 << 1) | infraMask | intelMask | (1 << SYSTEM_PAGE)) : (fixed[preset] ?? 1023);
    let home = baseDraft.home;
    let fallbackReason = null;
    if (!(visible & (1 << home))) {
      const nextHome = (visible & 1) ? 0 : (visible & 2) ? 1 : SYSTEM_PAGE;
      fallbackReason = `Preset hides ${PAGE_NAMES[home]}, so Home page will change to ${PAGE_NAMES[nextHome]}.`;
      home = nextHome;
    }
    const infraModes = alerts ? [2, 2, 2, 2] : infraPreset ? [3, 0, 0, 0] : [1, 2, 2, 2];
    const intelModes = alerts ? [1, 1, 1] : [1, 1, 2];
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
        intelModes,
        ...(baseDraft.order.includes(17) ? { productivityMode: visible & (1 << 17) ? 3 : 4 } : {}),
        sensors,
      },
    };
  }

  function detectPreset(d) {
    const candidates = ["all", "core", "essentials", "compact", "minimal", "smart", "alerts"];
    if (d.order.length >= 14) candidates.push("infrastructure");
    for (const name of candidates) {
      const sim = computePresetResult(d, name).draft;
      const sameSensors = sim.sensors.every((s, i) => s.conditional === d.sensors[i].conditional);
      const sameInfra = sim.infraModes.every((m, i) => m === d.infraModes[i]);
      const sameIntel = d.order.length < 17 || sim.intelModes.every((m, i) => m === (d.intelModes || [1, 1, 2])[i]);
      if (sim.visible === d.visible && sim.smart === d.smart && sim.assistant === d.assistant &&
          sim.forecast === d.forecast && sameSensors && sameInfra && sameIntel) {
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
    const idx = page >= 2 && page <= 7 ? page - 2 : (page >= 10 && page <= 13 ? 6 + (page - 10) : (page >= 14 && page <= 16 ? 10 + (page - 14) : -1));
    const onDeviceEff = Boolean(ctx.effectivePages & bit);
    const isDismissed = Number.isInteger(ctx.dismissedMask) && Boolean(ctx.dismissedMask & bit);
    const isSnoozed = Number.isInteger(ctx.snoozedMask) && Boolean(ctx.snoozedMask & bit);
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
    if (isDismissed && !onDeviceEff) {
      return {
        shown: false,
        tone: "warn",
        badge: "Dismissed",
        reason: "Hidden from OLED swipe & rotation; use Show on device (30 s) or Restore",
      };
    }
    if (isSnoozed && !onDeviceEff) {
      return {
        shown: false,
        tone: "info",
        badge: "Snoozed (5m)",
        reason: "Hidden from OLED swipe & rotation until snooze expires; Show on device inspects",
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

  function regionalTarget(ctx, index) {
    const light = ctx.auth.lighting;
    if (!ctx.regionalPm || !light) return null;
    const flag = index === 1 ? 1 : index === 2 ? 2 : 0;
    return light.regional & flag ? ctx.regionalPm.targets[light.scale * 2 + index - 1] : null;
  }

  function assistantPmTarget(ctx) {
    const light = ctx.auth.lighting;
    return ctx.regionalPm && (light?.regional & 4)
      ? ctx.regionalPm.targets[light.scale * 2]
      : ctx.draft.settings.pm25_thresh;
  }

  const clockFooters = ["Stored layout", "PM1.0", "PM2.5", "PM10", "Environmental status",
    "USB or battery power", "Next cached reminder", "Active focus or timer", "Hide footer"];
  const widgetLayouts = ["Single metric", "Stacked rows", "Columns", "Three rows", "Summary grid", "Hero and details"];
  const widgetCapacity = [1, 2, 2, 3, 4, 3];
  const widgetLabels = ["Time","Date","PM1.0","PM2.5","PM10","CO2","Temperature","Humidity","Air status",
    "Ventilation","Power","Battery","Focus / timer","Stopwatch","Reminder","Outdoor temp","Outdoor AQI",
    "Downloads","Progress","NAS used","Backup","Network","Routers","Device","CO2 6h","PM2.5 6h","CO2 6h avg","PM2.5 6h avg"];
  const paletteKeys = ["Good","Moderate","Poor","Critical","Focus","Break","Timer completion","Reminder","General notification","Idle"];
  const colours = ["00ff00","ffff00","ff6600","ff0000","539bff","00a884","ffad40","ffc266","0099d9","202020"];
  const ledSources = ["Original automatic","Environmental status","PM1.0 personal target","PM2.5","PM10","CO2","Temperature","Humidity","Focus or break","Timer"];
  const ledEffects = ["Static","Gentle pulse","Three slow blinks","Timer progress"];
  const ruleMetrics = ["CO2 (ppm)","PM1.0","PM2.5","PM10","Temperature (C)","Humidity (%)","Focus session active","Timer or reminder needs attention"];
  const ruleRanges = [[400,5000],[1,1000],[1,1000],[1,1000],[-10,50],[5,95],[1,1],[1,1]];
  const ruleActions = ["Show notification","Flash LED colour","Wake OLED","Show page","Activate room profile"];
  const ruleTemplates = [["CO2 high",{metric:0,compare:0,threshold:1200,hysteresis:100,duration:300,wstart:0,wend:0,cooldown:1800,action:0,param:1}],
    ["PM2.5 high",{metric:2,compare:0,threshold:35,hysteresis:5,duration:120,wstart:0,wend:0,cooldown:3600,action:1,param:3}],
    ["Air too dry",{metric:5,compare:1,threshold:30,hysteresis:3,duration:900,wstart:0,wend:0,cooldown:7200,action:0,param:2}],
    ["Room too warm",{metric:4,compare:0,threshold:28,hysteresis:1,duration:600,wstart:0,wend:0,cooldown:3600,action:3,param:4}],
    ["Timer needs attention",{metric:7,compare:0,threshold:1,hysteresis:0,duration:0,wstart:0,wend:0,cooldown:60,action:2,param:0}]];
  const ruleInt = (v,lo,hi) => Number.isInteger(v) && v >= lo && v <= hi;
  const ruleValid = o => typeof o.enabled === "boolean" && ruleInt(o.metric,0,7) && ruleInt(o.compare,0,1) &&
    Number.isFinite(o.threshold) && o.threshold >= ruleRanges[o.metric][0] && o.threshold <= ruleRanges[o.metric][1] &&
    Number.isFinite(o.hysteresis) && o.hysteresis >= 0 && o.hysteresis <= 2500 &&
    (o.metric >= 6 || o.hysteresis <= Math.abs(o.threshold) * 0.5 + 1) &&
    ruleInt(o.duration,0,3600) && ruleInt(o.wstart,0,1439) && ruleInt(o.wend,0,1439) && ruleInt(o.cooldown,60,86400) &&
    ruleInt(o.action,0,4) && ruleInt(o.param,0,17) && (o.action === 0 ? o.param <= 7 : o.action === 1 ? o.param <= 9 : o.action === 3 ? true : o.action === 4 ? o.param >= 1 && o.param <= 8 : o.param === 0);
  // Pure dry-run: evaluates a rule against a hypothetical reading without touching the device.
  function ruleDryRun(o, value, heldSeconds, inWindow = true) {
    if (!o.enabled) return "Rule is disabled; nothing would run.";
    const hit = o.compare === 0 ? value >= o.threshold : value <= o.threshold;
    if (!hit) return "Condition is not met; nothing would run.";
    if (!inWindow) return "Outside the time window; nothing would run.";
    if (heldSeconds < o.duration) return `Waiting: needs ${o.duration - heldSeconds} more seconds.`;
    return `Would run "${ruleActions[o.action]}" once, then wait ${o.cooldown} s and clear only after crossing back by ${o.hysteresis}.`;
  }
  const tapActions = ["Dismiss page","Page details / action","Snooze page (5 min)","Next page (falls back to default)","Previous page (falls back to default)"];
  const profileFields = [["co2",800,1400,50,"CO₂ advisory (ppm)"],["pm25",15,50,5,"PM2.5 advisory (µg/m³)"],["brightness",1,6,1,"Display brightness"],["home",0,17,1,"Home page ID"],["rotate",0,1,1,"Automatic rotation"],["effect",0,3,1,"LED effect"],["focus_rgb",0,16777215,1,"Focus LED colour (RGB integer)"],["focus_colour",0,1,1,"Use focus colour"],["start",0,1439,1,"Quiet hours start (minute of day)"],["end",0,1439,1,"Quiet hours end (minute of day)"],["quiet",0,1,1,"Quiet notifications at night"],["notify",0,1,1,"Wake for notifications"],["productivity",0,4,1,"Productivity page mode"],["automation",0,1,1,"Run automation rules"]];
  const profileTemplates = {
    Work:{brightness:4,rotate:1}, Sleep:{brightness:1,quiet:1,notify:0},
    Away:{notify:0,rotate:0}, Relax:{brightness:2,effect:0}, Focus:{productivity:1,focus_colour:1}, Custom:{}
  };
  const encodeProfile = settings => profileFields.map(([key]) => settings[key] ?? "-").join(",");
  function validProfile(o) {
    if (typeof o.name !== "string" || o.name.length > 20 || /[^ -~]/.test(o.name) || (o.name && !o.name.trim()) ||
        typeof o.values !== "string") return false;
    const parts = o.values.split(",");
    return parts.length === profileFields.length && parts.every((v,i) => {
      const [,lo,hi,step] = profileFields[i];
      return v === "-" || (o.name && /^(0|[1-9][0-9]{0,7})$/.test(v) && +v >= lo && +v <= hi && (+v-lo)%step === 0);
    });
  }
  const customTypes = {
    touch:{maxKey:0,fields:["left","centre","right"],valid:o=>[o.left,o.centre,o.right].every(v=>ruleInt(v,0,4)),
      describe:o=>[o.left,o.centre,o.right].map(i=>tapActions[i]).join(" / ")},
    profile:{minKey:1,maxKey:8,fields:["name","values"],valid:validProfile,describe:o=>o.name || "Empty slot"},
    rule:{minKey:1,maxKey:8,fields:["enabled","metric","compare","threshold","hysteresis","duration","wstart","wend","cooldown","action","param"],
      valid:ruleValid,
      describe:o=>`${o.enabled?"on":"off"}: ${ruleMetrics[o.metric]} ${o.compare?"<=":">="} ${o.threshold} for ${o.duration} s, ${ruleActions[o.action]}`},
    led_effect:{maxKey:0,fields:["source","effect","period","quiet_pct"],
      valid:o=>Number.isInteger(o.source) && o.source>=0 && o.source<10 && Number.isInteger(o.effect) && o.effect>=0 && o.effect<4 &&
        Number.isInteger(o.period) && o.period>=2 && o.period<=10 && Number.isInteger(o.quiet_pct) && o.quiet_pct>=0 && o.quiet_pct<=100,
      describe:o=>`${ledSources[o.source]}, ${ledEffects[o.effect]}, ${o.period} s, quiet ${o.quiet_pct}%`},
    palette: {maxKey:9, fields:["rgb","enabled"],
      valid: o => Number.isInteger(o.rgb) && o.rgb >= 0 && o.rgb <= 0xffffff && typeof o.enabled === "boolean",
      describe: o => `#${o.rgb.toString(16).padStart(6,"0")}, ${o.enabled ? "enabled" : "original"}`},
    layout: {
      minKey: 18, maxKey: 19, fields: ["name","layout","widgets","before","visible","rotate","home"],
      describe: o => `${o.name || "Empty"} · ${widgetLayouts[o.layout]} · ${o.widgets || "empty"} · before ${PAGE_NAMES[o.before]} · ${o.visible ? "enabled" : "hidden"}${o.rotate ? " · rotates" : ""}${o.home ? " · Home" : ""}`,
      valid: o => typeof o.name === "string" && o.name.length <= 20 && !/[^ -~]/.test(o.name) &&
        (!o.name.length || o.name.trim().length > 0) && Number.isInteger(o.layout) && o.layout >= 0 && o.layout < 6 &&
        typeof o.widgets === "string" && !/[^a-z01]/.test(o.widgets) && o.widgets.length <= widgetCapacity[o.layout] &&
        Number.isInteger(o.before) && o.before >= 0 && o.before < 18 &&
        [o.visible,o.rotate,o.home].every(v => typeof v === "boolean") &&
        (o.visible ? o.name.length > 0 && o.widgets.length > 0 : !o.rotate && !o.home) &&
        (o.name.length > 0 || (!o.widgets && o.layout === 0 && o.before === 8)),
    },
    clock: {
      maxKey: 0, fields: ["footer", "show_time"],
      valid: value => Number.isInteger(value.footer) && value.footer >= 0 && value.footer < clockFooters.length &&
        typeof value.show_time === "boolean",
      describe: object => `${clockFooters[object.footer]}, time ${object.show_time ? "shown" : "hidden"}`,
    },
    dwell: {
      describe: object => `${object.seconds || "global"} dwell, pin ${object.pinned ? "on" : "off"}`,
      maxKey: 19,
      fields: ["seconds", "pinned"],
      valid: value => Number.isInteger(value.seconds) &&
        (value.seconds === 0 || (value.seconds >= 15 && value.seconds <= 300)) &&
        typeof value.pinned === "boolean",
    },
  };

  function customObject(kind, key, value) {
    const type = Object.hasOwn(customTypes, kind) && customTypes[kind];
    if (!type || !Number.isInteger(key) || key < (type.minKey || 0) || key > type.maxKey ||
        !value || !type.valid(value)) throw new Error("Invalid customization fields");
    return {schema: 1, kind, key, ...Object.fromEntries(type.fields.map(field => [field, value[field]]))};
  }

  function importCustom(text, kind, key) {
    if (typeof text !== "string" || new TextEncoder().encode(text).length > 512)
      throw new Error("Configuration exceeds 512 bytes");
    const data = JSON.parse(text);
    if (data?.schema !== 1 || data.kind !== kind || data.key !== key)
      throw new Error("Schema, object type or page ID differs");
    const object = customObject(kind, key, data);
    if (Object.keys(data).some(field => !Object.hasOwn(object, field)))
      throw new Error("Unsupported configuration field");
    return object;
  }

  const customEditors = new Map();
  function parsePresetBundle(text) {
    if (typeof text !== "string" || new TextEncoder().encode(text).length > 12288)
      throw new Error("Bundle exceeds 12288 bytes");
    const bundle = JSON.parse(text);
    if (bundle?.config_schema_version !== 1 || Object.keys(bundle).length !== 2 ||
        !Array.isArray(bundle.objects) || bundle.objects.length > 51)
      throw new Error("Unsupported preset bundle");
    const seen = new Set();
    return bundle.objects.map(entry => {
      const object = importCustom(JSON.stringify(entry), entry?.kind, entry?.key);
      const id = object.kind + "/" + object.key;
      if (seen.has(id)) throw new Error("Repeated object ID");
      seen.add(id);
      return object;
    });
  }

  function bindPresetTransfer() {
    const json = document.querySelector("#page-transfer-json");
    const choices = document.querySelector("#page-transfer-choices");
    const feedback = document.querySelector("#page-transfer-feedback");
    const stage = document.querySelector("#page-transfer-stage");
    const clear = () => { choices.replaceChildren(); stage.disabled = true; };
    json.oninput = () => { clear(); feedback.textContent = ""; };
    document.querySelector("#page-transfer-export").onclick = async event => {
      const button = event.currentTarget;
      button.disabled = true;
      const initial = json.value;
      try {
        const response = await fetch("/api/v1/customization", {cache: "no-store", signal: AbortSignal.timeout(5000)});
        if (!response.ok) throw new Error("Router preset library unavailable");
        const data = await response.json();
        if (data.schema !== 1) throw new Error("Unsupported library version");
        const bundle = JSON.stringify({config_schema_version: 1, objects: data.objects});
        const objects = parsePresetBundle(bundle);
        if (json.value !== initial) throw new Error("JSON changed during export. Your edits were kept.");
        json.value = bundle;
        clear();
        feedback.textContent = `Exported ${objects.length} saved Router presets.`;
      } catch (e) { feedback.textContent = e.message; }
      finally { button.disabled = false; }
    };
    document.querySelector("#page-transfer-preview").onclick = () => {
      clear();
      try {
        const changes = [];

        for (const object of parsePresetBundle(json.value)) {
          const editor = customEditors.get(object.kind + "/" + object.key);
          const describe = customTypes[object.kind].describe;
          if (!editor) throw new Error("Page editor unavailable");
          const before = editor.draft();
          if (JSON.stringify(before) === JSON.stringify(object)) continue;
          const box = document.createElement("input");
          box.type = "checkbox";
          box.checked = true;
          const label = document.createElement("label");
          const name = object.kind === "touch" ? "Page tap mappings" : object.kind === "profile" ? "Room profile "+object.key : object.kind === "rule" ? "Automation rule " + object.key : object.kind === "led_effect" ? "Automatic LED behaviour" : object.kind === "palette" ? paletteKeys[object.key] + " LED" :
            PAGE_NAMES[object.key] || "Custom page " + (object.key - 17);
          label.append(box, `${name}: ${describe(before)} → ${describe(object)}`);
          changes.push({box, label, editor, object, before});
        }
        choices.replaceChildren(...changes.map(change => change.label));
        const selected = () => changes.filter(change => change.box.checked);
        choices.onchange = () => { stage.disabled = selected().length === 0; };
        choices.onchange();
        feedback.textContent = `${changes.length} page drafts differ.`;
        stage.onclick = () => {
          try {
            const items = selected();
            if (items.some(({editor}) => editor.busy()))
              throw new Error("A page operation is in progress. Preview again after it finishes.");
            if (items.some(({editor, before}) => JSON.stringify(editor.draft()) !== JSON.stringify(before)))
              throw new Error("A page draft changed. Preview again.");
            for (const item of items) item.editor.stage(item.object);
            feedback.textContent = `Staged ${items.length} page drafts. Apply or save each reviewed page in its drawer.`;
          } catch (e) { feedback.textContent = e.message; }
          clear();
        };
      } catch (e) { feedback.textContent = e.message; }
    };
  }
  function customEditor(kind, page, ctx) {
    const id = kind + "/" + page;
    const type = customTypes[kind];
    if (customEditors.has(id)) {
      const editor = customEditors.get(id);
      editor.online(ctx.customOnline);
      return editor.node;
    }
    const node = document.createElement("fieldset");
    if (kind !== "layout") node.dataset.advanced = "";
    const add = (tag, text, parent = node) => {
      const el = document.createElement(tag);
      if (text) el.textContent = text;
      parent.append(el);
      return el;
    };
    const clock = kind === "clock";
    const layout = kind === "layout";
    add("legend", kind === "touch" ? "Page tap mappings" : kind === "profile" ? `Room profile ${page}` : kind === "rule" ? `Automation rule ${page}` : kind === "led_effect" ? "Automatic LED behaviour" : kind === "palette" ? paletteKeys[page] : layout ? `Custom page ${page - 17}` : page >= 18 ? `Custom page ${page-17} rotation` : clock ? "Clock summary" : "Rotation override");
    const inputs = add("fieldset");
    const input = (tag, label) => add(tag, "", add("label", label, inputs));
    let fields, load;
    if (kind === "touch") {
      const names = ["left","centre","right"];
      const note = add("p", "Swipes always navigate between pages; taps never change pages.", inputs);
      note.className = "context";
      const selectors = names.map((key,i) => {
        const el = input("select",key);
        tapActions.slice(0, 3).forEach((label,j)=>el.add(new Option(label,j)));
        el.value = i;
        return el;
      });
      fields = () => Object.fromEntries(names.map((key,i)=>[key,Number(selectors[i].value)]));
      load = o => names.forEach((key,i)=>{ const v = Number(o[key]); selectors[i].value = (v >= 0 && v <= 2) ? v : i; });
      inputs.oninput = () => change();
    } else if (kind === "profile") {
      const name = input("input","Profile name"); name.maxLength = 20;
      const template = input("select","Starting template");
      Object.keys(profileTemplates).forEach(key => template.add(new Option(key,key)));
      const controls = profileFields.map(([,lo,hi,step,label]) => {
        const el = input("input",label); el.type = "number"; el.min = lo; el.max = hi; el.step = step;
        el.placeholder = "Leave unchanged"; return el;
      });
      fields = () => ({name:name.value,values:controls.map(el => el.value || "-").join(",")});
      load = item => { name.value = item.name; item.values.split(",").forEach((v,i) => controls[i].value = v === "-" ? "" : v); };
      const action = (label, fn) => { const b = add("button",label,inputs); b.type = "button"; b.onclick = fn; };
      action("Stage template",() => { load({name:template.value,values:encodeProfile(profileTemplates[template.value])}); change(); });
      const source = input("select","Copy from slot");
      for (let i=1;i<=8;i++) if (i !== page) source.add(new Option(String(i),String(i)));
      action("Duplicate draft",() => { try { load(customEditors.get("profile/"+source.value).draft()); change(); }
        catch(e) { status.textContent = e.message; } });
      action("Stage deletion",() => { load({name:"",values:encodeProfile({})}); change(); });
      inputs.oninput = () => change();
    } else if (kind === "rule") {
      const enabled = input("input","Rule enabled"); enabled.type = "checkbox";
      const metric = input("select","When"), compare = input("select","Is");
      ruleMetrics.forEach((label,i)=>metric.add(new Option(label,String(i))));
      compare.add(new Option("At or above","0")); compare.add(new Option("At or below","1"));
      const num = (label,min,max,value,step="any") => { const el = input("input",label); el.type="number"; el.min=String(min); el.max=String(max); el.step=String(step); el.value=String(value); return el; };
      const threshold = num("Threshold",-10,5000,1200), hysteresis = num("Clear margin (hysteresis)",0,2500,100);
      const duration = num("Must hold for (seconds)",0,3600,300,1), cooldown = num("Cooldown (seconds)",60,86400,1800,1);
      const wstart = num("Window start (minute of day, equal values = always)",0,1439,0,1), wend = num("Window end (minute of day)",0,1439,0,1);
      const action = input("select","Then"), param = num("Action option (template, colour or page number)",0,17,1,1);
      ruleActions.forEach((label,i)=>action.add(new Option(label,String(i))));
      const tpl = input("select","Starting template");
      ruleTemplates.forEach(([label],i)=>tpl.add(new Option(label,String(i))));
      const useTpl = add("button","Stage template",inputs); useTpl.type = "button";
      const sample = num("Dry run: hypothetical reading",-10,5000,1500), held = num("Dry run: seconds condition has held",0,86400,600,1);
      const dry = add("output","",inputs); dry.setAttribute("aria-live","polite");
      const dryBtn = add("button","Preview (dry run, nothing is sent)",inputs); dryBtn.type = "button";
      fields = () => ({enabled:enabled.checked,metric:Number(metric.value),compare:Number(compare.value),threshold:threshold.valueAsNumber,
        hysteresis:hysteresis.valueAsNumber,duration:duration.valueAsNumber,wstart:wstart.valueAsNumber,wend:wend.valueAsNumber,
        cooldown:cooldown.valueAsNumber,action:Number(action.value),param:param.valueAsNumber});
      load = o => { enabled.checked=o.enabled; metric.value=String(o.metric); compare.value=String(o.compare); threshold.value=String(o.threshold);
        hysteresis.value=String(o.hysteresis); duration.value=String(o.duration); wstart.value=String(o.wstart); wend.value=String(o.wend);
        cooldown.value=String(o.cooldown); action.value=String(o.action); param.value=String(o.param); };
      useTpl.onclick = () => { load({enabled:true,...ruleTemplates[Number(tpl.value)][1]}); change(); };
      dryBtn.onclick = () => { try { const o = draft(); dry.textContent = ruleDryRun(o, sample.valueAsNumber, held.valueAsNumber); } catch (e) { dry.textContent = e.message; } };
      inputs.oninput = () => change();
    } else if (kind === "led_effect") {      const source = input("select","Colour source"), effect = input("select","Effect");
      ledSources.forEach((label,i)=>source.add(new Option(label,String(i))));
      ledEffects.forEach((label,i)=>effect.add(new Option(label,String(i))));
      const period = input("input","Effect period (seconds)"), quiet = input("input","Night brightness (%)");
      for (const [field,min,max,value] of [[period,2,10,4],[quiet,0,100,100]]) {
        field.type="number"; field.min=String(min); field.max=String(max); field.value=String(value);
      }
      fields = () => ({source:Number(source.value),effect:Number(effect.value),period:period.valueAsNumber,quiet_pct:quiet.valueAsNumber});
      load = o => { source.value=String(o.source); effect.value=String(o.effect); period.value=String(o.period); quiet.value=String(o.quiet_pct); };
      inputs.oninput=()=>change();
    } else if (kind === "palette") {
      const colour = input("input","Event colour");
      colour.type = "color";
      colour.value = "#" + colours[page];
      const enabled = input("input","Use custom colour");
      enabled.type = "checkbox";
      fields = () => ({rgb:parseInt(colour.value.slice(1),16),enabled:enabled.checked});
      load = item => { colour.value = "#" + item.rgb.toString(16).padStart(6,"0"); enabled.checked = item.enabled; };
      const reset = add("button","Stage original colour",inputs);
      reset.type = "button";
      reset.onclick = () => { load({rgb:parseInt(colours[page],16),enabled:false}); change(); };
      inputs.oninput = () => change();
    } else if (layout) {
      const name = input("input", "Page name");
      name.maxLength = 20;
      const select = (label, names) => {
        const el = input("select", label);
        names.forEach((title, index) => el.add(new Option(title, String(index))));
        return el;
      };
      const grid = select("Layout", widgetLayouts);
      const before = select("Insert before", PAGE_NAMES.slice(0,18));
      before.value = "8";
      const cells = Array.from({length:4}, (_, i) => select(`Widget ${i + 1}`, ["Empty", ...widgetLabels]));
      const toggle = label => {
        const el = input("input", label);
        el.type = "checkbox";
        return el;
      };
      const visible = toggle("Include in navigation"), rotate = toggle("Include in rotation"), home = toggle("Make Home");
      const templates = [["Minimal clock",0,"a"],["Environment overview",4,"fghd"],["Air quality dashboard",4,"cdef"],
        ["Work desk",5,"afg"],["Focus dashboard",3,"mno"],["Weather clock",3,"apq"],
        ["Infrastructure",4,"rtuv"],["Night clock",1,"al"]];
      const template = select("Starting template", templates.map(t => t[0]));
      const action = (label, callback) => {
        const button = add("button", label, inputs);
        button.type = "button";
        button.onclick = callback;
      };
      const canvas = add("canvas","",inputs);
      canvas.width = 160;
      canvas.height = 128;
      canvas.setAttribute("aria-label", "Custom page layout preview");
      const credit = add("div","",inputs);
      root.Cgdn1Views?.addCredit(credit, true);
      const zoom = select("Preview scale", ["1×","2×","3×"]);
      const dim = toggle("Dim preview");
      const dataMode = select("Preview readings", ["Current", "Sample", "Unavailable"]);
      const bounds = toggle("Show safe margin");
      fields = () => ({
        name:name.value, layout:Number(grid.value), before:Number(before.value), visible:visible.checked,
        rotate:rotate.checked, home:home.checked, widgets:cells.slice(0,widgetCapacity[Number(grid.value)])
          .filter(c => Number(c.value)).map(c => Number(c.value) <= 26 ? String.fromCharCode(96 + Number(c.value)) : String(Number(c.value) - 27)).join(""),
      });
      const preview = () => {
        cells.forEach((c,i) => { c.parentElement.hidden = i >= widgetCapacity[Number(grid.value)]; });
        canvas.style.width = (160 * (Number(zoom.value) + 1)) + "px";
        canvas.style.maxWidth = "100%";
        canvas.style.imageRendering = "pixelated";
        // Credit only a draft that shows outdoor widgets (p: temperature, q: AQI).
        credit.hidden = !/[pq]/.test(fields().widgets);
        root.Cgdn1OledPreview?.renderWidgets(canvas, fields(), widgetLabels, dim.checked,
          ctx.widgetPreviewContext(page), Number(dataMode.value), bounds.checked);
      };
      load = item => {
        name.value = item.name; grid.value = String(item.layout); before.value = String(item.before);
        cells.forEach((c,i) => { const s = item.widgets[i]; c.value = String(!s ? 0 : s >= "a" ? s.charCodeAt(0)-96 : 27+Number(s)); });
        visible.checked = item.visible; rotate.checked = item.rotate; home.checked = item.home;
        preview();
      };
      action("Use template", () => {
        const [name,layout,widgets] = templates[Number(template.value)];
        load({...fields(),name,layout,widgets,visible:true}); change();
      });
      // Template first; preview aids are for people who want them.
      const useTemplate = inputs.lastElementChild;
      inputs.prepend(template.parentElement, useTemplate);
      for (const aid of [before, zoom, dim, dataMode, bounds]) aid.parentElement.dataset.advanced = "";
      action("Copy other page into draft", () => {
        const other = customEditors.get("layout/" + (page === 18 ? 19 : 18));
        try { load({...other.draft(),home:false}); change(); }
        catch (e) { status.textContent = e.message; }
      });
      action("Clear page draft", () => {
        if (confirm("Clear this page draft? Apply it to remove the page from the device.")) {
          load({name:"",layout:0,widgets:"",before:8,visible:false,rotate:false,home:false}); change();
        }
      });
      inputs.oninput = event => {
        if (event.target === visible && !visible.checked) rotate.checked = home.checked = false;
        preview();
        if (![zoom,dim,template,dataMode,bounds].includes(event.target)) change();
      };
      preview();
    } else {
      const field = clock ? input("select", "Summary footer") :
        add("input", "", add("label", "Dwell in seconds (0 inherits, 15–300 overrides)"));
      if (clock) {
        clockFooters.forEach((name, index) => field.add(new Option(name, String(index))));
      } else {
        field.type = "number";
        field.min = "0";
        field.max = "300";
        field.value = "0";
      }
      const flag = input("input", clock ? "Show time" : "Pin while viewing this page");
      flag.type = "checkbox";
      flag.checked = clock;
      load = item => {
        field.value = String(item[type.fields[0]]);
        flag.checked = item[type.fields[1]];
      };
      fields = () => ({[type.fields[0]]: clock ? Number(field.value) : field.valueAsNumber, [type.fields[1]]: flag.checked});
      inputs.oninput = () => change();
    }
    const button = label => {
      const el = add("button", label);
      el.type = "button";
      return el;
    };
    const read = button("Read device");
    const apply = button("Apply to device");
    const activate = kind === "profile" ? button("Activate reviewed profile") : null;
    if (activate) apply.textContent = "Store definition on device";
    const transfer = add("textarea", "", add("label", kind === "profile" ? "Profile JSON" : kind === "rule" ? "Automation rule JSON" : kind === "palette" ? "Palette colour JSON" : layout ? "Widget page JSON" : clock ? "Clock summary JSON" : "Page rotation JSON"));
    transfer.maxLength = 512;
    const copy = button("Export draft");
    const stage = button("Preview import");
    const readSaved = button("Read Router preset");
    const save = button("Save draft on Router");
    const useSaved = button("Load saved values into draft");
    let library = null, saved = null;
    const status = add("output");
    status.setAttribute("aria-live", "polite");
    let baseline = null, busy = false, online = false, edited = false;
    const draft = () => customObject(kind, page, fields());
    const refresh = () => {
      read.disabled = busy || !online;
      apply.disabled = read.disabled || !baseline || !edited;
      if (activate) activate.disabled = read.disabled || edited || !baseline?.name;
      inputs.disabled = stage.disabled = busy;
      readSaved.disabled = busy;
      save.disabled = busy || library === null;
      useSaved.disabled = busy || saved === null;
    };
    const change = () => { edited = true; refresh(); if (clock) ctx.updatePagesOledPreview(page); };
    copy.onclick = () => {
      try { transfer.value = JSON.stringify(draft()); }
      catch (e) { status.textContent = e.message; }
    };
    stage.onclick = () => {
      try {
        const item = importCustom(transfer.value, kind, page);
        load(item);
        change();
        status.textContent = "Imported into the draft. Review before applying.";
      } catch (e) { status.textContent = e.message; }
    };
    const sync = async write => {
      busy = true;
      refresh();
      try {
        const object = write ? draft() : {schema: 1, kind, key: page};
        const op = write ? "custom_set" : "custom_read";
        const lease = write ? {revision: baseline.revision, boot: baseline.boot} : {};
        const ack = await ctx.customCommand({op, ...object, ...lease});
        if (ack.status === "blocked" && ack.reason === "conflict") {
          baseline = null;
          throw new Error("Device settings changed. Read the device to review its values alongside your draft.");
        }
        if (ack.status !== "applied" || ack.op !== op || ack.schema !== 1 || ack.key !== page ||
            ack.kind !== kind || ack.storage !== "ram" ||
            ![ack.boot, ack.revision].every(v => Number.isInteger(v) && v >= 0 && v <= 4294967295))
          throw new Error("Device did not confirm these settings");
        customObject(kind, page, ack);
        baseline = ack;
        if (write || !edited) {
          load(ack);
          edited = false;
          if (clock) ctx.updatePagesOledPreview(page);
        }
        if (activate) {
          const current = ack.current.split(",");
          const review = ack.values.split(",").flatMap((v,i) => v === "-" ? [] : [profileFields[i][4]+" "+current[i]+" → "+v]);
          status.textContent = "Last activated slot: "+(ack.active || "none")+". "+review.join("; ");
        } else status.textContent = `Device: ${type.describe(ack)}. Resets on reboot.`;
      } catch (e) { status.textContent = e.message; }
      finally { busy = false; refresh(); }
    };
    const libraryRequest = async write => {
      busy = true;
      refresh();
      try {
        let options = {cache: "no-store", signal: AbortSignal.timeout(5000)};
        if (write) {
          const object = draft();
          const session = await fetch("/api/v1/control/session", options);
          if (!session.ok) throw new Error("Router controls unavailable");
          const {csrf} = await session.json();
          options = {...options, method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({csrf, revision: library, object})};
        }
        const response = await fetch("/api/v1/customization", options);
        if (response.status === 409) throw new Error("Preset library changed. Read it again before saving.");
        if (!response.ok) throw new Error("Router preset library unavailable");
        const data = await response.json();
        if (data.schema !== 1 || !Number.isInteger(data.revision) || !Array.isArray(data.objects))
          throw new Error("Unsupported preset library");
        const item = data.objects.find(o => o.kind === kind && o.key === page);
        saved = item ? customObject(kind, page, item) : null;
        library = data.revision;
        status.textContent = saved ? `Router preset: ${type.describe(saved)}.` : "No Router preset saved for this page.";
      } catch (e) { library = saved = null; status.textContent = e.message; }
      finally { busy = false; refresh(); }
    };
    if (activate) activate.onclick = async () => {
      busy = true; refresh();
      try {
        const ack = await ctx.customCommand({op:"profile_apply",key:page,boot:baseline.boot,revision:baseline.revision,expected:baseline.current});
        baseline = null;
        if (ack.op !== "profile_apply" || ack.key !== page || !["applied","partial"].includes(ack.status))
          throw new Error("Activation unconfirmed: "+(ack.reason || ack.status)+". Read device to review again.");
        const failed = profileFields.filter((_,i) => ack.failed & (1 << i)).map(f => f[4]);
        status.textContent = "Active slot "+ack.active+". Receipt "+ack.id+(failed.length ? ". Unapplied: "+failed.join(", ") : ". All owned fields applied.");
      } catch(e) { baseline = null; status.textContent = e.message; }
      finally { busy = false; refresh(); }
    };
    readSaved.onclick = () => libraryRequest(false);
    save.onclick = () => libraryRequest(true);
    useSaved.onclick = () => {
      load(saved);
      change();
      status.textContent = "Router preset loaded into the draft.";
    };
    read.onclick = () => sync(false);
    apply.onclick = () => sync(true);
    const editor = {node, draft, busy: () => busy, stage(item) {
      load(item);
      change();
    }, online(value) { online = value; refresh(); }};
    editor.online(ctx.customOnline);
    customEditors.set(id, editor);
    return node;
  }

  function renderPageDrawer(page, ctx) {
    const drawer = document.createElement("div");
    drawer.className = "pm-drawer";
    drawer.hidden = !ctx.expandedPages.has(page);
    const smartSensor = (ctx.fixturePages || ctx.liveSmartPages) && page >= 2 && page <= 7;
    const infraPage = page >= 10 && page <= 13;
    const intelPage = page >= 14 && page <= 16;

    if (intelPage) {
      const notes = [
        "Environmental Outlook: summarizes sensor rates and bounded threshold predictions. Warnings appear only when a trend is steady.",
        "Ventilation Guidance: compares indoor CO₂/PM2.5 with modeled outdoor PM2.5 and outdoor forecast trends.",
        "Action Progress: tracks indoor delta and outcome in RAM while an action is active or recently finished.",
      ];
      const note = document.createElement("p");
      note.className = "context";
      note.textContent = notes[page - 14];
      drawer.append(note);
    }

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
      const recommended = regionalTarget(ctx, i);
      const updateExplain = () => {
        const res = formatSensorExplanation(sensor, i);
        const needsSetup = i === 0 && sensor.target[1] === "" && sensor.target[2] === "";
        explain.className = res.ok || needsSetup ? "context" : "banner banner-danger";
        explain.textContent = needsSetup
          ? "Choose personal Show above and Hide below levels. These values only control when this page appears."
          : recommended != null ? `Regional display target · Show above ${recommended} ${meta.unit}. Your custom target is saved separately.` : res.text;
      };

      if (sensor.conditional) {
        if (i !== 0) grid.dataset.advanced = "";
        const linkedFollow = Boolean(ctx.supportsV5Firmware && ((i === 1 && ctx.draft.pages.followPm25) || (i === 3 && ctx.draft.pages.followCo2)));
        const advVal = i === 1 ? (assistantPmTarget(ctx) || 25) : (ctx.draft.settings.co2_thresh || 1000);
        if (i < 4) {
          const showWrap = document.createElement("label");
          showWrap.textContent = `Show above (${meta.unit})`;
          const showIn = document.createElement("input");
          showIn.type = "number"; showIn.step = String(meta.step); showIn.min = "1"; showIn.max = String(meta.max);
          showIn.value = recommended != null ? String(recommended) : linkedFollow ? String(advVal) : sensor.target[1];
          showIn.disabled = linkedFollow || recommended != null;
          showIn.id = `page-show-above-${page}`;

          const hideWrap = document.createElement("label");
          hideWrap.textContent = `Hide below (${meta.unit})`;
          const hideIn = document.createElement("input");
          hideIn.type = "number"; hideIn.step = String(meta.step); hideIn.min = "1"; hideIn.max = String(meta.max);
          const linkedHyst = i === 1 ? Math.min(5, Math.max(1, Math.ceil(advVal / 2) - 1)) : 100;
          hideIn.value = recommended != null ? String(recommended - ctx.regionalPm.buffers[i - 1]) : linkedFollow
            ? String(advVal - linkedHyst)
            : (sensor.target[1] !== "" && sensor.target[2] !== "" ? String(Number(sensor.target[1]) - Number(sensor.target[2])) : "");
          hideIn.disabled = linkedFollow || recommended != null;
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
        if (i !== 0) tActions.dataset.advanced = "";
        if (i === 0) {
          const pm25 = ctx.draft.pages.sensors[1];
          const upper = regionalTarget(ctx, 1) ?? (ctx.draft.pages.followPm25 ? Number(assistantPmTarget(ctx)) : Number(pm25.target[1]));
          if (Number.isInteger(upper) && upper >= 3) {
            const copy = document.createElement("button");
            copy.type = "button";
            copy.className = "btn-secondary btn-sm";
            copy.textContent = `Use PM2.5's ${upper} ${meta.unit} number`;
            copy.onclick = () => {
              sensor.target = ["0", String(upper), String(Math.min(5, Math.ceil(upper / 2) - 1))];
              renderPageDraft(ctx);
            };
            tActions.append(copy);
          }
          const personal = document.createElement("p");
          personal.className = "context";
          personal.textContent = "PM1.0 has no regional target here. Set a personal display preference, or choose Always show or Hidden.";
          drawer.append(personal);
        }
        if (meta.recommended && recommended == null) {
          const recBtn = document.createElement("button");
          recBtn.type = "button";
          recBtn.className = "btn-secondary btn-sm";
          recBtn.textContent = "Restore recommended";
          recBtn.onclick = () => {
            if (ctx.regionalPm && [1, 2].includes(i)) {
              const threshold = ctx.regionalPm.targets[ctx.auth.lighting.scale * 2 + i - 1];
              sensor.target = ["0", String(threshold), String(ctx.regionalPm.buffers[i - 1])];
            } else sensor.target = [...meta.recommended];
            renderPageDraft(ctx);
          };
          tActions.append(recBtn);
        }
        if (recommended == null && (i === 1 || i === 3)) {
          const advVal = i === 1 ? (assistantPmTarget(ctx) || 25) : (ctx.draft.settings.co2_thresh || 1000);
          if (ctx.supportsV5Firmware) {
            const followLbl = document.createElement("label");
            followLbl.className = "inline-check";
            const followCb = document.createElement("input");
            followCb.type = "checkbox";
            followCb.id = `sensor-follow-${i}`;
            followCb.checked = i === 1 ? Boolean(ctx.draft.pages.followPm25) : Boolean(ctx.draft.pages.followCo2);
            followCb.onchange = () => {
              if (i === 1) ctx.draft.pages.followPm25 = followCb.checked;
              else ctx.draft.pages.followCo2 = followCb.checked;
              renderPageDraft(ctx, followCb.id);
            };
            followLbl.append(followCb, `Follow Air Assistant dynamically (${advVal} ${meta.unit})`);
            tActions.append(followLbl);
          } else {
            const followBtn = document.createElement("button");
            followBtn.type = "button";
            followBtn.className = "btn-secondary btn-sm";
            followBtn.textContent = `Follow Air Assistant (${advVal} ${meta.unit})`;
            followBtn.onclick = () => {
              const hyst = i === 1 ? Math.min(5, Math.max(1, Math.ceil(advVal / 2) - 1)) : 100;
              sensor.target = ["0", String(advVal), String(hyst)];
              renderPageDraft(ctx);
            };
            tActions.append(followBtn);
          }
        }
        if (ctx.regionalPm && [1, 2].includes(i)) {
          const sources = document.createElement("a");
          sources.href = "#lighting";
          sources.textContent = recommended == null ? "Use a linked regional target in Lighting" : "Change regional target source in Lighting";
          tActions.append(sources);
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

    if (ctx.draft.appearance && typeof ctx.draft.appearance.overrides === "string") {
      const ovWrap = document.createElement("div");
      ovWrap.className = "form-grid";
      const ovLbl = document.createElement("label");
      ovLbl.textContent = "Typography override";
      const ovSel = document.createElement("select");
      ovSel.id = `page-typo-override-${page}`;
      [
        ["0", "Inherit global appearance"],
        ["1", "Original (Legacy)"],
        ["2", "Modern (Inter)"],
        ["3", "High Readability (Atkinson)"],
        ["4", "Technical (IBM Plex Mono)"],
      ].forEach(([val, txt]) => ovSel.add(new Option(txt, val)));
      ovSel.value = ctx.draft.appearance.overrides[page] || "0";
      ovSel.onchange = () => {
        const chars = ctx.draft.appearance.overrides.split("");
        chars[page] = ovSel.value;
        ctx.draft.appearance.overrides = chars.join("");
        ctx.updatePagesOledPreview(page);
      };
      ovLbl.append(ovSel);
      ovWrap.append(ovLbl);
      drawer.append(ovWrap);
    }

    for (const kind of page === 0 && ctx.clockSummarySupported ? ["dwell", "clock"] : ["dwell"]) {
      if (ctx.customOnline || customEditors.has(kind + "/" + page))
        drawer.append(customEditor(kind, page, ctx));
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

    const pm1 = ctx.draft.pages.sensors[0];
    if (errors.length === 1 && errors[0].startsWith("PM1.0") && pm1.conditional && !hasUserTarget(pm1)) {
      pill.textContent = "Set a personal target";
      pill.dataset.tone = "warn";
      saveState.textContent = "Enter both PM1.0 levels, or choose Always show or Hidden.";
    } else if (errors.length) {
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

    window.Cgdn1Shell?.setDirty(document.querySelector("#pages-action-bar"), dirty && Boolean(ctx.auth.pages));
    if (applyBtn) applyBtn.disabled = !ctx.liveControls || !dirty || errors.length > 0;
    if (discardBtn) discardBtn.disabled = !dirty || !ctx.auth.pages;
    document.querySelector("#pages-conflict").hidden = !ctx.conflict.pages;
  }

  // One slot on screen at a time; the others keep their drafts while hidden.
  function slotPicker(container, label, groups) {
    let picker = container.querySelector(":scope > .slot-picker");
    if (!picker) {
      picker = document.createElement("label");
      picker.className = "slot-picker";
      const select = document.createElement("select");
      groups.forEach((_, i) => select.add(new Option(`${label} ${i + 1}`, String(i))));
      picker.append(label, select);
    }
    const select = picker.querySelector("select");
    const show = () => groups.forEach((nodes, i) => nodes.forEach(node => { node.hidden = i !== Number(select.value); }));
    select.onchange = show;
    if (groups[0][0].parentElement !== container) container.append(picker, ...groups.flat());
    show();
  }

  function renderPageDraft(ctx, focusId) {
    const lighting = document.querySelector("#palette-editor");
    lighting.hidden = !(ctx.paletteSupported && ctx.customOnline);
    if (!lighting.hidden) {
      if (ctx.effectSupported) {
        const node = customEditor("led_effect",0,ctx);
        if (node.parentElement !== lighting) lighting.append(node);
        node.hidden=false;
      } else if (customEditors.has("led_effect/0")) customEditors.get("led_effect/0").node.hidden=true;
      const select = lighting.querySelector("#palette-state");
      if (!select.length) paletteKeys.forEach((label,i) => select.add(new Option(label,String(i))));
      const display = () => {
        for (let i=0;i<paletteKeys.length;i++) {
          const node = customEditor("palette",i,ctx);
          if (node.parentElement !== lighting) lighting.append(node);
          node.hidden = i !== Number(select.value);
        }
      };
      select.onchange = display;
      display();
      lighting.querySelector("#palette-stage").onclick = () => {
        const preset = lighting.querySelector("#palette-preset").value;
        const schemes = {
          original:colours, standard:["00e400","ffff00","ff7e00","ff0000",...colours.slice(4)],
          muted:["498261","a49d60","ad794e","a95053","667aa0","589080","aa8060","a08850","508590","384447"],
          night:["10291a","332710","401d0a","520c0b","16182b","12291d","39250e","36240b","172024","080909"],
          focus:["508465","947d42","a36845","b14742","4461a0","467850","ae7440","928042","42607a","202832"],
        };
        const editors = paletteKeys.map((_,i) => customEditors.get("palette/" + i));
        const feedback = lighting.querySelector("#palette-feedback");
        if (editors.some(editor => editor.busy())) { feedback.textContent = "A colour operation is in progress."; return; }
        editors.forEach((editor,i) => editor.stage({rgb:parseInt(schemes[preset][i],16),enabled:preset !== "original"}));
        feedback.textContent = "Ten colours staged. Review each indication before saving or applying.";
      };
    }
    const profiles = document.querySelector("#profile-editor");
    if (profiles) {
      profiles.hidden = !(ctx.profileSupported && ctx.customOnline);
      if (!profiles.hidden) {
        const taps = customEditor("touch",0,ctx);
        if (taps.parentElement !== profiles) profiles.append(taps);
        slotPicker(profiles, "Room profile", Array.from({length: 8}, (_, i) => [customEditor("profile",i + 1,ctx)]));
      }
    }
    const rules = document.querySelector("#rule-editor");
    if (rules) {
      rules.hidden = !(ctx.ruleSupported && ctx.customOnline);
      if (!rules.hidden) slotPicker(rules, "Rule", Array.from({length: 8}, (_, i) => [customEditor("rule",i + 1,ctx)]));
    }
    const designer = document.querySelector("#widget-designer");    designer.hidden = !(ctx.widgetSupported && ctx.customOnline);
    if (!designer.hidden) slotPicker(designer, "Custom screen",
      [18,19].map(id => [customEditor("layout",id,ctx), customEditor("dwell",id,ctx)]));
    document.querySelector("#page-transfer").hidden = !ctx.customOnline;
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
      const intelPage = page >= 14 && page <= 16;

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

      const thumb = document.createElement("canvas");
      thumb.className = "pm-thumb";
      thumb.width = 160;
      thumb.height = 128;
      thumb.setAttribute("aria-hidden", "true");
      thumb.onclick = () => ctx.updatePagesOledPreview(page);
      ctx.drawThumbnail?.(thumb, page);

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
      } else if (page === 17) {
        INFRA_MODE_NAMES.forEach((name, i) => {
          const option = new Option(name, String(i));
          if (i === 4 && page === ctx.draft.pages.home) option.disabled = true;
          visSel.add(option);
        });
        visSel.value = String(ctx.draft.pages.productivityMode ?? 3);
        visSel.onchange = () => {
          const mode = Number(visSel.value);
          ctx.draft.pages.productivityMode = mode;
          if (mode === 4) {
            ctx.draft.pages.visible &= ~bit;
            ctx.draft.pages.rotate &= ~bit;
          } else ctx.draft.pages.visible |= bit;
          renderPageDraft(ctx, visSel.id);
        };
      } else if (intelPage) {
        const idx = page - 14;
        const modes = ctx.draft.pages.intelModes || [1, 1, 2];
        INTEL_MODE_NAMES[idx].forEach(([m, label]) => {
          const opt = new Option(label, String(m));
          if (m === 3 && page === ctx.draft.pages.home) opt.disabled = true;
          visSel.add(opt);
        });
        visSel.value = visible ? String(modes[idx]) : "3";
        visSel.onchange = () => {
          const m = Number(visSel.value);
          if (!ctx.draft.pages.intelModes) ctx.draft.pages.intelModes = [1, 1, 2];
          if (m === 3) { ctx.draft.pages.visible &= ~bit; ctx.draft.pages.rotate &= ~bit; }
          else { ctx.draft.pages.visible |= bit; ctx.draft.pages.intelModes[idx] = m; }
          renderPageDraft(ctx, visSel.id);
        };
      } else if (smartSensor) {
        visSel.add(new Option("Always show", "0"));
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
      if (!effInfo.tone || effInfo.tone === "ok") effCell.dataset.advanced = "";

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
      cfgBtn.textContent = ctx.expandedPages.has(page) ? "Close" : "Edit";
      cfgBtn.setAttribute("aria-label", `${cfgBtn.textContent} ${PAGE_NAMES[page]}`);
      cfgBtn.onclick = () => {
        if (ctx.expandedPages.has(page)) ctx.expandedPages.delete(page);
        else ctx.expandedPages.add(page);
        renderPageDraft(ctx, cfgBtn.id);
      };
      orderBtns.append(cfgBtn);

      li.dataset.hidden = String(!visible);
      li.dataset.expanded = String(ctx.expandedPages.has(page));
      main.append(handle, thumb, nameWrap, visSel, rotLabel, effCell, orderBtns);
      li.append(main, renderPageDrawer(page, ctx));
      return li;
    });

    pageList.replaceChildren(...rows);
    renderPageManagerChrome(ctx);
    syncDismissedState(ctx);
    ctx.updatePagesOledPreview(ctx.previewedPage);
    if (focusId) {
      const el = document.getElementById(focusId);
      if (el) el.focus();
    }
  }

  function syncDismissedState(ctx) {
    const statusEl = document.querySelector("#page-dismiss-status");
    const restoreBtn = document.querySelector("#page-restore-dismissed");
    const dismissed = Number.isInteger(ctx.dismissedMask) ? ctx.dismissedMask : null;
    const snoozed = Number.isInteger(ctx.snoozedMask) ? ctx.snoozedMask : null;
    if (restoreBtn && !restoreBtn.dataset.busy) restoreBtn.disabled = !ctx.liveControls;
    if (statusEl) {
      if (dismissed === null && snoozed === null) {
        statusEl.textContent = "Dismissed/snoozed: not reported by this firmware";
      } else {
        const count = mask => (mask === null ? 0 : ctx.draft.pages.order.filter(p => mask & (1 << p)).length);
        const d = count(dismissed), s = count(snoozed);
        statusEl.textContent = d || s
          ? `${d} dismissed · ${s} snoozed (hidden from swipe & rotation; inspect via Show on device)`
          : "No dismissed or snoozed screens";
      }
    }
    for (const page of ctx.draft.pages.order) {
      const nameWrap = document.querySelector(`#page-row-${page} .pm-row-name`);
      if (!nameWrap) continue;
      for (const old of nameWrap.querySelectorAll("[data-state-badge]")) old.remove();
      const bit = 1 << page;
      if (dismissed !== null && (dismissed & bit)) {
        const b = document.createElement("span");
        b.className = "pill pill-warn";
        b.dataset.stateBadge = "dismissed";
        b.textContent = "Dismissed";
        nameWrap.append(b);
      }
      if (snoozed !== null && (snoozed & bit)) {
        const b = document.createElement("span");
        b.className = "pill pill-info";
        b.dataset.stateBadge = "snoozed";
        b.textContent = "Snoozed";
        nameWrap.append(b);
      }
    }
  }

  const PAGE_ALPHA = "0123456789abcdefgh";

  function pageLayoutCommand(d, a, smart, supportsV5) {
    const same = (left, right) => JSON.stringify(left) === JSON.stringify(right);
    const layoutChanged = !a || d.order.join() !== a.order.join() || d.visible !== a.visible ||
      d.rotate !== a.rotate || d.home !== a.home || d.returnMinutes !== a.returnMinutes ||
      (d.order.includes(17) && (d.productivityMode ?? 3) !== (a.productivityMode ?? 3)) ||
      d.attention !== a.attention || d.assistant !== a.assistant || d.forecast !== a.forecast ||
      !same(d.sensors, a.sensors) || !same(d.infraModes, a.infraModes) ||
      !same(d.intelModes, a.intelModes) || d.followPm25 !== a.followPm25 || d.followCo2 !== a.followCo2;
    if (!layoutChanged) return null;
    const payload = {
      op: smart ? "smart_pages" : "pages",
      order: d.order.map(p => PAGE_ALPHA[p]).join(""),
      visible: d.visible, rotate: d.rotate, home: d.home, return_minutes: d.returnMinutes,
    };
    if (d.order.includes(17)) payload.p_mode = d.productivityMode ?? 3;
    if (smart) payload.sensors = encodeSensors(d, supportsV5);
    return payload;
  }

  root.Cgdn1Pages = {
    clockSummaryDraft: () => customEditors.get("clock/0")?.draft(),
    PAGE_ALPHA, pageLayoutCommand, customObject, importCustom, parsePresetBundle, ruleDryRun, ruleTemplates, bindPresetTransfer,
    PAGE_NAMES, SYSTEM_PAGE, LEGACY_ORDER, DEFAULT_ORDER_V4, DEFAULT_ORDER_V5, SENSOR_META, STORAGE_TEXT, PRESET_INFO,
    defaultPagesDraft, decodeSensors, decodeMeasurements, encodeSensors, validatePagesDraft,
    computePresetResult, detectPreset, renderPageManagerChrome, renderPageDraft, syncDismissedState,
  };
})(window);
