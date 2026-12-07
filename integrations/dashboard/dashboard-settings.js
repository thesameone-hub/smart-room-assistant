"use strict";

(() => {
  const presets = {
    visible: { protect_mode: 2, level: 3, dim_after: 5, dim: 35, sleep_after: 0, shift_on: true, shift_dist: 1, shift: 60, touch_wake: true },
    balanced: { protect_mode: 0, level: 3, dim_after: 2, dim: 25, sleep_after: 30, shift_on: true, shift_dist: 2, shift: 30, touch_wake: true },
    maximum: { protect_mode: 1, level: 2, dim_after: 1, dim: 15, sleep_after: 5, shift_on: true, shift_dist: 2, shift: 20, touch_wake: true },
  };
  const duration = (value, unit) => value === 0 ? "Never" : `${value} ${unit}`;
  const labels = {
    level: ["Active brightness", value => value == null ? "Awaiting readback" : `${value}/6`],
    dim_after: ["Dim after", value => duration(value, "min")],
    dim: ["Dim brightness", value => `${value}%`],
    sleep_after: ["Sleep after", value => duration(value, "min")],
    shift_on: ["Pixel shift", value => value ? "On" : "Off"],
    shift_dist: ["Shift distance", value => `${value} px`],
    shift: ["Shift interval", value => duration(value, "s")],
    touch_wake: ["Touch-to-wake", value => value ? "On" : "Off"],
  };

  function mergeReadback(state, updates, confirmed = false) {
    const old = state.auth.settings;
    const draft = state.draft.settings;
    if (!old) {
      state.auth.settings = { ...updates };
      state.draft.settings = { ...updates };
      return;
    }
    for (const [key, value] of Object.entries(updates)) {
      if (draft[key] === old[key]) draft[key] = value;
      else if (!confirmed && value !== old[key] && draft[key] !== value) state.conflict.settings = true;
      old[key] = value;
    }
  }

  // The device's configured level is the only truth. Telemetry and command replies
  // update it; the Display slider keeps a draft only while it differs.
  function createBrightness(state, send, changed) {
    let reported = null, draft = null, applying = null, note = "", router = null, confirmedAt = 0;
    const valid = value => Number.isInteger(value) && value >= 1 && value <= 6;
    const now = () => (router ? router.at + (Date.now() - router.seen) / 1000 : 0);
    function adopt(value, confirmed) {
      reported = value;
      if (draft === value) draft = null;
      if (state.auth.settings) mergeReadback(state, { level: value }, confirmed);
    }
    function observe(snapshot) {
      if (Number.isFinite(snapshot?.generated_at)) router = { at: snapshot.generated_at, seen: Date.now() };
      const record = snapshot?.indoor, level = record?.data?.lvl;
      // A sample taken before the last confirmed change must not undo it.
      if (valid(level) && !(record.sample_at <= confirmedAt)) adopt(level, false);
    }
    function confirm(fields, reply) {
      const level = reply?.display_level ?? (fields.op === "brightness" && reply?.status === "applied" ? reply.value : null);
      if (!valid(level)) return;
      confirmedAt = now();
      adopt(level, true);
      changed();
    }
    function setDraft(value) {
      draft = value === reported ? null : value;
      note = "";
      changed();
    }
    async function apply(value) {
      applying = value;
      note = "";
      changed();
      try {
        const reply = await send({ op: "brightness", value });
        if (reply.status === "applied") { draft = null; note = "Applied. "; }
        else note = `Not applied (${reply.status}). `;
        return reply;
      } catch (error) {
        note = `${error.message} `;
        throw error;
      } finally {
        applying = null;
        changed();
      }
    }
    function describe() {
      if (applying !== null) return `Applying level ${applying}…`;
      const device = reported === null ? "The device has not reported its brightness yet." : `Device is at level ${reported}.`;
      return draft === null ? `${note}${device}` : `${note}Not applied yet. ${device}`;
    }
    return { observe, confirm, setDraft, apply, describe, view: () => ({ reported, draft, applying }) };
  }

  function renderBrightness(brightness, ready) {
    const { reported, draft, applying } = brightness.view();
    const value = applying ?? draft ?? reported;
    const slider = document.querySelector("#live-brightness");
    if (value !== null) slider.value = String(value);
    slider.disabled = !ready || applying !== null;
    document.querySelector("#live-brightness-val").textContent = value === null ? "–" : String(value);
    document.querySelector("#live-brightness-state").textContent = brightness.describe();
    document.querySelector("#brightness-control button").disabled = !ready || draft === null || applying !== null;
  }

  function render(state) {
    const s = state.draft.settings;
    const a = state.auth.settings;
    const selector = document.querySelector("#protection-preset");
    selector.disabled = !state.supportsV51Firmware || !state.appearanceLoaded || !a || a.level == null;
    selector.value = Object.keys(presets).find(key =>
      Object.entries(presets[key]).every(([field, value]) => s[field] === value)) || "custom";
    document.querySelector("#set-protect-brightness").value = s.level == null ? "" : String(s.level);
    document.querySelector("#set-protect-brightness").disabled = !a || a.level == null;
    const summary = document.querySelector("#protection-changes");
    const changes = Object.entries(labels).filter(([key]) => a && a[key] !== s[key]);
    summary.hidden = changes.length === 0;
    summary.replaceChildren(...changes.map(([key, [label, format]]) => {
      const item = document.createElement("li");
      item.textContent = `${label} · ${format(a[key])} → ${format(s[key])}`;
      return item;
    }));
  }

  function wire(state, renderSettings, liveCommand, adoptAppearance) {
    document.querySelector("#protection-preset").onchange = event => {
      const preset = presets[event.target.value];
      if (preset) Object.assign(state.draft.settings, preset);
      renderSettings();
    };
    document.querySelector("#set-protect-brightness").onchange = event => {
      state.draft.settings.level = Number(event.target.value);
      renderSettings();
    };
    const exit = document.querySelector("#btn-grayscale-off");
    const feedback = document.querySelector("#protection-diagnostics-feedback");
    const diagnostics = document.querySelector("#protection-diagnostics");
    let expires;
    function showPattern(pattern) {
      clearTimeout(expires);
      exit.hidden = pattern !== "grayscale";
      if (!exit.hidden) expires = setTimeout(() => { exit.hidden = true; }, 120000);
    }
    async function refresh() {
      const ack = await liveCommand({ op: "read_appearance" });
      adoptAppearance(ack);
      showPattern(ack.pattern);
    }
    diagnostics.ontoggle = () => {
      if (diagnostics.open && state.supportsV51Firmware)
        refresh().catch(error => { feedback.textContent = error.message; });
    };
    document.querySelector("#btn-shift-refresh").onclick = () =>
      refresh().catch(error => { feedback.textContent = error.message; });
    const movement = document.querySelector("#shift-movement-preview");
    let animation;
    document.querySelector("#btn-shift-preview").onclick = () => {
      clearInterval(animation);
      const radius = state.draft.settings.shift_on ? state.draft.settings.shift_dist : 0;
      const side = 2 * radius + 1;
      const context = movement.getContext("2d");
      movement.hidden = false;
      let step = 0;
      function frame() {
        const pos = (step + radius * side + radius) % (side * side);
        const row = Math.floor(pos / side), column = pos % side;
        const x = (row % 2 ? side - 1 - column : column) - radius, y = row - radius;
        context.clearRect(0, 0, movement.width, movement.height);
        context.fillStyle = "#10161b";
        context.fillRect(0, 0, 160, 64);
        context.strokeStyle = "#687985";
        context.strokeRect(52, 4, 56, 56);
        context.fillStyle = "#f5f9ff";
        context.fillRect(76 + x * 10, 28 + y * 10, 8, 8);
        movement.setAttribute("aria-label", `Magnified pixel shift preview, offset ${x}, ${y}`);
        if (++step >= side * side) clearInterval(animation);
      }
      frame();
      if (radius) animation = setInterval(frame, 150);
    };
    for (const [id, pattern] of [["#btn-grayscale-cal", "grayscale"], ["#btn-grayscale-off", "off"]]) {
      document.querySelector(id).onclick = async () => {
        try {
          const ack = await liveCommand({ op: "test_pattern", pattern });
          showPattern(ack.pattern);
          feedback.textContent = ack.pattern === "grayscale" ? "Calibration started." : "Calibration ended.";
        } catch (error) {
          feedback.textContent = error.message;
        }
      };
    }
  }

  function wireDisclosure() {
    const key = "cgdn1-dashboard-detail";
    const global = document.querySelector("#dashboard-mode");
    const local = document.querySelector("#page-mode");
    const group = document.querySelector("#page-mode-label");
    const supported = new Set(["#overview", "#weather", "#insights", "#display", "#pages", "#notifications",
      "#lighting", "#settings", "#infrastructure", "#system", "#productivity", "#history"]);
    const follows = { "#infrastructure": "#system" };
    const valid = mode => mode === "basic" || mode === "advanced";
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem(key)) || {}; } catch { /* storage unavailable */ }
    const modes = { global: valid(saved.global) ? saved.global : "basic", pages: { ...saved.pages } };
    let current;
    function apply(hash) {
      current = hash;
      group.hidden = !supported.has(hash);
      global.value = modes.global;
      local.value = valid(modes.pages[hash]) ? modes.pages[hash] : "inherit";
      for (const page of supported) {
        document.querySelector(page).dataset.mode = valid(modes.pages[follows[page] || page]) ? modes.pages[follows[page] || page] : modes.global;
      }
    }
    function persist() {
      try { localStorage.setItem(key, JSON.stringify(modes)); } catch { /* session still works */ }
      apply(current);
    }
    global.onchange = () => { modes.global = global.value; persist(); };
    local.onchange = () => {
      if (!supported.has(current)) return;
      if (valid(local.value)) modes.pages[current] = local.value;
      else delete modes.pages[current];
      persist();
    };
    return apply;
  }

  function wireControls({ state, defaultSettingsDraft, renderSettingsForm, adoptSettings, clone, liveCommand, runBatchCommands, adoptPageState, adoptAppearance }) {
    for (const [id, max] of [["#set-dim-after", 30], ["#set-sleep-after", 60]]) {
      const select = document.querySelector(id);
      select.replaceChildren(...Array.from({ length: max + 1 }, (_, minutes) =>
        new Option(minutes === 1 ? "1 minute" : minutes ? `${minutes} minutes` : "Never", String(minutes))));
    }
    // Settings
    [
      ["#set-pm25-thresh", "pm25_thresh", "number"], ["#set-co2-thresh", "co2_thresh", "number"],
      ["#set-protect-mode", "protect_mode", "number"], ["#set-dim-after", "dim_after", "number"],
      ["#set-sleep-after", "sleep_after", "number"], ["#set-shift-sec", "shift", "number"],
      ["#set-shift-dist", "shift_dist", "number"], ["#set-shift-on", "shift_on", "bool"],
      ["#set-dim-pct", "dim", "number"], ["#set-touch-wake", "touch_wake", "bool"],
      ["#set-night-start", "night_start", "number"], ["#set-night-start-m", "night_start_m", "number"],
      ["#set-night-end", "night_end", "number"], ["#set-night-end-m", "night_end_m", "number"],
      ["#set-night-active", "night", "bool"], ["#set-notify-on", "notify_on", "bool"],
      ["#set-notify-adv", "notify_adv", "bool"], ["#set-notify-wake", "notify_wake", "bool"],
      ["#set-notify-quiet", "notify_quiet", "bool"], ["#set-notify-led", "notify_led", "bool"],
      ["#set-notify-ttl", "notify_ttl", "number"], ["#set-pred-on", "pred_on", "bool"],
      ["#set-pred-h", "pred_h", "number"], ["#set-vent-on", "vent_on", "bool"],
      ["#set-notify-pred", "n_pred", "bool"], ["#set-notify-vent", "n_vent", "bool"],
      ["#set-notify-act", "n_act", "bool"],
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
          : grp === "oled" ? ["protect_mode", "dim_after", "sleep_after", "shift", "shift_on", "shift_dist", "dim", "touch_wake"]
          : grp === "night" ? ["night_start", "night_start_m", "night_end", "night_end_m", "night"]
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
      const v5Keys = state.supportsV5Firmware
        ? ["night_start_m", "night_end_m", "pred_on", "pred_h", "n_pred", "n_vent", "n_act", "vent_on"] : [];
      const sendKeys = [...mainKeys, ...v5Keys];
      if (sendKeys.some(k => s[k] !== a[k])) {
        const timerKeys = ["protect_mode", "dim_after", "sleep_after", "touch_wake"];
        const onlyTimers = state.regionalPm && sendKeys.every(k => s[k] === a[k] || timerKeys.includes(k));
        const payload = { op: onlyTimers ? "oled_timers" : "settings" };
        (onlyTimers ? timerKeys : sendKeys).forEach(k => { payload[k] = s[k]; });
        steps.push({ label: onlyTimers ? "OLED inactivity and touch wake" : "Device preferences",
          payload, onSuccess: ack => adoptSettings(ack, true) });
      }
      if (s.shift !== a.shift || s.dim !== a.dim || s.shift_on !== a.shift_on || s.shift_dist !== a.shift_dist) {
        const pp = { op: "protection", shift: s.shift, dim: s.dim };
        if (state.supportsV51Firmware) { pp.shift_on = Boolean(s.shift_on); pp.shift_dist = Number(s.shift_dist) === 1 ? 1 : 2; }
        steps.push({ label: "Pixel shift & dim brightness", payload: pp, onSuccess: async ack => {
          adoptPageState(ack, true);
          if (state.supportsV51Firmware) {
            try { adoptAppearance(await liveCommand({ op: "read_appearance" }), true); }
            catch { liReadbackWarning(); }
          }
        } });
      }
      if (s.night !== a.night) {
        steps.push({ label: "Night mode toggle", payload: { op: "night", on: s.night },
          onSuccess: ack => mergeReadback(state, { night: ack.on }, true) });
      }
      if (s.level != null && s.level !== a.level)
        steps.push({ label: "Active brightness", payload: { op: "brightness", value: s.level },
          onSuccess: ack => mergeReadback(state, { level: ack.value }, true) });
      if (!steps.length) return;
      await runBatchCommands(steps, document.querySelector("#settings-feedback"), document.querySelector("#settings-op-results"), "settings");
      renderSettingsForm();
    };
    function liReadbackWarning() {
      const warning = document.createElement("li");
      warning.textContent = "Pixel shift was sent. Its enable and distance settings still need device readback.";
      document.querySelector("#settings-op-results").append(warning);
    }
  }

  window.Cgdn1Settings = { mergeReadback, createBrightness, renderBrightness, render, wire, wireDisclosure, wireControls };
})();
