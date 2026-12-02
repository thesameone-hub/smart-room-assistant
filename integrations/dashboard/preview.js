"use strict";

/* Smart Room Assistant Dashboard Core (V0.4.7) — State model, controls & view wiring. */

const V = window.Cgdn1Views;
const P = window.Cgdn1Pages;

const defaultDisplayDraft = () => ({
  style: 0, fields: 31, row: 0, battery: 0, format24: false,
  rotationOn: false, smart: false, seconds: 60, shift: 20, dim: 25, night: false,
});
const defaultSettingsDraft = () => ({
  protect_mode: 0, dim_after: 2, sleep_after: 15, touch_wake: true,
  night_start: 22, night_end: 7, pm25_thresh: 25, co2_thresh: 1000,
  notify_on: true, notify_adv: true, notify_wake: true, notify_quiet: true,
  notify_led: true, notify_ttl: 20, shift: 20, dim: 25, night: false,
});
const defaultLightingDraft = () => ({
  mode: 0, scale: 3, brightness: 80, manual_brightness: 50, color: "#34a853",
});

const state = {
  liveControls: false,
  livePages: false,
  liveSmartPages: false,
  supportsV4Firmware: false,
  supportsSmartFirmware: false,
  fixturePages: false,
  checkedGateway: false,
  gatewayFirmware: null,
  gatewayRetryAt: 0,
  lastOverview: null,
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
  noticeGeneration: 0,
  pendingImport: null,
  expandedPages: new Set(),
  auth: { pages: null, display: null, settings: null, lighting: null },
  draft: {
    pages: P.defaultPagesDraft(false),
    display: defaultDisplayDraft(),
    settings: defaultSettingsDraft(),
    lighting: defaultLightingDraft(),
  },
  conflict: { pages: false, display: false, settings: false, lighting: false },
  lastResultMsg: { pages: "", display: "", settings: "", lighting: "" },
};

const clone = obj => JSON.parse(JSON.stringify(obj));
const eqJson = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const isPagesDirty = () => (state.auth.pages ? !eqJson(state.draft.pages, state.auth.pages) : true);
const isDisplayDirty = () => (state.auth.display ? !eqJson(state.draft.display, state.auth.display) : false);
const isSettingsDirty = () => (state.auth.settings ? !eqJson(state.draft.settings, state.auth.settings) : false);
const isLightingDirty = () => (state.auth.lighting ? !eqJson(state.draft.lighting, state.auth.lighting) : false);

function liveSensorReading(idx) {
  if (state.measurements[idx] != null) return state.measurements[idx];
  const d = state.lastOverview?.indoor?.data;
  return d ? ([d.pm1, d.pm25, d.pm10, d.co2, d.temp, d.rh][idx] ?? null) : null;
}

// ============================================================================
// Serialized Command Transport (>= 2.3s spacing, never auto-retry ambiguous)
// ============================================================================
let commandChain = Promise.resolve();
let nextCommandAt = 0;

function liveCommand(fields) {
  const run = async () => {
    const wait = nextCommandAt - Date.now();
    if (wait > 0) await new Promise(resolve => setTimeout(resolve, wait));
    try {
      const session = await fetch("/api/v1/control/session", { cache: "no-store", signal: AbortSignal.timeout(4000) });
      if (!session.ok) throw new Error("Gateway unavailable");
      const { csrf } = await session.json();
      const response = await fetch("/api/v1/control/set", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...fields, csrf }),
        signal: AbortSignal.timeout(7000),
      });
      if (!response.ok) {
        if (response.status === 429) throw new Error("Gateway rate limited");
        if ([400, 403, 405, 413, 415].includes(response.status)) throw new Error("Gateway rejected request");
        throw new Error("Unconfirmed");
      }
      return await response.json();
    } finally {
      nextCommandAt = Date.now() + 2300;
    }
  };
  const task = commandChain.then(run, run);
  commandChain = task.catch(() => {});
  return task;
}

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
        step.onSuccess?.(ack);
      } else {
        fail++;
        li.textContent = `${step.label}: ${ack.status === "blocked" ? "Rejected by device" : "Busy / replayed"} (not retried automatically)`;
      }
    } catch (err) {
      fail++;
      li.textContent = `${step.label}: ${err.message === "Unconfirmed" ? "Unconfirmed (check device before resending)" : err.message}`;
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
  const order = [...ack.order].map(c => Number.parseInt(c, 16));
  const base = P.defaultPagesDraft(ack.order.length === 14);
  return {
    ...base,
    ...(smart || {}),
    order: [...order.filter(p => p !== P.SYSTEM_PAGE), P.SYSTEM_PAGE],
    visible: ack.visible | (1 << P.SYSTEM_PAGE),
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

function adoptPageState(ack) {
  if (!ack || ack.status !== "applied" || !/^(?:[0-9]{10}|[0-9a-d]{14})$/.test(ack.order ?? "")) return;
  state.livePages = true;
  const smart = state.supportsSmartFirmware ? P.decodeSensors(ack.sensors) : null;
  state.liveSmartPages = smart !== null;
  state.supportsV4Firmware = ack.order.length === 14;
  if (smart) observeFlash(ack);
  state.devicePage = ack.page ?? 0;
  state.deviceVisiblePages = ack.visible;
  state.effectivePages = ack.effective ?? ack.visible;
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
    const setsDirty = isSettingsDirty();
    state.auth.settings.shift = nextAuthDisplay.shift;
    state.auth.settings.dim = nextAuthDisplay.dim;
    state.auth.settings.night = nextAuthDisplay.night;
    if (!setsDirty) {
      state.draft.settings.shift = nextAuthDisplay.shift;
      state.draft.settings.dim = nextAuthDisplay.dim;
      state.draft.settings.night = nextAuthDisplay.night;
    }
  }

  if (state.previewedPage < 0 || state.previewedPage >= nextAuthPages.order.length) state.previewedPage = state.devicePage;
  document.querySelector("#page-apply").hidden = false;
  document.querySelector("#page-read").hidden = !smart;
  document.querySelector("#rotation-mode option[value='smart']").hidden = !smart;
  document.querySelector("#pm-rotation-mode option[value='smart']").hidden = !smart;
  const fwNote = document.querySelector("#page-firmware-note");
  fwNote.hidden = state.supportsV4Firmware;
  if (!state.supportsV4Firmware) fwNote.textContent = "Running firmware supports core pages (0–9). Infrastructure OLED pages (10–13) activate on V0.4.0.";

  P.renderPageDraft(pageCtx());
  renderDisplayView();
  if (state.settingsLoaded) renderSettingsForm();
}

function adoptSettings(ack) {
  if (!ack || ack.status !== "applied") return;
  state.settingsLoaded = true;
  const d = state.auth.display || state.draft.display;
  const nextAuth = {
    protect_mode: ack.protect_mode ?? 0, dim_after: ack.dim_after ?? 2, sleep_after: ack.sleep_after ?? 15,
    touch_wake: Boolean(ack.touch_wake), night_start: ack.night_start ?? 22, night_end: ack.night_end ?? 7,
    pm25_thresh: ack.pm25_thresh ?? 25, co2_thresh: ack.co2_thresh ?? 1000,
    notify_on: Boolean(ack.notify_on), notify_adv: Boolean(ack.notify_adv), notify_wake: Boolean(ack.notify_wake),
    notify_quiet: Boolean(ack.notify_quiet), notify_led: Boolean(ack.notify_led), notify_ttl: ack.notify_ttl ?? 20,
    shift: d.shift ?? 20, dim: d.dim ?? 25, night: Boolean(d.night),
  };
  if (state.auth.settings === null || !isSettingsDirty()) {
    state.auth.settings = clone(nextAuth);
    state.draft.settings = clone(nextAuth);
    state.conflict.settings = false;
  } else if (!eqJson(state.auth.settings, nextAuth)) {
    state.auth.settings = clone(nextAuth);
    state.conflict.settings = true;
  }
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
  try {
    const r = await fetch("/api/v1/control/state", { cache: "no-store", signal: AbortSignal.timeout(4000) });
    if (!r.ok) return;
    const ack = await r.json();
    if (firmware !== state.gatewayFirmware) return;
    state.liveControls = true;
    state.livePages = false;
    if (supportsSmart) {
      const read = await liveCommand({ op: "read_pages" });
      if (firmware !== state.gatewayFirmware) return;
      adoptPageState(read);
    } else {
      adoptPageState(ack);
    }
    if (isV4) {
      try {
        const cfg = await liveCommand({ op: "read_settings" });
        if (firmware === state.gatewayFirmware) adoptSettings(cfg);
      } catch { /* retry on section open */ }
    }
    if (supportsSmart) {
      try {
        const led = await liveCommand({ op: "read_lighting" });
        if (firmware === state.gatewayFirmware && led?.status === "applied") adoptLighting(led);
      } catch { /* retry on section open */ }
    }
    document.querySelector("#notification-fixture button[type='submit']").textContent = "Send notification";
    document.querySelector("#notification-feedback").value = "";
  } catch { /* Retry on next overview poll */ }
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
    indoor: state.lastOverview?.indoor?.data,
    weather: state.lastOverview?.weather?.data,
    aqi: state.lastOverview?.aqi?.data,
    forecast: state.lastOverview?.forecast?.data,
    recommendation: state.lastOverview?.recommendation,
    transmission: state.lastOverview?.transmission?.data,
    nas: state.lastOverview?.nas?.data,
    backup: state.lastOverview?.backup?.data,
    network: state.lastOverview?.network?.data,
    routers: state.lastOverview?.routers?.data,
    sensorLayouts: state.draft.pages.sensors.map(s => s.layout),
    sensorTargets: state.draft.pages.sensors.map(s => s.target),
    sensorValues: P.SENSOR_META.map((_, idx) => liveSensorReading(idx)),
    dotIndex: Math.max(0, dotOrder.indexOf(pageForDot)),
    dotTotal: dotOrder.length || 1,
  };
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
    showBtn.disabled = !state.liveControls || !onDeviceVisible;
    showBtn.title = !state.liveControls ? "Device offline or fixture mode" : !onDeviceVisible ? "Apply visibility first before showing on device" : "Show temporarily (30 s) on physical OLED";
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
    outNode.textContent = ack.status === "applied" ? `Device is now showing ${P.PAGE_NAMES[ack.page]}.` : "Device could not show this page.";
  } catch (e) { outNode.textContent = e.message; }
}

function pageCtx() {
  return {
    draft: state.draft,
    auth: state.auth,
    conflict: state.conflict,
    expandedPages: state.expandedPages,
    fixturePages: state.fixturePages,
    liveSmartPages: state.liveSmartPages,
    livePages: state.livePages,
    liveControls: state.liveControls,
    supportsV4Firmware: state.supportsV4Firmware,
    devicePage: state.devicePage,
    deviceVisiblePages: state.deviceVisiblePages,
    effectivePages: state.effectivePages,
    deviceReasons: state.deviceReasons,
    lastStagedPreset: state.lastStagedPreset,
    previewedPage: state.previewedPage,
    lastResultMsg: state.lastResultMsg,
    isPagesDirty,
    liveSensorReading,
    updatePagesOledPreview,
    renderDisplayView,
    showPageOnDevice,
  };
}

function renderDisplayView() {
  const ready = state.liveControls && state.lastOverview?.status?.data?.state === "online";
  const statusEl = document.querySelector("#display-status-summary");
  const powerBadge = document.querySelector("#display-power-badge");
  if (!state.lastOverview || !state.liveControls) {
    powerBadge.textContent = "Offline / Unknown"; powerBadge.dataset.tone = "";
    statusEl.textContent = "Connect to the local network and device to view live OLED state.";
  } else if (!ready) {
    powerBadge.textContent = "Device offline"; powerBadge.dataset.tone = "danger";
    statusEl.textContent = "CGDN1 is offline. Display commands are disabled until it reconnects.";
  } else if (state.draft.display.night) {
    powerBadge.textContent = "Night mode active"; powerBadge.dataset.tone = "warn";
    statusEl.textContent = "OLED may be sleeping or dimmed for quiet hours until Night mode turns off or schedule ends.";
  } else {
    powerBadge.textContent = "Online"; powerBadge.dataset.tone = "ok";
    statusEl.textContent = `Showing ${P.PAGE_NAMES[state.devicePage]}. Active dim/sleep state is managed on-device (first touch wakes sleeping panel).`;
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
  document.querySelector("#brightness-control button").disabled = !ready;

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
  document.querySelector("#rotation-mode").value = d.rotationOn ? (d.smart ? "smart" : "standard") : "off";
  document.querySelector("#rotation-seconds").value = String(d.seconds);
  document.querySelector("#rotation-seconds").disabled = !d.rotationOn;
  document.querySelector("#protection-shift").value = String(d.shift);
  document.querySelector("#protection-dim").value = String(d.dim);
  document.querySelector("#night-enabled").checked = d.night;

  const dirty = isDisplayDirty();
  document.querySelector("#display-action-bar").hidden = !state.livePages;
  document.querySelector("#display-conflict").hidden = !state.conflict.display;
  const pill = document.querySelector("#display-save-pill");
  pill.textContent = dirty ? "Unsaved changes" : "Synced";
  pill.dataset.tone = dirty ? "warn" : "ok";
  document.querySelector("#display-save-state").textContent = state.lastResultMsg.display ||
    (dirty ? "Preview updated above. Apply to update the CGDN1." : (P.STORAGE_TEXT[state.auth.pages?.storage] || "Matches device"));
  document.querySelector("#display-discard").disabled = !dirty;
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
  const online = state.liveControls && state.lastOverview?.status?.data?.state === "online";
  document.querySelector("#settings-offline-note").hidden = !state.settingsLoaded || online;
  document.querySelector("#settings-conflict").hidden = !state.conflict.settings;

  const s = state.draft.settings;
  document.querySelector("#set-pm25-thresh").value = String(s.pm25_thresh);
  document.querySelector("#set-co2-thresh").value = String(s.co2_thresh);
  document.querySelector("#set-protect-mode").value = String(s.protect_mode);
  document.querySelector("#set-dim-after").value = String(s.dim_after);
  document.querySelector("#set-sleep-after").value = String(s.sleep_after);
  document.querySelector("#set-shift-sec").value = String(s.shift);
  document.querySelector("#set-dim-pct").value = String(s.dim);
  document.querySelector("#set-touch-wake").checked = s.touch_wake;
  document.querySelector("#set-night-start").value = String(s.night_start);
  document.querySelector("#set-night-end").value = String(s.night_end);
  document.querySelector("#set-night-active").checked = s.night;
  document.querySelector("#set-notify-on").checked = s.notify_on;
  document.querySelector("#set-notify-adv").checked = s.notify_adv;
  document.querySelector("#set-notify-wake").checked = s.notify_wake;
  document.querySelector("#set-notify-quiet").checked = s.notify_quiet;
  document.querySelector("#set-notify-led").checked = s.notify_led;
  document.querySelector("#set-notify-ttl").value = String(s.notify_ttl);

  document.querySelector("#dim-after-label").textContent = s.dim_after === 0 ? "Never (disabled)" : `${s.dim_after} min`;
  document.querySelector("#sleep-after-label").textContent = s.sleep_after === 0 ? "Never (disabled)" : `${s.sleep_after} min`;
  document.querySelector("#notify-ttl-summary").textContent = `${s.notify_ttl} seconds`;
  const hrs = (s.night_end - s.night_start + 24) % 24 || 24;
  document.querySelector("#night-window-summary").textContent =
    `${String(s.night_start).padStart(2, "0")}:00 → ${String(s.night_end).padStart(2, "0")}:00 (${hrs} hours)`;

  const dirty = isSettingsDirty();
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
  const online = state.liveControls && state.lastOverview?.status?.data?.state === "online";
  const l = state.draft.lighting;
  document.querySelector("#lighting-mode").value = String(l.mode);
  document.querySelector("#lighting-scale").value = String(l.scale);
  document.querySelector("#lighting-brightness").value = String(l.brightness);
  document.querySelector("#lighting-manual-brightness").value = String(l.manual_brightness);
  document.querySelector("#lighting-color").value = l.color;
  document.querySelector("#lighting-conflict").hidden = !state.conflict.lighting;

  const dirty = isLightingDirty();
  const pill = document.querySelector("#lighting-draft-pill");
  pill.textContent = dirty ? "Unsaved changes" : "Synced";
  pill.dataset.tone = dirty ? "warn" : "ok";
  document.querySelector("#lighting-discard").disabled = !dirty;
  document.querySelector("#lighting-apply").disabled = !online || !dirty;
}

// ============================================================================
// Main Overview Snapshot Render
// ============================================================================
function render(snapshot) {
  state.lastOverview = snapshot;
  const nowSec = snapshot?.generated_at;
  const status = snapshot?.status?.data;
  const indoor = snapshot?.indoor?.data;
  const weather = snapshot?.weather?.data;
  const aqi = snapshot?.aqi?.data;
  const rec = snapshot?.recommendation;
  const severity = rec?.severity;

  if (snapshot?.fixture && !state.fixturePages) {
    state.fixturePages = true;
    state.supportsV4Firmware = true;
    state.draft.pages = P.defaultPagesDraft(true);
    state.auth.pages = clone(state.draft.pages);
    state.auth.display = clone(state.draft.display);
    P.renderPageDraft(pageCtx());
  }
  if (snapshot && !snapshot.fixture && snapshot.control_available !== false && (!state.checkedGateway || state.gatewayFirmware !== status?.fw ||
      (!state.livePages && status?.state === "online" && Date.now() >= state.gatewayRetryAt))) {
    if (state.gatewayFirmware !== status?.fw) {
      state.livePages = false;
      state.liveSmartPages = false;
    }
    state.checkedGateway = true;
    state.gatewayRetryAt = Date.now() + 15000;
    state.gatewayFirmware = status?.fw;
    const version = (state.gatewayFirmware ?? "").split(".").map(Number);
    state.supportsSmartFirmware = version[0] > 0 || version[1] > 3 || (version[1] === 3 && version[2] >= 7);
    state.supportsV4Firmware = version[0] > 0 || version[1] >= 4;
    discoverGateway(state.supportsSmartFirmware, state.supportsV4Firmware, state.gatewayFirmware).then(() => {
      if (state.gatewayFirmware === status?.fw) render(snapshot);
    });
  }

  const ready = state.liveControls && status?.state === "online";
  document.querySelector("#page-manager").hidden = !(snapshot?.fixture || (ready && state.livePages));
  document.querySelector("#page-manager-wait").hidden = !document.querySelector("#page-manager").hidden;
  document.querySelector("#notification-fixture").hidden = !(snapshot?.fixture || ready);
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
  document.querySelector("#connection").textContent = !snapshot ? "Dashboard unavailable"
    : !snapshot.broker_connected ? "Broker disconnected"
    : status?.state === "online" ? `Device online (${status.fw})`
    : status?.state === "offline" ? "Device offline" : "Waiting for device status";

  const headings = { WAIT: "Waiting for sensor data", OK: "Air quality comfortable",
    MOD: "Air quality notice", HIGH: "Air quality advisory", ALERT: "Air quality alert" };
  const recHeadline = rec?.action || headings[severity] || "Room advice unavailable";
  document.querySelector("#recommendation").textContent = recHeadline;
  document.querySelector(".recommendation").dataset.level = severity ?? "WAIT";
  const ovPill = document.querySelector("#overview-sev-pill");
  ovPill.textContent = severity ?? "WAIT";
  ovPill.dataset.tone = severity === "OK" ? "ok" : ["MOD", "HIGH"].includes(severity) ? "warn" : severity === "ALERT" ? "danger" : "";

  let expl = rec?.reason || (severity ? "Device advisory active. Snooze or inspect details on the device." : "Advice requires current indoor telemetry and an online device.");
  if (rec?.snoozed) expl += " · Snoozed (30m)";
  if (snapshot?.indoor?.sample_at) expl += ` · Updated ${V.formatRelativeAge(snapshot.indoor.sample_at, nowSec)}`;
  document.querySelector("#explanation").textContent = expl;
  document.querySelector("#overview-snooze").hidden = !(ready && severity && severity !== "WAIT" && severity !== "OK" && !rec?.snoozed);

  const nCard = document.querySelector("#notify-advisor-card");
  nCard.dataset.level = severity ?? "WAIT";
  const nPill = document.querySelector("#notify-adv-pill");
  nPill.textContent = severity ?? "WAIT";
  nPill.dataset.tone = ovPill.dataset.tone;
  document.querySelector("#notify-adv-heading").textContent = recHeadline;
  document.querySelector("#notify-adv-detail").textContent = expl;
  document.querySelector("#live-snooze").disabled = !ready || Boolean(rec?.snoozed);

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

  V.renderWeather(snapshot);
  V.renderTransmission(snapshot?.transmission, nowSec);
  V.renderNas(snapshot?.nas, nowSec);
  V.renderBackup(snapshot?.backup, nowSec);
  V.renderNetwork(snapshot?.network, snapshot?.routers, nowSec, snapshot?.router_labels);
  V.renderInfraSummary(snapshot);

  const feedSummary = ["indoor", "weather", "aqi", "forecast", "transmission", "nas", "backup", "network", "routers"]
    .map(k => `${k}:${snapshot?.[k]?.state ?? "missing"}`).join(" · ");
  document.querySelector("#system-summary").textContent = snapshot?.fixture ? "Fixture diagnostics" : `Feeds: ${feedSummary}`;
  V.renderReadings("diagnostics", [
    ["Firmware", status?.fw],
    ["Broker", snapshot?.broker_connected ? "Connected" : "Disconnected"],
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

  renderDisplayView();
  if (state.settingsLoaded) renderSettingsForm();
  if (state.lightingLoaded) renderLightingForm();
  updatePagesOledPreview(state.previewedPage);
}

// Export / Import & Browser-Local Profiles (delegated to dashboard-views.js)
function applyImportedDraft(cfg) {
  state.draft.pages = clone(cfg.pages);
  state.draft.display = clone(cfg.display);
  state.draft.settings = clone(cfg.settings);
  if (cfg.lighting) state.draft.lighting = clone(cfg.lighting);
  P.renderPageDraft(pageCtx());
  renderDisplayView();
  if (state.settingsLoaded) renderSettingsForm();
  if (state.lightingLoaded) renderLightingForm();
}
V.wireConfigAndProfiles({
  draft: state.draft,
  getFw: () => state.gatewayFirmware,
  isV4: () => state.supportsV4Firmware,
  isSmart: () => state.liveSmartPages || state.fixturePages,
  applyImportedDraft,
});

// ============================================================================
// Event Wiring
// ============================================================================
document.querySelector("#live-brightness").oninput = ev => {
  document.querySelector("#live-brightness-val").textContent = ev.target.value;
};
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
  const out = document.querySelector("#display-control-result");
  out.textContent = "Sending brightness…";
  try {
    const ack = await liveCommand({ op: "brightness", value: Number(document.querySelector("#live-brightness").value) });
    out.textContent = `Device brightness is ${ack.value} (${ack.status}).`;
  } catch (e) { out.textContent = e.message; }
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
document.querySelector("#rotation-mode").onchange = ev => {
  const v = ev.target.value;
  state.draft.display.rotationOn = v !== "off";
  state.draft.display.smart = v === "smart";
  state.draft.pages.rotationOn = v !== "off";
  state.draft.pages.smart = v === "smart";
  renderDisplayView();
  P.renderPageManagerChrome(pageCtx());
};
document.querySelector("#rotation-seconds").oninput = ev => {
  const val = Number(ev.target.value);
  if (Number.isFinite(val)) { state.draft.display.seconds = val; state.draft.pages.seconds = val; }
  renderDisplayView();
};
document.querySelector("#protection-shift").oninput = ev => { state.draft.display.shift = Number(ev.target.value); renderDisplayView(); };
document.querySelector("#protection-dim").oninput = ev => { state.draft.display.dim = Number(ev.target.value); renderDisplayView(); };
document.querySelector("#night-enabled").onchange = ev => { state.draft.display.night = ev.target.checked; renderDisplayView(); };

document.querySelector("#display-discard").onclick = () => {
  if (!state.auth.display) return;
  state.draft.display = clone(state.auth.display);
  state.conflict.display = false;
  document.querySelector("#display-op-results").hidden = true;
  renderDisplayView();
};
document.querySelector("#display-refresh").onclick = async () => {
  document.querySelector("#display-save-state").textContent = "Refreshing…";
  try { adoptPageState(await liveCommand({ op: "read_pages" })); }
  catch (e) { document.querySelector("#display-save-state").textContent = e.message; }
};
document.querySelector("#display-conflict-keep").onclick = () => { state.conflict.display = false; renderDisplayView(); };
document.querySelector("#display-conflict-load").onclick = () => {
  if (state.auth.display) state.draft.display = clone(state.auth.display);
  state.conflict.display = false;
  renderDisplayView();
};
document.querySelector("#display-apply").onclick = async () => {
  if (!state.auth.display) return;
  const steps = [], d = state.draft.display, a = state.auth.display;
  if (d.style !== a.style || d.fields !== a.fields || d.row !== a.row || d.battery !== a.battery || d.format24 !== a.format24) {
    steps.push({
      label: "Clock appearance",
      payload: { op: "clock", style: d.style, fields: d.fields, row: d.row, battery: d.battery, format24: d.format24 },
      onSuccess: ack => adoptPageState(ack),
    });
  }
  if (d.rotationOn !== a.rotationOn || d.seconds !== a.seconds || (state.liveSmartPages && d.smart !== a.smart)) {
    const req = { op: "rotation", on: d.rotationOn, seconds: d.seconds };
    if (state.liveSmartPages) req.smart = d.smart;
    steps.push({ label: "Auto-rotation", payload: req, onSuccess: ack => adoptPageState(ack) });
  }
  if (d.shift !== a.shift || d.dim !== a.dim) {
    steps.push({ label: "OLED protection", payload: { op: "protection", shift: d.shift, dim: d.dim }, onSuccess: ack => adoptPageState(ack) });
  }
  if (d.night !== a.night) {
    steps.push({ label: "Night mode", payload: { op: "night", on: d.night }, onSuccess: ack => adoptPageState(ack) });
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
  const d = state.draft.pages, a = state.auth.pages || P.defaultPagesDraft(state.supportsV4Firmware);
  const steps = [];
  const layoutChanged = !state.auth.pages || d.order.join() !== a.order.join() || d.visible !== a.visible ||
    d.rotate !== a.rotate || d.home !== a.home || d.returnMinutes !== a.returnMinutes ||
    d.attention !== a.attention || d.assistant !== a.assistant || d.forecast !== a.forecast ||
    !eqJson(d.sensors, a.sensors) || !eqJson(d.infraModes, a.infraModes);
  if (layoutChanged) {
    const payload = {
      op: state.liveSmartPages ? "smart_pages" : "pages",
      order: d.order.map(p => p.toString(16)).join(""),
      visible: d.visible, rotate: d.rotate, home: d.home, return_minutes: d.returnMinutes,
    };
    if (state.liveSmartPages) payload.sensors = P.encodeSensors(d);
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
  await runBatchCommands([{
    label: "RGB status light",
    payload: { op: "lighting", mode: l.mode, scale: l.scale, brightness: l.brightness, manual_brightness: l.manual_brightness, color: l.color.slice(1) },
    onSuccess: ack => adoptLighting(ack),
  }], document.querySelector("#lighting-feedback"));
  renderLightingForm();
};

// Settings
[
  ["#set-pm25-thresh", "pm25_thresh", "number"], ["#set-co2-thresh", "co2_thresh", "number"],
  ["#set-protect-mode", "protect_mode", "number"], ["#set-dim-after", "dim_after", "number"],
  ["#set-sleep-after", "sleep_after", "number"], ["#set-shift-sec", "shift", "number"],
  ["#set-dim-pct", "dim", "number"], ["#set-touch-wake", "touch_wake", "bool"],
  ["#set-night-start", "night_start", "number"], ["#set-night-end", "night_end", "number"],
  ["#set-night-active", "night", "bool"], ["#set-notify-on", "notify_on", "bool"],
  ["#set-notify-adv", "notify_adv", "bool"], ["#set-notify-wake", "notify_wake", "bool"],
  ["#set-notify-quiet", "notify_quiet", "bool"], ["#set-notify-led", "notify_led", "bool"],
  ["#set-notify-ttl", "notify_ttl", "number"],
].forEach(([sel, key, kind]) => {
  const el = document.querySelector(sel);
  el.addEventListener(kind === "bool" || el.tagName === "SELECT" ? "change" : "input", () => {
    state.draft.settings[key] = kind === "bool" ? el.checked : Number(el.value);
    renderSettingsForm();
  });
});
document.querySelectorAll("[data-restore-group]").forEach(btn => {
  btn.onclick = () => {
    const defs = defaultSettingsDraft(), grp = btn.dataset.restoreGroup;
    const keys = grp === "assistant" ? ["pm25_thresh", "co2_thresh"]
      : grp === "oled" ? ["protect_mode", "dim_after", "sleep_after", "shift", "dim", "touch_wake"]
      : grp === "night" ? ["night_start", "night_end", "night"]
      : ["notify_on", "notify_adv", "notify_wake", "notify_quiet", "notify_led", "notify_ttl"];
    keys.forEach(k => { state.draft.settings[k] = defs[k]; });
    renderSettingsForm();
  };
});
document.querySelector("#settings-read").onclick = async () => {
  const fb = document.querySelector("#settings-feedback");
  fb.textContent = "Refreshing from device…";
  try { adoptSettings(await liveCommand({ op: "read_settings" })); fb.textContent = "Refreshed from device."; }
  catch (e) { fb.textContent = e.message; }
};
document.querySelector("#settings-discard").onclick = () => {
  if (!state.auth.settings) return;
  state.draft.settings = clone(state.auth.settings);
  state.conflict.settings = false;
  document.querySelector("#settings-op-results").hidden = true;
  renderSettingsForm();
};
document.querySelector("#settings-conflict-keep").onclick = () => { state.conflict.settings = false; renderSettingsForm(); };
document.querySelector("#settings-conflict-load").onclick = () => {
  if (state.auth.settings) state.draft.settings = clone(state.auth.settings);
  state.conflict.settings = false;
  renderSettingsForm();
};
document.querySelector("#settings-form").onsubmit = async ev => {
  ev.preventDefault();
  if (!state.auth.settings) return;
  const s = state.draft.settings, a = state.auth.settings, steps = [];
  const mainKeys = ["protect_mode", "dim_after", "sleep_after", "touch_wake", "night_start", "night_end",
    "pm25_thresh", "co2_thresh", "notify_on", "notify_adv", "notify_wake", "notify_quiet", "notify_led", "notify_ttl"];
  if (mainKeys.some(k => s[k] !== a[k])) {
    const payload = { op: "settings" };
    mainKeys.forEach(k => { payload[k] = s[k]; });
    steps.push({ label: "Device preferences", payload, onSuccess: ack => adoptSettings(ack) });
  }
  if (s.shift !== a.shift || s.dim !== a.dim) {
    steps.push({ label: "Pixel shift & dim %", payload: { op: "protection", shift: s.shift, dim: s.dim }, onSuccess: ack => adoptPageState(ack) });
  }
  if (s.night !== a.night) {
    steps.push({ label: "Night mode toggle", payload: { op: "night", on: s.night }, onSuccess: ack => adoptPageState(ack) });
  }
  if (!steps.length) return;
  await runBatchCommands(steps, document.querySelector("#settings-feedback"), document.querySelector("#settings-op-results"), "settings");
  renderSettingsForm();
};

// Notifications composer
const textBytes = new TextEncoder();
const messageEl = document.querySelector("#message");
const titleEl = document.querySelector("#message-title");
const notificationFixture = document.querySelector("#notification-fixture");

function previewNotification() {
  const sizes = [textBytes.encode(titleEl.value).length, textBytes.encode(messageEl.value).length];
  document.querySelector("#title-count").value = `${sizes[0]} / 48 bytes`;
  document.querySelector("#count").value = `${sizes[1]} / 180 bytes`;
  const controls = /[\u0000-\u001f\u007f-\u009f]/;
  const badTitle = sizes[0] > 48 || controls.test(titleEl.value);
  const badBody = sizes[1] > 180 || controls.test(messageEl.value);
  titleEl.setAttribute("aria-invalid", String(badTitle));
  messageEl.setAttribute("aria-invalid", String(badBody));
  notificationFixture.querySelector("button[type='submit']").disabled = badTitle || badBody || !messageEl.value.trim();
  document.querySelector("#message-validation").textContent = badTitle || badBody
    ? "Use single-line printable text within byte limits." : "Send messages to the OLED over the authenticated LAN gateway.";
  document.querySelector("#screen").textContent = [titleEl.value, messageEl.value].filter(Boolean).join("\n") || "Your message";
  const canvas = document.querySelector("#notify-oled-canvas");
  if (window.Cgdn1OledPreview && canvas) {
    window.Cgdn1OledPreview.renderNotification(canvas, {
      title: titleEl.value, body: messageEl.value, urgent: document.querySelector("#notification-urgent").checked,
    });
  }
}
titleEl.addEventListener("input", previewNotification);
messageEl.addEventListener("input", previewNotification);
document.querySelector("#notification-urgent").addEventListener("change", previewNotification);

async function followNotification(id, seconds, generation) {
  const outcome = document.querySelector("#notification-feedback"), end = Date.now() + (seconds + 36) * 1000;
  const visible = {
    displayed: "Device displayed the notification.", completed: "Display duration completed.",
    dismissed: "Device confirmed dismissal.", expired_before_display: "Expired before display.",
    cleared: "Device cleared the notification.", dropped: "Device dropped the notification.",
  };
  let displayed = false;
  while (generation === state.noticeGeneration && Date.now() < end) {
    await new Promise(resolve => setTimeout(resolve, 1500));
    if (generation !== state.noticeGeneration) return;
    try {
      const r = await fetch(`/api/v1/control/notification/${id}`, { cache: "no-store", signal: AbortSignal.timeout(3000) });
      if (!r.ok) continue;
      const msg = await r.json();
      if (msg.id !== id || !Object.hasOwn(visible, msg.response)) continue;
      outcome.value = visible[msg.response];
      if (msg.response !== "displayed") return;
      displayed = true;
    } catch { /* Resume bounded polling */ }
  }
  if (generation === state.noticeGeneration) outcome.value = displayed ? "Display confirmed. Completion unconfirmed." : "Display unconfirmed.";
}

notificationFixture.addEventListener("submit", async ev => {
  ev.preventDefault();
  const button = notificationFixture.querySelector("button[type='submit']");
  if (button.disabled) return;
  const feedback = document.querySelector("#notification-feedback"), generation = ++state.noticeGeneration;
  feedback.value = state.liveControls ? "Waiting for the device…" : "Validating fixture…";
  button.disabled = true;
  try {
    if (state.liveControls) {
      const ack = await liveCommand({
        op: "notify", title: titleEl.value, body: messageEl.value,
        duration: Number(document.querySelector("#notification-duration").value),
        wake: document.querySelector("#notification-wake").checked, urgent: document.querySelector("#notification-urgent").checked,
      });
      feedback.value = ack.status === "accepted" ? "Device queued the message. Display is unconfirmed." : `Device did not queue the message (${ack.status}).`;
      if (ack.status === "accepted" && /^[0-9a-f]{32}$/.test(ack.id)) followNotification(ack.id, ack.duration, generation);
      return;
    }
    const setup = await fetch("/api/v1/control/session", { cache: "no-store", signal: AbortSignal.timeout(4000) });
    if (!setup.ok) throw new Error("Fixture unavailable");
    const { csrf } = await setup.json();
    const response = await fetch("/api/v1/control/notification", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CGDN1-CSRF": csrf },
      signal: AbortSignal.timeout(4000),
      body: JSON.stringify({
        title: titleEl.value, body: messageEl.value, duration: Number(document.querySelector("#notification-duration").value),
        wake: document.querySelector("#notification-wake").checked, urgent: document.querySelector("#notification-urgent").checked,
      }),
    });
    if (response.status === 429) { feedback.value = "Fixture rate limit reached."; return; }
    const outcome = response.ok ? await response.json() : null;
    feedback.value = outcome?.fixture && outcome.status === "validated" ? "Fixture validated. No device message was sent." : "Fixture rejected the message.";
  } catch {
    feedback.value = state.liveControls ? "Device response unconfirmed." : "Fixture response unavailable.";
  } finally {
    previewNotification();
  }
});

// History, Navigation, Theme & Polling
const metricEl = document.querySelector("#history-metric");
metricEl.addEventListener("change", () => V.refreshHistory(metricEl, state.draft.settings));
V.refreshHistory(metricEl, state.draft.settings);
setInterval(() => { if (!document.querySelector("#overview").hidden) V.refreshHistory(metricEl, state.draft.settings); }, 60000);

const navLinks = new Map(Array.from(document.querySelectorAll("nav a")).map(link => [link.hash, link]));
function ensureSectionLoaded(hash) {
  const ready = state.liveControls && state.lastOverview?.status?.data?.state === "online";
  if (!ready) return;
  if (hash === "#settings" && state.supportsV4Firmware && !state.settingsLoaded) {
    liveCommand({ op: "read_settings" }).then(adoptSettings).catch(() => {});
  } else if (hash === "#lighting" && state.liveSmartPages && !state.lightingLoaded) {
    liveCommand({ op: "read_lighting" }).then(adoptLighting).catch(() => {});
  } else if ((hash === "#display" || hash === "#pages") && state.supportsSmartFirmware && !state.livePages) {
    liveCommand({ op: "read_pages" }).then(adoptPageState).catch(() => {});
  }
}
function navigate() {
  const active = navLinks.has(location.hash) ? location.hash : "#overview";
  for (const [hash, link] of navLinks) {
    document.querySelector(hash).hidden = hash !== active;
    if (hash === active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  document.querySelector("#page-title").textContent = navLinks.get(active).textContent.trim();
  ensureSectionLoaded(active);
}
addEventListener("hashchange", navigate);
navigate();

const theme = document.querySelector("#theme");
const storedTheme = localStorage.getItem("dashboard-theme");
if (["light", "dark", "system"].includes(storedTheme)) theme.value = storedTheme;
document.body.dataset.theme = theme.value;
theme.addEventListener("change", () => {
  document.body.dataset.theme = theme.value;
  localStorage.setItem("dashboard-theme", theme.value);
});

async function refresh() {
  try {
    const response = await fetch("/api/v1/overview", { cache: "no-store", signal: AbortSignal.timeout(5000) });
    if (!response.ok) throw new Error("Overview unavailable");
    render(await response.json());
  } catch {
    render(null);
  }
  setTimeout(refresh, 15000);
}

for (const [sel, key] of [["#display-edit-cards", "display"], ["#page-manager", "pages"], ["#settings-form", "settings"]]) {
  const el = document.querySelector(sel);
  if (el) el.addEventListener("input", () => { state.lastResultMsg[key] = ""; }, true);
}
document.querySelector("#display-discard").addEventListener("click", () => { state.lastResultMsg.display = ""; renderDisplayView(); });
document.querySelector("#page-discard").addEventListener("click", () => { state.lastResultMsg.pages = ""; P.renderPageDraft(pageCtx()); });
document.querySelector("#settings-discard").addEventListener("click", () => { state.lastResultMsg.settings = ""; renderSettingsForm(); });

P.renderPageDraft(pageCtx());
renderDisplayView();
previewNotification();
refresh();
