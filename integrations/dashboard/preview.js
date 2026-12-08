"use strict";

/* Smart Room Assistant Dashboard Core (V0.4.7) — State model, controls & view wiring. */

const V = window.Cgdn1Views;
const P = window.Cgdn1Pages;
const S = window.Cgdn1Settings;
const H = window.Cgdn1Shell;
const safely = H.safely;
const link = () => H.connection(state.lastOverview, state.controlCheck);

const defaultDisplayDraft = () => ({
  style: 0, fields: 31, row: 0, battery: 0, format24: false,
  rotationOn: false, smart: false, seconds: 60, shift: 20, dim: 25, night: false,
});
const defaultSettingsDraft = () => ({
  protect_mode: 0, dim_after: 2, sleep_after: 15, touch_wake: true,
  night_start: 22, night_start_m: 0, night_end: 7, night_end_m: 0, pm25_thresh: 25, co2_thresh: 1000,
  notify_on: true, notify_adv: true, notify_wake: true, notify_quiet: true,
  notify_led: true, notify_ttl: 20, shift: 20, shift_on: true, shift_dist: 2, dim: 25, night: false,
  pred_on: true, pred_h: 15, n_pred: true, n_vent: false, n_act: true, vent_on: true,
});
const PAGE_ALPHA = P.PAGE_ALPHA;
let productivityCtrl = null;
const defaultLightingDraft = () => ({
  mode: 0, scale: 3, brightness: 80, manual_brightness: 50, color: "#34a853",
});

const defaultAppearanceDraft = () => ({
  ...(window.Cgdn1Appearance?.DEFAULT_APPEARANCE || {
    profile: 0, clock_font: 0, sensor_font: 0, body_font: 0, diag_font: 0,
    text_size: 1, num_weight: 0, num_style: 0, indicator: 4, icon_style: 0,
    overrides: "00000000000000000",
  }),
});

const state = {
  liveControls: false,
  livePages: false,
  liveSmartPages: false,
  supportsV4Firmware: false,
  supportsV5Firmware: false,
  supportsV51Firmware: false,
  supportsSmartFirmware: false,
  fixturePages: false,
  checkedGateway: false,
  gatewayFirmware: null,
  gatewayRetryAt: 0,
  lastOverview: undefined,
  controlCheck: "pending",
  discovering: false,
  brightness: null,
  intelData: null,
  intelMetric: "co2",
  intelHorizon: 15,
  intelHistory: null,
  intelHistoryMetric: null,
  intelHistoryAt: 0,
  controlState: null,
  actionBusy: false,
  lastStagedPreset: null,
  previewedPage: 0,
  devicePage: 0,
  deviceVisiblePages: 0,
  effectivePages: 0,
  deviceReasons: "",
  measurements: Array(6).fill(null),
  flashWatch: null,
  flashDeadline: 0,
  settingsLoaded: false,
  lightingLoaded: false,
  appearanceLoaded: false,
  noticeGeneration: 0,
  pendingImport: null,
  expandedPages: new Set(),
  auth: { pages: null, display: null, settings: null, lighting: null, appearance: defaultAppearanceDraft() },
  draft: {
    pages: P.defaultPagesDraft(false),
    display: defaultDisplayDraft(),
    settings: defaultSettingsDraft(),
    lighting: defaultLightingDraft(),
    appearance: defaultAppearanceDraft(),
  },
  conflict: { pages: false, display: false, settings: false, lighting: false },
  lastResultMsg: { pages: "", display: "", settings: "", lighting: "" },
};

const clone = obj => JSON.parse(JSON.stringify(obj));
const eqJson = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const isPagesDirty = () => (state.auth.pages ? !eqJson(state.draft.pages, state.auth.pages) : true);
const isDisplayDirty = () => (state.auth.display ? !eqJson(state.draft.display, state.auth.display) : false);
const isSettingsDirty = () => state.auth.settings &&
  Object.keys(state.draft.settings).some(key => state.draft.settings[key] !== state.auth.settings[key]);
const isLightingDirty = () => (state.auth.lighting ? !eqJson(state.draft.lighting, state.auth.lighting) : false);

function liveSensorReading(idx) {
  if (state.measurements[idx] != null) return state.measurements[idx];
  const d = state.lastOverview?.indoor?.data;
  return d ? ([d.pm1, d.pm25, d.pm10, d.co2, d.temp, d.rh][idx] ?? null) : null;
}

const liveCommand = H.createTransport((fields, reply) => state.brightness.confirm(fields, reply));
state.brightness = S.createBrightness(state, liveCommand, () => { renderDisplayView(); shell.renderQuick(); });

async function runBatchCommands(steps, statusNode, resultsList, sectionKey) {
  if (resultsList) { resultsList.replaceChildren(); resultsList.hidden = false; }
  statusNode.textContent = `Applying ${steps.length} operation(s)…`;
  let ok = 0, fail = 0;
  for (const step of steps) {
    const li = document.createElement("li");
    li.textContent = `${step.label}: Sending…`;
    if (resultsList) resultsList.append(li);
    try {
      const ack = await liveCommand(step.payload);
      if (ack.status === "applied") {
        ok++;
        li.textContent = `${step.label}: Applied${ack.storage ? ` (${P.STORAGE_TEXT[ack.storage] || ack.storage})` : ""}`;
        await step.onSuccess?.(ack);
      } else {
        fail++;
        li.textContent = `${step.label}: ${ack.status === "blocked" ? "Rejected by device" : "Busy / replayed"} (not retried automatically)`;
      }
    } catch (err) {
      fail++;
      li.textContent = `${step.label}: ${err.message}`;
    }
  }
  const summary = fail === 0 ? `Applied ${ok}/${steps.length} command(s).`
    : ok > 0 ? `Partially applied: ${ok} succeeded, ${fail} failed or unconfirmed. Failed edits stay in your draft.`
    : `No changes applied (${fail} failed or unconfirmed).`;
  if (sectionKey) state.lastResultMsg[sectionKey] = summary;
  statusNode.textContent = summary;
}

// ============================================================================
// Authoritative <-> Draft Sync
// ============================================================================
function extractPagesFromAck(ack, smart) {
  const order = [...ack.order].map(c => PAGE_ALPHA.indexOf(c));
  const base = P.defaultPagesDraft(ack.order.length >= 14, ack.order.length >= 17);
  return {
    ...base,
    ...(smart || {}),
    order: [...order.filter(p => p !== P.SYSTEM_PAGE), P.SYSTEM_PAGE],
    visible: ack.visible | (1 << P.SYSTEM_PAGE) | (order.includes(17) && ack.p_mode !== 4 ? 1 << 17 : 0),
    productivityMode: ack.p_mode ?? 3,
    rotate: ack.rotate,
    home: ack.home,
    returnMinutes: ack.return_minutes,
    rotationOn: Boolean(ack.rotation_on),
    seconds: ack.seconds ?? 60,
  };
}

function extractDisplayFromAck(ack, smart) {
  return {
    style: ack.style ?? 0,
    fields: ack.fields ?? 31,
    row: ack.row ?? 0,
    battery: ack.battery ?? 0,
    format24: Boolean(ack.format24),
    rotationOn: Boolean(ack.rotation_on),
    smart: Boolean(smart?.smart),
    seconds: ack.seconds ?? 60,
    shift: ack.shift ?? 20,
    dim: ack.dim ?? 25,
    night: Boolean(ack.night),
  };
}

function adoptPageState(ack, confirmed = false) {
  if (!ack || ack.status !== "applied" || !/^(?:[0-9]{10}|[0-9a-d]{14}|[0-9a-g]{17}|[0-9a-h]{18})$/.test(ack.order ?? "")) return;
  state.livePages = true;
  state.controlState = ack;
  const smart = state.supportsSmartFirmware ? P.decodeSensors(ack.sensors) : null;
  state.liveSmartPages = smart !== null;
  state.supportsV4Firmware = ack.order.length >= 14;
  if (ack.order.length >= 17) state.supportsV5Firmware = true;
  if (smart) observeFlash(ack);
  state.devicePage = ack.page ?? 0;
  state.deviceVisiblePages = ack.visible;
  state.effectivePages = ack.effective ?? ack.visible;
  if (Number.isInteger(ack.dismissed)) state.dismissedPages = ack.dismissed;
  if (Number.isInteger(ack.snoozed_pages)) state.snoozedPages = ack.snoozed_pages;
  state.deviceReasons = typeof ack.reason === "string" ? ack.reason : "";
  if (ack.measurements) state.measurements = P.decodeMeasurements(ack.measurements);

  const nextAuthPages = extractPagesFromAck(ack, smart);
  const nextAuthDisplay = extractDisplayFromAck(ack, smart);

  if (state.auth.pages === null || !isPagesDirty()) {
    state.auth.pages = clone(nextAuthPages);
    state.draft.pages = clone(nextAuthPages);
    state.conflict.pages = false;
  } else if (!eqJson(state.auth.pages, nextAuthPages)) {
    state.auth.pages = clone(nextAuthPages);
    state.conflict.pages = true;
  }

  if (state.auth.display === null || !isDisplayDirty()) {
    state.auth.display = clone(nextAuthDisplay);
    state.draft.display = clone(nextAuthDisplay);
    state.conflict.display = false;
  } else if (!eqJson(state.auth.display, nextAuthDisplay)) {
    state.auth.display = clone(nextAuthDisplay);
    state.conflict.display = true;
  }

  if (state.auth.settings) {
    S.mergeReadback(state, { shift: nextAuthDisplay.shift, dim: nextAuthDisplay.dim, night: nextAuthDisplay.night }, confirmed);
  }

  if (state.previewedPage < 0 || state.previewedPage >= nextAuthPages.order.length) state.previewedPage = state.devicePage;
  document.querySelector("#page-apply").hidden = false;
  document.querySelector("#page-read").hidden = !smart;
  document.querySelector("#pm-rotation-mode option[value='smart']").hidden = !smart;
  const fwNote = document.querySelector("#page-firmware-note");
  fwNote.hidden = state.supportsV4Firmware;
  if (!state.supportsV4Firmware) fwNote.textContent = "Network storage, backup and network screens need a newer device firmware.";

  P.renderPageDraft(pageCtx());
  renderDisplayView();
  if (state.settingsLoaded) renderSettingsForm();
}

function adoptSettings(ack, confirmed = false) {
  if (!ack || ack.status !== "applied") return;
  state.settingsLoaded = true;
  const d = state.auth.display || state.draft.display;
  const nextAuth = {
    protect_mode: ack.protect_mode ?? 0, dim_after: ack.dim_after ?? 2, sleep_after: ack.sleep_after ?? 15,
    touch_wake: Boolean(ack.touch_wake), night_start: ack.night_start ?? 22, night_start_m: ack.night_start_m ?? 0,
    night_end: ack.night_end ?? 7, night_end_m: ack.night_end_m ?? 0,
    pm25_thresh: ack.pm25_thresh ?? 25, co2_thresh: ack.co2_thresh ?? 1000,
    notify_on: Boolean(ack.notify_on), notify_adv: Boolean(ack.notify_adv), notify_wake: Boolean(ack.notify_wake),
    notify_quiet: Boolean(ack.notify_quiet), notify_led: Boolean(ack.notify_led), notify_ttl: ack.notify_ttl ?? 20,
    pred_on: ack.pred_on !== undefined ? Boolean(ack.pred_on) : true, pred_h: ack.pred_h ?? 15,
    n_pred: ack.n_pred !== undefined ? Boolean(ack.n_pred) : true, n_vent: Boolean(ack.n_vent),
    n_act: ack.n_act !== undefined ? Boolean(ack.n_act) : true, vent_on: ack.vent_on !== undefined ? Boolean(ack.vent_on) : true,
  };
  if (!state.auth.settings) {
    const a = state.protectionReadback;
    Object.assign(nextAuth, { shift: d.shift, dim: d.dim, night: d.night,
      shift_on: a?.shift_on ?? true, shift_dist: a?.shift_dist ?? 2,
      level: state.brightness.view().reported });
  }
  S.mergeReadback(state, nextAuth, confirmed);
  document.querySelector("#settings-form").hidden = false;
  document.querySelector("#settings-fallback").hidden = true;
  renderSettingsForm();
  renderDisplayView();
}

function adoptLighting(ack) {
  if (!ack || ack.status !== "applied") return;
  state.lightingLoaded = true;
  const nextAuth = {
    mode: ack.mode, scale: ack.scale, brightness: ack.brightness,
    manual_brightness: ack.manual_brightness, color: `#${ack.color}`,
  };
  if (Number.isInteger(ack.regional) && ack.regional >= 0 && ack.regional <= 7 &&
      Array.isArray(ack.pm_targets) && ack.pm_targets.length === 8 &&
      ack.pm_targets.every(Number.isInteger)) {
    nextAuth.regional = ack.regional;
    state.regionalPm = { targets: ack.pm_targets, buffers: [ack.pm25_buffer, ack.pm10_buffer] };
  }
  if (state.auth.lighting === null || !isLightingDirty()) {
    state.auth.lighting = clone(nextAuth);
    state.draft.lighting = clone(nextAuth);
    state.conflict.lighting = false;
  } else if (!eqJson(state.auth.lighting, nextAuth)) {
    state.auth.lighting = clone(nextAuth);
    state.conflict.lighting = true;
  }
  document.querySelector("#lighting-form").hidden = false;
  document.querySelector("#lighting-fallback").hidden = true;
  renderLightingForm();
  if (state.livePages) P.renderPageDraft(pageCtx());
}

function observeFlash(ack) {
  const pill = document.querySelector("#page-device-status");
  const st = ack.storage;
  pill.textContent = P.STORAGE_TEXT[st] ?? "Synced";
  pill.dataset.tone = st === "stored" ? "ok" : st === "pending" ? "warn" : st === "error" ? "danger" : "";
  if (st !== "pending") {
    clearTimeout(state.flashWatch);
    state.flashWatch = null;
    state.flashDeadline = 0;
    return;
  }
  if (!state.flashDeadline) state.flashDeadline = Date.now() + 7 * 60 * 1000;
  if (state.flashWatch === null) {
    state.flashWatch = setTimeout(async () => {
      state.flashWatch = null;
      if (!state.liveSmartPages) { state.flashDeadline = 0; return; }
      if (Date.now() >= state.flashDeadline) {
        state.flashDeadline = 0;
        pill.textContent = "Flash save unconfirmed · Refresh";
        pill.dataset.tone = "warn";
        return;
      }
      try {
        const next = await liveCommand({ op: "read_pages" });
        if (next.status !== "applied" || next.op !== "read_pages") throw new Error("Unconfirmed");
        adoptPageState(next);
      } catch {
        observeFlash({ storage: "pending" });
      }
    }, 15000);
  }
}

async function discoverGateway(supportsSmart, isV4, firmware) {
  const current = () => firmware === state.gatewayFirmware;
  const show = () => { if (current()) render(state.lastOverview); };
  const read = async (op, adopt) => {
    // Nothing is asked of a device that is not there; the next poll retries.
    if (!link().ready) return;
    try {
      const reply = await liveCommand({ op });
      if (current()) { adopt(reply); show(); }
    } catch { /* retry on section open */ }
  };
  state.discovering = true;
  try {
    const r = await fetch("/api/v1/control/state", { cache: "no-store", signal: AbortSignal.timeout(4000) });
    if (!r.ok) throw new Error();
    const ack = await r.json();
    if (!current()) return;
    state.liveControls = true;
    state.controlCheck = "ok";
    state.livePages = false;
    if (!supportsSmart) adoptPageState(ack);
    notifyCtrl?.updateCapabilities();
    document.querySelector("#notification-feedback").value = "";
    show();
    if (supportsSmart) await read("read_pages", adoptPageState);
    if (isV4 && current()) await read("read_settings", adoptSettings);
    if (supportsSmart && current()) await read("read_lighting", reply => { if (reply?.status === "applied") adoptLighting(reply); });
    if (current()) ensureSectionLoaded(location.hash);
  } catch {
    if (current() && !state.liveControls) { state.controlCheck = "failed"; show(); }
  } finally {
    if (current()) state.discovering = false;
  }
}

// ============================================================================
// OLED Previews & View Renders
// ============================================================================
function buildPreviewContext(pageForDot) {
  const dotOrder = state.draft.pages.order.filter(p => state.draft.pages.visible & (1 << p));
  return {
    now: state.lastOverview?.generated_at || Math.floor(Date.now() / 1000),
    fw: state.gatewayFirmware || state.lastOverview?.status?.data?.fw || "0.4.0",
    online: state.lastOverview?.status?.data?.state === "online",
    clock: state.draft.display,
    clockSummary: [3,7,15,31,63,127].includes(state.lastOverview?.status?.data?.custom_types) ? P.clockSummaryDraft() : null,
    nextReminder: productivityCtrl?.getNextReminder(),
    indoor: state.lastOverview?.indoor?.data,
    weather: state.lastOverview?.weather?.data,
    aqi: state.lastOverview?.aqi?.data,
    forecast: state.lastOverview?.forecast?.data,
    clockIndoorFresh: state.lastOverview?.indoor?.state === "fresh",
    clockWeatherFresh: state.lastOverview?.weather?.state === "fresh",
    clockAqiFresh: state.lastOverview?.aqi?.state === "fresh",
    clockForecastFresh: state.lastOverview?.forecast?.state === "fresh",
    productivity: productivityCtrl?.getPreview(),
    recommendation: state.lastOverview?.recommendation,
    transmission: state.lastOverview?.transmission?.data,
    nas: state.lastOverview?.nas?.data,
    backup: state.lastOverview?.backup?.data,
    network: state.lastOverview?.network?.data,
    routers: state.lastOverview?.routers?.data,
    intel: state.intelData,
    sensorLayouts: state.draft.pages.sensors.map(s => s.layout),
    sensorTargets: state.draft.pages.sensors.map(s => s.target),
    sensorValues: P.SENSOR_META.map((_, idx) => liveSensorReading(idx)),
    appearance: state.draft.appearance,
    dotIndex: Math.max(0, dotOrder.indexOf(pageForDot)),
    dotTotal: dotOrder.length || 1,
  };
}

function drawThumbnail(canvas, page) {
  safely("Screen preview", canvas.parentElement, () =>
    window.Cgdn1OledPreview?.renderPage(canvas, page, buildPreviewContext(page)));
}

function updatePagesOledPreview(page) {
  state.previewedPage = page;
  const canvas = document.getElementById("pages-oled-canvas");
  const titleEl = document.getElementById("oled-preview-title");
  const capEl = document.getElementById("oled-preview-caption");
  const showBtn = document.getElementById("page-show-now");
  if (titleEl) titleEl.textContent = P.PAGE_NAMES[page] ?? "Page";
  if (window.Cgdn1OledPreview && canvas) {
    const info = window.Cgdn1OledPreview.renderPage(canvas, page, buildPreviewContext(page));
    if (capEl) capEl.textContent = info.label;
  }
  if (showBtn) {
    const onDeviceVisible = Boolean(state.deviceVisiblePages & (1 << page));
    const usable = link().ready;
    showBtn.disabled = !usable || !onDeviceVisible;
    showBtn.title = !usable ? link().help : !onDeviceVisible ? "Apply visibility first before showing on device" : "Show temporarily (30 s) on physical OLED";
  }
}

function updateDisplayOledPreview() {
  const canvas = document.getElementById("display-oled-canvas");
  const capEl = document.getElementById("display-oled-caption");
  if (window.Cgdn1OledPreview && canvas) {
    const pageToShow = state.livePages ? state.devicePage : 0;
    const info = window.Cgdn1OledPreview.renderPage(canvas, pageToShow, buildPreviewContext(pageToShow));
    if (capEl) capEl.textContent = `${P.PAGE_NAMES[pageToShow] || "Clock"} · ${info.label}`;
  }
}

async function showPageOnDevice(page, outNode) {
  outNode.textContent = `Sending Show ${P.PAGE_NAMES[page]}…`;
  try {
    const ack = await liveCommand({ op: "show_page", value: page });
    adoptPageState(ack);
    const bit = 1 << page;
    const heldOut = (Number.isInteger(state.dismissedPages) && (state.dismissedPages & bit)) ||
      (Number.isInteger(state.snoozedPages) && (state.snoozedPages & bit));
    outNode.textContent = ack.status === "applied"
      ? (heldOut
        ? `Showing ${P.PAGE_NAMES[ack.page]} for 30 s (remains dismissed/snoozed in OLED navigation).`
        : `Device is now showing ${P.PAGE_NAMES[ack.page]}.`)
      : "Device could not show this page.";
  } catch (e) { outNode.textContent = e.message; }
}

function pageCtx() {
  return {
    widgetPreviewContext: buildPreviewContext,
    effectSupported: [31,63,127].includes(state.lastOverview?.status?.data?.custom_types),profileSupported: state.lastOverview?.status?.data?.custom_types === 127, ruleSupported: [63,127].includes(state.lastOverview?.status?.data?.custom_types),
    paletteSupported: [15,31,63,127].includes(state.lastOverview?.status?.data?.custom_types),
    widgetSupported: [7,15,31,63,127].includes(state.lastOverview?.status?.data?.custom_types),
    clockSummarySupported: [3,7,15,31,63,127].includes(state.lastOverview?.status?.data?.custom_types),
    customOnline: Boolean(state.liveControls && state.lastOverview?.broker_connected &&
      state.lastOverview?.status?.data?.state === "online" && state.lastOverview.status.data.custom_schema === 1),
    customCommand: liveCommand,
    draft: state.draft,
    auth: state.auth,
    conflict: state.conflict,
    expandedPages: state.expandedPages,
    fixturePages: state.fixturePages,
    liveSmartPages: state.liveSmartPages,
    livePages: state.livePages,
    liveControls: link().ready,
    supportsV4Firmware: state.supportsV4Firmware,
    supportsV5Firmware: state.supportsV5Firmware,
    regionalPm: state.regionalPm,
    devicePage: state.devicePage,
    deviceVisiblePages: state.deviceVisiblePages,
    effectivePages: state.effectivePages,
    deviceReasons: state.deviceReasons,
    dismissedMask: Number.isInteger(state.dismissedPages) ? state.dismissedPages : null,
    snoozedMask: Number.isInteger(state.snoozedPages) ? state.snoozedPages : null,
    lastStagedPreset: state.lastStagedPreset,
    previewedPage: state.previewedPage,
    lastResultMsg: state.lastResultMsg,
    isPagesDirty,
    liveSensorReading,
    drawThumbnail, updatePagesOledPreview,
    renderDisplayView,
    showPageOnDevice,
  };
}

function renderDisplayView() {
  const { key, ready, help } = link();
  const statusEl = document.querySelector("#display-status-summary");
  const powerBadge = document.querySelector("#display-power-badge");
  if (!ready) {
    powerBadge.textContent = { connecting: "Connecting", offline: "Device offline", sample: "Sample data" }[key] || "Unavailable";
    powerBadge.dataset.tone = key === "offline" ? "danger" : "";
    statusEl.textContent = key === "offline" ? "The device is offline. Display controls resume when it reconnects." : help;
  } else if (state.draft.display.night) {
    powerBadge.textContent = "Night mode active"; powerBadge.dataset.tone = "warn";
    statusEl.textContent = "The screen may be asleep or dimmed for quiet hours.";
  } else {
    powerBadge.textContent = "Online"; powerBadge.dataset.tone = "ok";
    statusEl.textContent = `Showing ${P.PAGE_NAMES[state.devicePage]}. A touch wakes a sleeping screen.`;
  }

  const jumpSel = document.querySelector("#display-jump-page");
  const activePages = state.draft.pages.order.filter(p => state.deviceVisiblePages & (1 << p));
  if (jumpSel && activePages.length) {
    const curVal = jumpSel.value;
    jumpSel.replaceChildren(...activePages.map(p => new Option(P.PAGE_NAMES[p], String(p))));
    jumpSel.value = curVal !== "" && activePages.includes(Number(curVal)) ? curVal : String(state.devicePage);
  }
  document.querySelector("#display-jump-btn").disabled = !ready || activePages.length === 0;
  document.querySelector("#display-on").disabled = !ready;
  document.querySelector("#display-off").disabled = !ready;
  S.renderBrightness(state.brightness, ready);

  V.renderReadings("display-state-dl", [
    ["Current device page", state.livePages ? P.PAGE_NAMES[state.devicePage] : "—"],
    ["Home page", `${P.PAGE_NAMES[state.draft.pages.home]} (${state.draft.pages.returnMinutes ? `${state.draft.pages.returnMinutes}m return` : "Manual stay"})`],
    ["Auto-rotation", state.draft.display.rotationOn ? `${state.draft.display.smart ? "Smart" : "Standard"} · ${state.draft.display.seconds} s` : "Off"],
    ["Night mode", state.draft.display.night ? "Active (sleeping / quiet)" : "Inactive"],
  ]);
  const modeNames = ["Balanced", "Maximum protection", "Always-on"];
  V.renderReadings("display-protection-summary", [
    ["Protection mode", modeNames[state.draft.settings.protect_mode] ?? "Balanced"],
    ["Dim / Sleep timers", `${state.draft.settings.dim_after ? `${state.draft.settings.dim_after} min` : "Never"} · ${state.draft.settings.sleep_after ? `${state.draft.settings.sleep_after} min` : "Never"}`],
    ["Pixel shift / Dim %", `${state.draft.display.shift} s · ${state.draft.display.dim}%`],
    ["Night window", `${String(state.draft.settings.night_start).padStart(2, "0")}:00 – ${String(state.draft.settings.night_end).padStart(2, "0")}:00`],
  ]);

  const d = state.draft.display;
  document.querySelector("#clock-style-control").value = String(d.style);
  document.querySelector("#clock-row").value = String(d.row);
  document.querySelector("#clock-battery").value = String(d.battery);
  document.querySelector("#clock-format24").checked = d.format24;
  document.querySelectorAll(".clock-field").forEach(f => { f.checked = Boolean(d.fields & Number(f.value)); });

  const appChanged = window.Cgdn1Appearance
    ? window.Cgdn1Appearance.countChanges(state.draft.appearance, state.auth.appearance)
    : 0;
  const clkDirty = isDisplayDirty();
  const dirty = clkDirty || (state.supportsV51Firmware && appChanged > 0);
  const bar = document.querySelector("#display-action-bar");
  bar.hidden = !state.livePages && !state.supportsV51Firmware;
  H.setDirty(bar, dirty || appChanged > 0);
  document.querySelector("#display-conflict").hidden = !state.conflict.display;
  const pill = document.querySelector("#display-save-pill");
  const totalChanges = (clkDirty ? 1 : 0) + (state.supportsV51Firmware ? appChanged : 0);
  pill.textContent = dirty ? `Unsaved (${totalChanges})` : "Synced";
  pill.dataset.tone = dirty ? "warn" : "ok";
  document.querySelector("#display-save-state").textContent = state.lastResultMsg.display ||
    (dirty ? "Preview updated above. Apply to update the CGDN1." : (P.STORAGE_TEXT[state.auth.pages?.storage] || "Matches device"));
  document.querySelector("#display-discard").disabled = !dirty && appChanged === 0;
  document.querySelector("#display-apply").disabled = !ready || !dirty;
  updateDisplayOledPreview();
}

function renderSettingsForm() {
  for (const id of ["#set-night-start", "#set-night-end"]) {
    const sel = document.querySelector(id);
    if (sel && sel.options.length !== 24) {
      for (let h = 0; h < 24; h++) sel.add(new Option(`${String(h).padStart(2, "0")}:00`, String(h)));
    }
  }
  const online = link().ready;
  document.querySelector("#settings-offline-note").hidden = !state.settingsLoaded || online;
  document.querySelector("#settings-conflict").hidden = !state.conflict.settings;

  const s = state.draft.settings;
  document.querySelector("#set-pm25-thresh").value = String(s.pm25_thresh);
  document.querySelector("#set-co2-thresh").value = String(s.co2_thresh);
  document.querySelector("#set-protect-mode").value = String(s.protect_mode);
  document.querySelector("#set-dim-after").value = String(s.dim_after);
  document.querySelector("#set-sleep-after").value = String(s.sleep_after);
  const shiftInterval = document.querySelector("#set-shift-sec");
  shiftInterval.querySelector("[data-current-interval]")?.remove();
  if (![10, 20, 30, 60, 120].includes(s.shift)) {
    const current = new Option(`${s.shift} s (current)`, String(s.shift));
    current.dataset.currentInterval = "";
    shiftInterval.add(current);
  }
  shiftInterval.value = String(s.shift);
  document.querySelector("#set-shift-dist").value = String(s.shift_dist ?? 2);
  document.querySelector("#set-shift-on").checked = s.shift_on !== false;
  document.querySelector("#shift-disabled-warn").hidden = s.shift_on !== false;
  document.querySelector("#set-dim-pct").value = String(s.dim);
  document.querySelector("#set-touch-wake").checked = s.touch_wake;
  document.querySelector("#set-night-start").value = String(s.night_start);
  document.querySelector("#set-night-start-m").value = String(s.night_start_m ?? 0);
  document.querySelector("#set-night-end").value = String(s.night_end);
  document.querySelector("#set-night-end-m").value = String(s.night_end_m ?? 0);
  document.querySelector("#set-night-active").checked = s.night;
  document.querySelector("#set-notify-on").checked = s.notify_on;
  document.querySelector("#set-notify-adv").checked = s.notify_adv;
  document.querySelector("#set-notify-wake").checked = s.notify_wake;
  document.querySelector("#set-notify-quiet").checked = s.notify_quiet;
  document.querySelector("#set-notify-led").checked = s.notify_led;
  document.querySelector("#set-notify-ttl").value = String(s.notify_ttl);
  document.querySelector("#set-pred-on").checked = Boolean(s.pred_on);
  document.querySelector("#set-pred-h").value = String(s.pred_h ?? 15);
  document.querySelector("#set-vent-on").checked = Boolean(s.vent_on);
  document.querySelector("#set-notify-pred").checked = Boolean(s.n_pred);
  document.querySelector("#set-notify-vent").checked = Boolean(s.n_vent);
  document.querySelector("#set-notify-act").checked = Boolean(s.n_act);
  window.Cgdn1Insights?.applyV5Capabilities?.(state, state.supportsV5Firmware);

  S.render(state);
  document.querySelector("#notify-ttl-summary").textContent = `${s.notify_ttl} seconds`;
  window.Cgdn1Appearance?.syncNightTimeInputs(state);

  const dirty = Boolean(isSettingsDirty());
  H.setDirty(document.querySelector("#settings-action-bar"), dirty);
  const valid = document.querySelector("#settings-form").checkValidity();
  const pill = document.querySelector("#settings-draft-pill");
  const fb = document.querySelector("#settings-feedback");
  pill.textContent = !valid ? "Invalid value" : dirty ? "Unsaved changes" : "Synced";
  pill.dataset.tone = !valid ? "danger" : dirty ? "warn" : "ok";
  if (state.lastResultMsg.settings) fb.textContent = state.lastResultMsg.settings;
  else if (!dirty) fb.textContent = "Matches device";
  else fb.textContent = online ? "Click Apply settings to write to device." : "Offline: edits held in draft.";
  document.querySelector("#settings-discard").disabled = !dirty;
  document.querySelector("#settings-apply").disabled = !online || !dirty || !valid;
}

function renderLightingForm() {
  window.Cgdn1Appearance?.renderLighting(state, isLightingDirty());
}

// ============================================================================
// Main Overview Snapshot Render
// ============================================================================
function render(snapshot) {
  state.lastOverview = snapshot;
  safely("Brightness", "#live-display-controls", () => state.brightness.observe(snapshot));
  const status = snapshot?.status?.data;

  if (snapshot?.fixture && !state.fixturePages) {
    const fVer = String(status?.fw ?? "").split(".").map(Number);
    const isV5Fix = fVer[0] > 0 || fVer[1] >= 5;
    state.fixturePages = true;
    state.supportsV4Firmware = true;
    state.supportsV5Firmware = isV5Fix;
    state.supportsV51Firmware = window.Cgdn1Appearance?.supportsV051(status?.fw) || false;
    appearanceCtrl?.updateCapability(status?.fw);
    state.draft.pages = P.defaultPagesDraft(true, isV5Fix);
    state.auth.pages = clone(state.draft.pages);
    state.auth.display = clone(state.draft.display);
    P.renderPageDraft(pageCtx());
  }
  if (snapshot && !snapshot.fixture && (!state.checkedGateway || state.gatewayFirmware !== status?.fw ||
      (!state.discovering && !state.livePages && status?.state === "online" && Date.now() >= state.gatewayRetryAt))) {
    if (state.gatewayFirmware !== status?.fw) {
      state.livePages = false;
      state.liveSmartPages = false;
      state.liveControls = false;
      state.controlCheck = "pending";
    }
    state.checkedGateway = true;
    state.gatewayRetryAt = Date.now() + 15000;
    state.gatewayFirmware = status?.fw;
    const version = String(state.gatewayFirmware ?? "").split(".").map(Number);
    state.supportsSmartFirmware = version[0] > 0 || version[1] > 3 || (version[1] === 3 && version[2] >= 7);
    state.supportsV4Firmware = version[0] > 0 || version[1] >= 4;
    state.supportsV5Firmware = version[0] > 0 || version[1] >= 5;
    state.supportsV51Firmware = window.Cgdn1Appearance?.supportsV051(status?.fw) || false;
    appearanceCtrl?.updateCapability(status?.fw);
    notifyCtrl?.updateCapabilities();
    discoverGateway(state.supportsSmartFirmware, state.supportsV4Firmware, state.gatewayFirmware);
  }

  const { key, ready, label } = link();
  document.querySelector("#page-manager").hidden = !(snapshot?.fixture || (ready && state.livePages));
  document.querySelector("#page-manager-wait").hidden = !document.querySelector("#page-manager").hidden;
  const notifyHidden = !(snapshot?.fixture || ready);
  document.querySelector("#notification-fixture").hidden = notifyHidden;
  const notifyOff = document.querySelector("#notify-offline-note");
  if (notifyOff) notifyOff.hidden = !notifyHidden;
  notifyCtrl?.updateCapabilities();
  document.querySelector("#lighting-read").hidden = !(ready && state.liveSmartPages);
  document.querySelector("#settings-read").hidden = !(ready && state.supportsV4Firmware);
  if (!ready || !state.liveSmartPages) {
    document.querySelector("#lighting-form").hidden = true;
    document.querySelector("#lighting-fallback").hidden = false;
  }
  if (!ready || !state.supportsV4Firmware) {
    if (!state.settingsLoaded) {
      document.querySelector("#settings-form").hidden = true;
      document.querySelector("#settings-fallback").hidden = false;
    }
  }

  document.querySelector("#source").textContent = snapshot?.fixture ? "Sample data · local fixture" : "Local environment";
  const header = document.querySelector("#connection");
  header.textContent = label;
  header.dataset.state = key;

  safely("Room advice", ".recommendation", () => renderAdvice(snapshot, ready));
  safely("Room readings", "#overview", () => renderRoom(snapshot));
  safely("Weather", "#weather", () => V.renderWeather(snapshot));
  const nowSec = snapshot?.generated_at;
  safely("Downloads", "#infra-transmission", () => V.renderTransmission(snapshot?.transmission, nowSec));
  safely("Network storage", "#infra-nas", () => V.renderNas(snapshot?.nas, nowSec));
  safely("Router backups", "#infra-backup", () => V.renderBackup(snapshot?.backup, nowSec));
  safely("Home network", "#infra-network", () => V.renderNetwork(snapshot?.network, snapshot?.routers, nowSec));
  safely("Service summary", "#infrastructure", () => V.renderInfraSummary(snapshot));
  safely("Diagnostics", "#system", () => renderDiagnostics(snapshot));
  safely("Display", "#display", renderDisplayView);
  if (state.settingsLoaded) safely("Settings", "#settings", renderSettingsForm);
  if (state.lightingLoaded) safely("Light", "#lighting", renderLightingForm);
  safely("Screen preview", "#pages", () => { updatePagesOledPreview(state.previewedPage); P.syncDismissedState(pageCtx()); });
  safely("Insights", "#insights", () => window.Cgdn1Insights?.renderAll?.(snapshot, state));
  safely("Status summary", "#system", () => shell.update(snapshot));
}

function renderAdvice(snapshot, ready) {
  const rec = snapshot?.recommendation;
  const severity = rec?.severity;
  const nowSec = snapshot?.generated_at;
  const headings = { WAIT: "Waiting for sensor data", OK: "Air quality comfortable",
    MOD: "Air quality notice", HIGH: "Air quality advisory", ALERT: "Air quality alert" };
  const recHeadline = rec?.action || headings[severity] || "Room advice unavailable";
  document.querySelector("#recommendation").textContent = recHeadline;
  document.querySelector(".recommendation").dataset.level = severity ?? "WAIT";
  const ovPill = document.querySelector("#overview-sev-pill");
  const verdicts = { WAIT: "Waiting", OK: "Good", MOD: "Could be better", HIGH: "Needs attention", ALERT: "Act now" };
  ovPill.textContent = verdicts[severity ?? "WAIT"] || severity;
  document.querySelector("#overview-orb").setAttribute("href",
    `/icons.svg#${severity === "OK" ? "good" : severity && severity !== "WAIT" ? "warn" : "air"}`);
  ovPill.dataset.tone = severity === "OK" ? "ok" : ["MOD", "HIGH"].includes(severity) ? "warn" : severity === "ALERT" ? "danger" : "";

  let expl = rec?.reason || (severity ? "Device advisory active. Snooze or inspect details on the device." : "Advice appears when the device is online and sending readings.");
  if (rec?.snoozed) expl += " · Snoozed (30m)";
  if (snapshot?.indoor?.sample_at) expl += ` · Updated ${V.formatRelativeAge(snapshot.indoor.sample_at, nowSec)}`;
  document.querySelector("#explanation").textContent = expl;
  document.querySelector("#overview-snooze").hidden = !(ready && severity && severity !== "WAIT" && severity !== "OK" && !rec?.snoozed);

  const nCard = document.querySelector("#notify-advisor-card");
  nCard.dataset.level = severity ?? "WAIT";
  const nPill = document.querySelector("#notify-adv-pill");
  nPill.textContent = ovPill.textContent;
  nPill.dataset.tone = ovPill.dataset.tone;
  document.querySelector("#notify-adv-heading").textContent = recHeadline;
  document.querySelector("#notify-adv-detail").textContent = expl;
  document.querySelector("#live-snooze").disabled = !ready || Boolean(rec?.snoozed);

}

function renderRoom(snapshot) {
  const nowSec = snapshot?.generated_at;
  const indoor = snapshot?.indoor?.data;
  const weather = snapshot?.weather?.data;
  const aqi = snapshot?.aqi?.data;
  document.querySelector("#indoor-state").textContent = V.timestamp(snapshot?.indoor, "Indoor sensors", nowSec);
  document.querySelector("#outdoor-state").textContent = snapshot?.weather?.sample_at ? `Modeled · ${V.formatRelativeAge(snapshot.weather.sample_at, nowSec)}` : "Modeled estimates";

  const indoorRows = [
    ["Temperature", V.measurement(indoor?.temp, "°C", 1)],
    ["Humidity", V.measurement(indoor?.rh, "%", 0)],
    ["CO₂", V.measurement(indoor?.co2, "ppm", 0)],
    ["PM2.5", V.measurement(indoor?.pm25, "µg/m³", 0)],
  ];
  if (indoor?.pm1 != null) indoorRows.push(["PM1.0", V.measurement(indoor.pm1, "µg/m³", 0)]);
  if (indoor?.pm10 != null) indoorRows.push(["PM10", V.measurement(indoor.pm10, "µg/m³", 0)]);
  V.renderReadings("indoor-readings", indoorRows);
  V.renderReadings("outdoor-summary", [
    ["Temperature", V.measurement(weather?.temp_c, "°C", 1)],
    ["US AQI", aqi ? `${aqi.us_aqi} (${V.aqiCategory(aqi.us_aqi).label})` : null],
  ]);

}

function renderDiagnostics(snapshot) {
  const status = snapshot?.status?.data;
  const indoor = snapshot?.indoor?.data;
  const weather = snapshot?.weather?.data;
  const aqi = snapshot?.aqi?.data;
  const feedSummary = ["indoor", "weather", "aqi", "forecast", "transmission", "nas", "backup", "network", "routers"]
    .map(k => `${k}:${snapshot?.[k]?.state ?? "missing"}`).join(" · ");
  document.querySelector("#system-summary").textContent = snapshot?.fixture ? "Fixture diagnostics" : `Feeds: ${feedSummary}`;
  V.renderReadings("diagnostics", [
    ["Firmware", status?.fw],
    ["Message service", snapshot?.broker_connected ? "Connected" : "Disconnected"],
    ["Free heap", V.measurement(indoor?.heap, "B")],
    ["Weather source", weather?.src],
    ["Air quality source", aqi?.src],
    ["Page storage", document.querySelector("#page-device-status").textContent || "—"],
  ]);
  const webuiWrap = document.querySelector("#webui-link-wrap");
  const webuiLink = document.querySelector("#webui-link");
  const settingsWebui = document.querySelector("#settings-webui-link");
  if (snapshot?.device_webui_url) {
    webuiLink.href = snapshot.device_webui_url;
    webuiWrap.hidden = false;
    if (settingsWebui) { settingsWebui.href = snapshot.device_webui_url; settingsWebui.target = "_blank"; settingsWebui.rel = "noopener noreferrer"; }
  } else {
    webuiWrap.hidden = true;
  }

}

// Export / Import & Browser-Local Profiles (delegated to dashboard-views.js)
function applyImportedDraft(cfg) {
  state.draft.pages = clone(cfg.pages);
  state.draft.display = clone(cfg.display);
  state.draft.settings = clone(cfg.settings);
  if (cfg.lighting) {
    const regional = state.draft.lighting.regional;
    state.draft.lighting = clone(cfg.lighting);
    if (state.regionalPm && !Number.isInteger(state.draft.lighting.regional))
      state.draft.lighting.regional = regional;
  }
  if (cfg.appearance && window.Cgdn1Appearance) {
    state.draft.appearance = window.Cgdn1Appearance.sanitizeAppearance(cfg.appearance);
    appearanceCtrl?.writeFormFromDraft(state.draft.appearance);
    appearanceCtrl?.renderPreview();
  }
  P.renderPageDraft(pageCtx());
  renderDisplayView();
  if (state.settingsLoaded) renderSettingsForm();
  if (state.lightingLoaded) renderLightingForm();
}
V.wireConfigAndProfiles({
  draft: state.draft,
  getFw: () => state.gatewayFirmware,
  isV4: () => state.supportsV4Firmware,
  isV5: () => state.supportsV5Firmware,
  isV51: () => state.supportsV51Firmware,
  isSmart: () => state.liveSmartPages || state.fixturePages,
  applyImportedDraft,
});

// ============================================================================
// Event Wiring
// ============================================================================
document.querySelector("#live-brightness").oninput = ev => state.brightness.setDraft(Number(ev.target.value));
document.querySelector("#display-on").onclick = async () => {
  const out = document.querySelector("#display-control-result");
  out.textContent = "Sending Turn on…";
  try {
    const ack = await liveCommand({ op: "display", on: true });
    out.textContent = `Device display is ${ack.on ? "on" : "off"} (${ack.status}).`;
  } catch (e) { out.textContent = e.message; }
};
document.querySelector("#display-off").onclick = async () => {
  const out = document.querySelector("#display-control-result");
  out.textContent = "Sending Turn off…";
  try {
    const ack = await liveCommand({ op: "display", on: false });
    out.textContent = `Device display is ${ack.on ? "on" : "off"} (${ack.status}).`;
  } catch (e) { out.textContent = e.message; }
};
document.querySelector("#brightness-control").onsubmit = async ev => {
  ev.preventDefault();
  const { draft } = state.brightness.view();
  if (draft === null) return;
  try { await state.brightness.apply(draft); }
  catch { /* the brightness status line reports it */ }
};
document.querySelector("#display-jump-btn").onclick = () => {
  showPageOnDevice(Number(document.querySelector("#display-jump-page").value), document.querySelector("#display-control-result"));
};

document.querySelector("#clock-style-control").onchange = ev => {
  const style = Number(ev.target.value);
  const defaults = [31, 7, 0, 7], footers = [0, 1, 3, 2];
  state.draft.display.style = style;
  state.draft.display.fields = defaults[style];
  state.draft.display.row = footers[style];
  renderDisplayView();
};
document.querySelector("#clock-row").onchange = ev => { state.draft.display.row = Number(ev.target.value); renderDisplayView(); };
document.querySelector("#clock-battery").onchange = ev => { state.draft.display.battery = Number(ev.target.value); renderDisplayView(); };
document.querySelector("#clock-format24").onchange = ev => { state.draft.display.format24 = ev.target.checked; renderDisplayView(); };
document.querySelectorAll(".clock-field").forEach(f => {
  f.onchange = () => {
    state.draft.display.fields = [...document.querySelectorAll(".clock-field:checked")].reduce((m, el) => m | Number(el.value), 0);
    renderDisplayView();
  };
});
document.querySelector("#display-discard").onclick = () => {
  if (state.auth.display) state.draft.display = clone(state.auth.display);
  if (state.auth.appearance) {
    state.draft.appearance = clone(state.auth.appearance);
    appearanceCtrl?.writeFormFromDraft(state.draft.appearance);
    appearanceCtrl?.renderPreview();
  }
  state.conflict.display = false;
  document.querySelector("#display-op-results").hidden = true;
  renderDisplayView();
};
document.querySelector("#display-refresh").onclick = async () => {
  document.querySelector("#display-save-state").textContent = "Refreshing…";
  try {
    adoptPageState(await liveCommand({ op: "read_pages" }));
    if (state.supportsV51Firmware) {
      adoptAppearance(await liveCommand({ op: "read_appearance" }));
    }
  } catch (e) { document.querySelector("#display-save-state").textContent = e.message; }
};
document.querySelector("#display-conflict-keep").onclick = () => { state.conflict.display = false; renderDisplayView(); };
document.querySelector("#display-conflict-load").onclick = () => {
  if (state.auth.display) state.draft.display = clone(state.auth.display);
  if (state.auth.appearance) {
    state.draft.appearance = clone(state.auth.appearance);
    appearanceCtrl?.writeFormFromDraft(state.draft.appearance);
    appearanceCtrl?.renderPreview();
  }
  state.conflict.display = false;
  renderDisplayView();
};
document.querySelector("#display-apply").onclick = async () => {
  if (!state.auth.display && !state.supportsV51Firmware) return;
  const steps = [], d = state.draft.display, a = state.auth.display;
  if (a && (d.style !== a.style || d.fields !== a.fields || d.row !== a.row || d.battery !== a.battery || d.format24 !== a.format24)) {
    steps.push({
      label: "Clock appearance",
      payload: { op: "clock", style: d.style, fields: d.fields, row: d.row, battery: d.battery, format24: d.format24 },
      onSuccess: ack => adoptPageState(ack),
    });
  }
  if (state.supportsV51Firmware && window.Cgdn1Appearance &&
      window.Cgdn1Appearance.countChanges(state.draft.appearance, state.auth.appearance) > 0) {
    steps.push({
      label: "Appearance & typography",
      payload: window.Cgdn1Appearance.appearancePayload(state.draft.appearance),
      onSuccess: ack => adoptAppearance(ack),
    });
  }
  if (!steps.length) return;
  await runBatchCommands(steps, document.querySelector("#display-save-state"), document.querySelector("#display-op-results"), "display");
  renderDisplayView();
};

// Page Manager events
const presetSelect = document.querySelector("#page-preset");
presetSelect.onchange = () => {
  const val = presetSelect.value;
  document.querySelector("#page-stage").disabled = val === "custom";
  document.querySelector("#page-preset-help").textContent = P.PRESET_INFO[val] || P.PRESET_INFO.custom;
  const fbNote = document.querySelector("#page-fallback-note");
  if (val !== "custom") {
    const sim = P.computePresetResult(state.draft.pages, val);
    fbNote.hidden = !sim.fallbackReason;
    if (sim.fallbackReason) fbNote.textContent = sim.fallbackReason;
  } else {
    fbNote.hidden = true;
  }
};
document.querySelector("#page-stage").onclick = () => {
  const val = presetSelect.value;
  if (val === "custom") return;
  state.draft.pages = P.computePresetResult(state.draft.pages, val).draft;
  state.lastStagedPreset = val;
  document.querySelector("#page-fallback-note").hidden = true;
  P.renderPageDraft(pageCtx());
};
document.querySelector("#page-default-order").onclick = () => {
  state.draft.pages.order = state.draft.pages.order.length === 14 ? [...P.DEFAULT_ORDER_V4] : [...P.LEGACY_ORDER];
  P.renderPageDraft(pageCtx());
};
document.querySelector("#page-home").onchange = ev => { state.draft.pages.home = Number(ev.target.value); P.renderPageDraft(pageCtx()); };
document.querySelector("#page-return").onchange = ev => { state.draft.pages.returnMinutes = Number(ev.target.value); P.renderPageManagerChrome(pageCtx()); };
document.querySelector("#pm-rotation-mode").onchange = ev => {
  const v = ev.target.value;
  state.draft.pages.rotationOn = v !== "off";
  state.draft.pages.smart = v === "smart";
  state.draft.display.rotationOn = state.draft.pages.rotationOn;
  state.draft.display.smart = state.draft.pages.smart;
  P.renderPageDraft(pageCtx());
};
document.querySelector("#pm-rotation-seconds").oninput = ev => {
  const val = Number(ev.target.value);
  if (Number.isFinite(val)) { state.draft.pages.seconds = val; state.draft.display.seconds = val; }
  P.renderPageManagerChrome(pageCtx());
};
document.querySelector("#attention-visit").onchange = ev => { state.draft.pages.attention = ev.target.checked; P.renderPageManagerChrome(pageCtx()); };
document.querySelector("#page-show-now").onclick = () => showPageOnDevice(state.previewedPage, document.querySelector("#page-preview"));
document.querySelector("#page-restore").onclick = () => {
  state.draft.pages = P.defaultPagesDraft(state.supportsV4Firmware);
  state.lastStagedPreset = "all";
  presetSelect.value = "custom";
  presetSelect.onchange();
  P.renderPageDraft(pageCtx());
};
document.querySelector("#page-discard").onclick = () => {
  if (!state.auth.pages) return;
  state.draft.pages = clone(state.auth.pages);
  if (state.auth.display) state.draft.display = clone(state.auth.display);
  state.conflict.pages = false;
  state.lastStagedPreset = null;
  document.querySelector("#page-op-results").hidden = true;
  P.renderPageDraft(pageCtx());
};
document.querySelector("#page-read").onclick = async () => {
  document.querySelector("#page-save-state").textContent = "Refreshing from device…";
  try { adoptPageState(await liveCommand({ op: "read_pages" })); }
  catch (e) { document.querySelector("#page-save-state").textContent = e.message; }
};
document.querySelector("#page-restore-dismissed").onclick = async ev => {
  const btn = ev.currentTarget, out = document.querySelector("#page-restore-dismissed-result");
  if (!link().ready) return;
  btn.dataset.busy = "1"; btn.disabled = true; out.textContent = "Restoring dismissed screens…";
  try {
    const ack = await liveCommand({ op: "restore_dismissed" });
    out.textContent = ack.status === "applied" ? "Dismissed screens restored." : `Not applied (${ack.status}).`;
    if (ack.status === "applied") {
      state.dismissedPages = ack.dismissed ?? 0;
      P.syncDismissedState(pageCtx());
      try { adoptPageState(await liveCommand({ op: "read_pages" })); } catch {}
    }
  } catch (e) { out.textContent = e.message; }
  finally { delete btn.dataset.busy; btn.disabled = !link().ready; }
};
document.querySelector("#pages-conflict-keep").onclick = () => { state.conflict.pages = false; P.renderPageManagerChrome(pageCtx()); };
document.querySelector("#pages-conflict-load").onclick = () => {
  if (state.auth.pages) {
    state.draft.pages = clone(state.auth.pages);
    state.conflict.pages = false;
  }
  P.renderPageDraft(pageCtx());
};
document.querySelector("#page-apply").onclick = async ev => {
  const btn = ev.currentTarget;
  const errors = P.validatePagesDraft(state.draft.pages, state.liveSmartPages || state.fixturePages);
  if (errors.length) { document.querySelector("#page-save-state").textContent = errors[0]; return; }
  const d = state.draft.pages, a = state.auth.pages || P.defaultPagesDraft(state.supportsV4Firmware, state.supportsV5Firmware);
  const steps = [];
  const payload = P.pageLayoutCommand(d, state.auth.pages, state.liveSmartPages, state.supportsV5Firmware);
  if (payload) {
    steps.push({ label: "Pages & targets", payload, onSuccess: ack => adoptPageState(ack) });
  }
  if (!state.auth.pages || d.rotationOn !== a.rotationOn || d.seconds !== a.seconds || (state.liveSmartPages && d.smart !== a.smart)) {
    const payload = { op: "rotation", on: d.rotationOn, seconds: d.seconds };
    if (state.liveSmartPages) payload.smart = d.smart;
    steps.push({ label: "Rotation mode", payload, onSuccess: ack => adoptPageState(ack) });
  }
  const cd = state.draft.display, ca = state.auth.display;
  if (ca && (cd.style !== ca.style || cd.format24 !== ca.format24 || cd.fields !== ca.fields || cd.row !== ca.row)) {
    steps.push({
      label: "Clock appearance",
      payload: { op: "clock", style: cd.style, fields: cd.fields, row: cd.row, battery: cd.battery, format24: cd.format24 },
      onSuccess: ack => adoptPageState(ack),
    });
  }
  if (!steps.length) return;
  btn.disabled = true;
  try {
    await runBatchCommands(steps, document.querySelector("#page-save-state"), document.querySelector("#page-op-results"), "pages");
  } finally {
    P.renderPageDraft(pageCtx());
  }
};

// Snooze (Overview + Notifications)
async function handleSnooze(outNode) {
  outNode.textContent = "Sending snooze…";
  try {
    const ack = await liveCommand({ op: "snooze" });
    outNode.textContent = ack.status === "applied" ? "Advisory snoozed for 30 minutes." : "Rejected by device.";
  } catch (e) { outNode.textContent = e.message; }
}
document.querySelector("#overview-snooze").onclick = () => handleSnooze(document.querySelector("#explanation"));
document.querySelector("#live-snooze").onclick = () => handleSnooze(document.querySelector("#snooze-result"));

// Lighting
document.querySelector("#lighting-read").onclick = async () => {
  const fb = document.querySelector("#lighting-feedback");
  fb.textContent = "Refreshing…";
  try { adoptLighting(await liveCommand({ op: "read_lighting" })); fb.textContent = "Refreshed from device."; }
  catch (e) { fb.textContent = e.message; }
};
document.querySelectorAll(".swatch").forEach(btn => {
  btn.onclick = () => { state.draft.lighting.color = btn.dataset.rgb; renderLightingForm(); };
});
["mode", "scale", "brightness", "manual_brightness", "color"].forEach(k => {
  const id = k === "manual_brightness" ? "lighting-manual-brightness" : `lighting-${k}`;
  document.querySelector(`#${id}`).addEventListener("input", ev => {
    state.draft.lighting[k] = k === "color" ? ev.target.value : Number(ev.target.value);
    renderLightingForm();
  });
});
document.querySelector("#lighting-discard").onclick = () => {
  if (!state.auth.lighting) return;
  state.draft.lighting = clone(state.auth.lighting);
  state.conflict.lighting = false;
  renderLightingForm();
};
document.querySelector("#lighting-conflict-keep").onclick = () => { state.conflict.lighting = false; renderLightingForm(); };
document.querySelector("#lighting-conflict-load").onclick = () => {
  if (state.auth.lighting) state.draft.lighting = clone(state.auth.lighting);
  state.conflict.lighting = false;
  renderLightingForm();
};
document.querySelector("#lighting-form").onsubmit = async ev => {
  ev.preventDefault();
  const l = state.draft.lighting;
  const payload = { op: "lighting", mode: l.mode, scale: l.scale, brightness: l.brightness,
    manual_brightness: l.manual_brightness, color: l.color.slice(1) };
  if (state.regionalPm && l.regional !== state.auth.lighting.regional) payload.regional = l.regional;
  await runBatchCommands([{
    label: "RGB status light",
    payload,
    onSuccess: ack => adoptLighting(ack),
  }], document.querySelector("#lighting-feedback"));
  renderLightingForm();
};
document.querySelectorAll("[data-regional-link]").forEach(input => {
  input.onchange = () => {
    const l = state.draft.lighting;
    const bit = Number(input.dataset.regionalLink);
    l.regional = input.checked ? l.regional | bit : l.regional & ~bit;
    renderLightingForm();
  };
});

S.wireControls({ state, defaultSettingsDraft, renderSettingsForm, adoptSettings, clone, liveCommand, runBatchCommands, adoptPageState, adoptAppearance });

// Notifications composer
const notifyCtrl = window.Cgdn1Notifications?.init({
  state, liveCommand, getProductivity: () => productivityCtrl, getSnapshot: () => state.lastOverview,
}) || null;

// History, Navigation, Theme & Polling
V.bindRoomReports();
window.Cgdn1History?.bind();
const metricEl = document.querySelector("#history-metric");
metricEl.addEventListener("change", () => V.refreshHistory(metricEl, state.draft.settings));
V.refreshHistory(metricEl, state.draft.settings);
setInterval(() => { if (!document.querySelector("#overview").hidden) V.refreshHistory(metricEl, state.draft.settings); }, 60000);

function ensureSectionLoaded(hash) {
  if (!link().ready) return;
  if (hash === "#settings" && state.supportsV4Firmware && !state.settingsLoaded) {
    liveCommand({ op: "read_settings" }).then(adoptSettings).catch(() => {});
  } else if (hash === "#lighting" && state.liveSmartPages && !state.lightingLoaded) {
    liveCommand({ op: "read_lighting" }).then(adoptLighting).catch(() => {});
  } else if ((hash === "#display" || hash === "#pages") && state.supportsSmartFirmware && !state.livePages) {
    liveCommand({ op: "read_pages" }).then(adoptPageState).catch(() => {});
  }
  if ((hash === "#display" || hash === "#settings") && state.supportsV51Firmware && !state.appearanceLoaded) {
    liveCommand({ op: "read_appearance" }).then(adoptAppearance).catch(() => {});
  }
}

let appearanceCtrl = window.Cgdn1Appearance?.wireDashboard(state, { renderSettingsForm, renderDisplayView }) || null;
function adoptAppearance(ack, confirmed = false) {
  if (ack?.status !== "applied" || !window.Cgdn1Appearance) return;
  const clean = window.Cgdn1Appearance.sanitizeAppearance(ack);
  const wasDirty = window.Cgdn1Appearance.countChanges(state.draft.appearance, state.auth.appearance) > 0;
  state.auth.appearance = clone(clean);
  state.appearanceLoaded = true;
  if (!wasDirty) {
    state.draft.appearance = clone(clean);
    appearanceCtrl?.writeFormFromDraft(state.draft.appearance);
  }
  if (typeof ack.shift_on === "boolean" && [1, 2].includes(ack.shift_dist)) {
    state.protectionReadback = { shift_on: ack.shift_on, shift_dist: ack.shift_dist };
    if (state.auth.settings) S.mergeReadback(state, state.protectionReadback, confirmed);
  }
  const offEl = document.querySelector("#shift-live-offset");
  if (offEl && typeof ack.shift_x === "number" && typeof ack.shift_y === "number") {
    offEl.textContent = `Live offset: (${ack.shift_x >= 0 ? "+" : ""}${ack.shift_x}, ${ack.shift_y >= 0 ? "+" : ""}${ack.shift_y})`;
  }
  appearanceCtrl?.renderPreview();
  if (state.settingsLoaded) renderSettingsForm();
  renderDisplayView();
}
S.wire(state, renderSettingsForm, liveCommand, adoptAppearance);
productivityCtrl = window.Cgdn1Productivity?.init({ liveCommand, onScheduleChange: () => notifyCtrl?.updateCapabilities() });
const showDisclosure = S.wireDisclosure();
const shell = H.init({ state, liveCommand, adoptLighting, brightness: state.brightness, productivity: () => productivityCtrl });
function navigate() {
  const { active } = shell.navigate(location.hash);
  showDisclosure(active);
  ensureSectionLoaded(active);
  if (active === "#insights") window.Cgdn1Insights?.refreshIntel?.(state, true);
  if (active === "#productivity") productivityCtrl?.refresh();
  if (active === "#history") window.Cgdn1History?.refresh();
}
addEventListener("hashchange", navigate);
navigate();

const theme = document.querySelector("#theme");
let storedTheme = null;
try { storedTheme = localStorage.getItem("dashboard-theme"); } catch { /* storage unavailable */ }
theme.value = ["light", "dark", "system"].includes(storedTheme) ? storedTheme : "dark";
document.body.dataset.theme = theme.value;
theme.addEventListener("change", () => {
  document.body.dataset.theme = theme.value;
  localStorage.setItem("dashboard-theme", theme.value);
});

async function refresh() {
  let snapshot = null;
  try {
    const response = await fetch("/api/v1/overview", { cache: "no-store", signal: AbortSignal.timeout(5000) });
    if (response.ok) snapshot = await response.json();
  } catch { /* unreachable */ }
  try {
    render(snapshot && typeof snapshot === "object" ? snapshot : null);
    await window.Cgdn1Insights?.refreshIntel?.(state, false);
  } catch (error) {
    console.error("Dashboard refresh failed", error);
  } finally {
    setTimeout(refresh, 15000);
  }
}

for (const [sel, key] of [["#display-edit-cards", "display"], ["#page-manager", "pages"], ["#settings-form", "settings"]]) {
  const el = document.querySelector(sel);
  if (el) el.addEventListener("input", () => { state.lastResultMsg[key] = ""; }, true);
}
document.querySelector("#display-discard").addEventListener("click", () => { state.lastResultMsg.display = ""; renderDisplayView(); });
document.querySelector("#page-discard").addEventListener("click", () => { state.lastResultMsg.pages = ""; P.renderPageDraft(pageCtx()); });
document.querySelector("#settings-discard").addEventListener("click", () => { state.lastResultMsg.settings = ""; renderSettingsForm(); });

let redirectingToLogin = false;
function returnToLogin() {
  if (redirectingToLogin) return;
  redirectingToLogin = true;
  state.csrf = null;
  if (typeof globalThis.location?.replace === "function") globalThis.location.replace("/");
}
if (typeof globalThis.fetch === "function") {
  const rawFetch = globalThis.fetch.bind(globalThis);
  globalThis.fetch = async (input, init) => {
    const res = await rawFetch(input, init);
    const u = typeof input === "string" ? input : input?.url || "";
    if (res?.status === 401 && u.includes("/api/") && !u.endsWith("/api/v1/auth/login")) returnToLogin();
    return res;
  };
}
(async () => {
  const btn = document.querySelector("#auth-logout");
  if (!btn || typeof globalThis.fetch !== "function") return;
  try {
    const res = await fetch("/api/v1/auth/session", { cache: "no-store" });
    if (res.ok && (await res.json())?.authenticated === true) {
      btn.hidden = false;
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        try { await fetch("/api/v1/auth/logout", { method: "POST", credentials: "same-origin" }); } catch {}
        returnToLogin();
      });
    }
  } catch {}
})();

P.bindPresetTransfer();
P.renderPageDraft(pageCtx());
renderDisplayView();
notifyCtrl?.render();
refresh();
