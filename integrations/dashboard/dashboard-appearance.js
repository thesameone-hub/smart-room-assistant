"use strict";

/* V0.5.1 Appearance, Typography, Native-Pixel Preview, and Build-Time Custom Font Workflow. */
(function (root) {
  const DEFAULT_APPEARANCE = {
    profile: 0,
    clock_font: 0,
    sensor_font: 0,
    body_font: 0,
    diag_font: 0,
    text_size: 1,
    num_weight: 0,
    num_style: 0,
    indicator: 4,
    icon_style: 0,
    render_mode: 0,
    overrides: "00000000000000000",
  };

  const PROFILE_PRESETS = {
    0: { clock_font: 0, sensor_font: 0, body_font: 0, diag_font: 0, num_weight: 0, num_style: 0, icon_style: 0 },
    1: { clock_font: 1, sensor_font: 1, body_font: 1, diag_font: 1, num_weight: 0, num_style: 0, icon_style: 0 },
    2: { clock_font: 2, sensor_font: 2, body_font: 2, diag_font: 2, num_weight: 1, num_style: 0, icon_style: 1 },
    3: { clock_font: 3, sensor_font: 3, body_font: 3, diag_font: 3, num_weight: 0, num_style: 0, icon_style: 0 },
  };

  const PAGE_LABELS = [
    "Clock", "Air Assistant", "PM1.0", "PM2.5", "PM10", "CO2", "Temperature", "Humidity",
    "System Info", "Forecast", "Downloads", "NAS Storage", "Backups", "Network",
    "Outlook", "Ventilation", "Action Progress", "Productivity",
  ];

  const MAX_CUSTOM_FONT_BYTES = 5 * 1024 * 1024;
  let customPreviewFont = null; // { name, fileName, sizeBytes, familyId }

  function sanitizeAppearance(raw) {
    const a = { ...DEFAULT_APPEARANCE };
    if (!raw || typeof raw !== "object") return a;
    const clampInt = (v, lo, hi, fb) => {
      const n = Number(v);
      return Number.isInteger(n) && n >= lo && n <= hi ? n : fb;
    };
    a.profile = clampInt(raw.profile, 0, 4, 0);
    a.clock_font = clampInt(raw.clock_font, 0, 3, 0);
    a.sensor_font = clampInt(raw.sensor_font, 0, 3, 0);
    a.body_font = clampInt(raw.body_font, 0, 3, 0);
    a.diag_font = clampInt(raw.diag_font, 0, 3, 0);
    a.text_size = clampInt(raw.text_size, 0, 2, 1);
    a.num_weight = clampInt(raw.num_weight, 0, 1, 0);
    a.num_style = clampInt(raw.num_style, 0, 1, 0);
    a.indicator = clampInt(raw.indicator, 0, 5, 4);
    a.icon_style = clampInt(raw.icon_style, 0, 1, 0);
    a.render_mode = clampInt(raw.render_mode, 0, 2, 0);
    if (typeof raw.overrides === "string" && /^[0-4]{17,18}$/.test(raw.overrides)) {
      a.overrides = raw.overrides;
    }
    return a;
  }

  function supportsV051(fw) {
    if (typeof fw !== "string") return false;
    const m = fw.match(/^(\d+)\.(\d+)\.(\d+)/);
    if (!m) return false;
    const maj = Number(m[1]), min = Number(m[2]), pat = Number(m[3]);
    return maj > 0 || min > 5 || (min === 5 && pat >= 1);
  }

  function countChanges(a, b) {
    if (!a || !b) return 0;
    let n = 0;
    for (const k of ["profile", "clock_font", "sensor_font", "body_font", "diag_font", "text_size", "num_weight", "num_style", "indicator", "icon_style", "render_mode", "overrides"]) {
      if (a[k] !== b[k]) n++;
    }
    return n;
  }

  function applyZoomClass(canvas, zoom) {
    if (!canvas) return;
    canvas.dataset.zoom = String(Number(zoom) || 2);
  }

  function init(ctx) {
    const $ = id => document.getElementById(id);
    const el = {
      section: $("appearance-section"),
      capBanner: $("appearance-cap-banner"),
      profile: $("app-profile"),
      clockFont: $("app-clock-font"),
      sensorFont: $("app-sensor-font"),
      bodyFont: $("app-body-font"),
      diagFont: $("app-diag-font"),
      textSize: $("app-text-size"),
      numWeight: $("app-num-weight"),
      numStyle: $("app-num-style"),
      indicator: $("app-indicator"),
      iconStyle: $("app-icon-style"),
      renderMode: $("app-render-mode"),
      previewPage: $("app-preview-page"),
      previewZoom: $("app-preview-zoom"),
      previewDim: $("app-preview-dim"),
      previewLive: $("app-preview-live"),
      previewCanvas: $("app-oled-canvas"),
      previewCaption: $("app-oled-caption"),
      previewStageBadge: $("app-stage-badge"),
      customFile: $("custom-font-file"),
      customRole: $("custom-font-role"),
      customSize: $("custom-font-size"),
      customStatus: $("custom-font-status"),
      customCmd: $("custom-font-cmd"),
      customExport: $("custom-font-export"),
      customClear: $("custom-font-clear"),
    };
    if (!el.section) return null;

    // Populate the preview selector, including the Productivity fixture.
    if (el.previewPage && !el.previewPage.options.length) {
      PAGE_LABELS.forEach((lbl, idx) => {
        const opt = document.createElement("option");
        opt.value = String(idx);
        opt.textContent = `${idx + 1}. ${lbl}`;
        el.previewPage.appendChild(opt);
      });
    }

    function readDraftFromForm() {
      const base = ctx.getDraftAppearance();
      return sanitizeAppearance({
        ...base,
        profile: Number(el.profile?.value ?? 0),
        clock_font: Number(el.clockFont?.value ?? 0),
        sensor_font: Number(el.sensorFont?.value ?? 0),
        body_font: Number(el.bodyFont?.value ?? 0),
        diag_font: Number(el.diagFont?.value ?? 0),
        text_size: Number(el.textSize?.value ?? 1),
        num_weight: Number(el.numWeight?.value ?? 0),
        num_style: Number(el.numStyle?.value ?? 0),
        indicator: Number(el.indicator?.value ?? 4),
        icon_style: Number(el.iconStyle?.value ?? 0),
        render_mode: Number(el.renderMode?.value ?? 0),
      });
    }

    function writeFormFromDraft(a) {
      if (!a) return;
      if (el.profile) el.profile.value = String(a.profile);
      if (el.clockFont) el.clockFont.value = String(a.clock_font);
      if (el.sensorFont) el.sensorFont.value = String(a.sensor_font);
      if (el.bodyFont) el.bodyFont.value = String(a.body_font);
      if (el.diagFont) el.diagFont.value = String(a.diag_font);
      if (el.textSize) el.textSize.value = String(a.text_size);
      if (el.numWeight) el.numWeight.value = String(a.num_weight);
      if (el.numStyle) el.numStyle.value = String(a.num_style);
      if (el.indicator) el.indicator.value = String(a.indicator);
      if (el.iconStyle) el.iconStyle.value = String(a.icon_style);
      if (el.renderMode) el.renderMode.value = String(a.render_mode ?? 0);
    }

    function renderPreview() {
      const draft = ctx.getDraftAppearance();
      const installed = ctx.getInstalledAppearance();
      const pageId = Number(el.previewPage?.value ?? 0);
      const zoom = Number(el.previewZoom?.value ?? 2);
      const dimmed = Boolean(el.previewDim?.checked);
      const useLive = Boolean(el.previewLive?.checked);
      applyZoomClass(el.previewCanvas, zoom);

      const previewState = ctx.buildPreviewState(useLive);
      previewState.appearance = draft;
      previewState.dimmed = dimmed;
      if (customPreviewFont) previewState.customFontFamily = customPreviewFont.familyId;

      const res = root.Cgdn1OledPreview?.renderPage(el.previewCanvas, pageId, previewState);
      if (el.previewCaption && res) {
        el.previewCaption.textContent = res.label;
      }
      if (el.previewStageBadge) {
        const diff = countChanges(draft, installed);
        if (customPreviewFont) {
          el.previewStageBadge.textContent = "Browser-only custom font preview";
          el.previewStageBadge.dataset.tone = "warn";
        } else if (diff > 0) {
          el.previewStageBadge.textContent = `Staged unsaved (${diff} change${diff === 1 ? "" : "s"})`;
          el.previewStageBadge.dataset.tone = "info";
        } else {
          el.previewStageBadge.textContent = "Installed appearance";
          el.previewStageBadge.dataset.tone = "ok";
        }
      }
      // Also refresh main Display hero canvas
      ctx.onAppearanceChanged();
    }

    function updateCapability(fw) {
      const ok = supportsV051(fw);
      if (el.capBanner) {
        el.capBanner.hidden = ok;
        if (!ok) {
          el.capBanner.textContent = fw
            ? "This device firmware cannot apply typography yet. The preview here still works."
            : "Connect the device to apply typography. The preview here works without it.";
        }
      }
      return ok;
    }

    el.profile?.addEventListener("change", () => {
      const p = Number(el.profile.value);
      const cur = readDraftFromForm();
      if (PROFILE_PRESETS[p]) {
        Object.assign(cur, PROFILE_PRESETS[p], { profile: p });
      } else {
        cur.profile = 4;
      }
      ctx.setDraftAppearance(cur);
      writeFormFromDraft(cur);
      renderPreview();
    });

    [el.clockFont, el.sensorFont, el.bodyFont, el.diagFont].forEach(ctrl => {
      ctrl?.addEventListener("change", () => {
        const cur = readDraftFromForm();
        cur.profile = 4; // Custom
        if (el.profile) el.profile.value = "4";
        ctx.setDraftAppearance(cur);
        renderPreview();
      });
    });

    [el.textSize, el.numWeight, el.numStyle, el.indicator, el.iconStyle, el.renderMode].forEach(ctrl => {
      ctrl?.addEventListener("change", () => {
        ctx.setDraftAppearance(readDraftFromForm());
        renderPreview();
      });
    });

    [el.previewPage, el.previewZoom, el.previewDim, el.previewLive].forEach(ctrl => {
      ctrl?.addEventListener("change", renderPreview);
    });

    // Build-time Custom Font import & local browser preview
    function updateCustomCmd() {
      if (!el.customCmd || !customPreviewFont) return;
      const role = el.customRole?.value || "body_normal";
      const size = Number(el.customSize?.value || 12);
      const subset = role.startsWith("hero") ? "hero" : "text";
      const safeName = customPreviewFont.name.replace(/"/g, "");
      el.customCmd.textContent =
        `python tools/cgdn1_font_gen.py custom --ttf "${customPreviewFont.fileName}" --name "${safeName}" --role ${role} --size ${size} --subset ${subset} --out custom_font_pkg`;
    }

    el.customFile?.addEventListener("change", async () => {
      const file = el.customFile.files?.[0];
      if (!file) return;
      const ext = file.name.toLowerCase().slice(file.name.lastIndexOf("."));
      if (ext !== ".ttf" && ext !== ".otf") {
        if (el.customStatus) el.customStatus.textContent = "Unsupported file type. Select a .ttf or .otf font file.";
        return;
      }
      if (file.size === 0 || file.size > MAX_CUSTOM_FONT_BYTES) {
        if (el.customStatus) el.customStatus.textContent = "Font file exceeds 5 MiB safety limit.";
        return;
      }
      try {
        const buf = await file.arrayBuffer();
        const familyId = `Cgdn1CustomPreview_${Date.now()}`;
        const face = new FontFace(familyId, buf);
        await face.load();
        document.fonts.add(face);
        customPreviewFont = {
          name: file.name.replace(/\.(ttf|otf)$/i, ""),
          fileName: file.name,
          sizeBytes: file.size,
          familyId,
        };
        if (el.customStatus) {
          el.customStatus.textContent = `Loaded "${file.name}" (${(file.size / 1024).toFixed(1)} KiB) for browser-only preview. Build firmware with cgdn1_font_gen.py to install on device.`;
        }
        if (el.customExport) el.customExport.disabled = false;
        if (el.customClear) el.customClear.hidden = false;
        updateCustomCmd();
        renderPreview();
      } catch (_err) {
        if (el.customStatus) el.customStatus.textContent = "Failed to parse TTF/OTF font file.";
      }
    });

    [el.customRole, el.customSize].forEach(c => c?.addEventListener("change", updateCustomCmd));

    el.customExport?.addEventListener("click", () => {
      if (!customPreviewFont) return;
      const recipe = {
        schema: "cgdn1-custom-font-recipe-v1",
        font_name: customPreviewFont.name,
        source_file: customPreviewFont.fileName,
        source_bytes: customPreviewFont.sizeBytes,
        role: el.customRole?.value || "body_normal",
        size_px: Number(el.customSize?.value || 12),
        subset: (el.customRole?.value || "").startsWith("hero") ? "hero" : "text",
        install_mode: "build-time-firmware-asset",
        note: "Browser-only preview. Run tools/cgdn1_font_gen.py locally and compile V0.5.1 firmware to install on CGDN1.",
      };
      const blob = new Blob([JSON.stringify(recipe, null, 2) + "\n"], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `${customPreviewFont.name.toLowerCase().replace(/[^a-z0-9]+/g, "_")}_font_recipe.json`;
      a.click();
      URL.revokeObjectURL(a.href);
    });

    el.customClear?.addEventListener("click", () => {
      customPreviewFont = null;
      if (el.customFile) el.customFile.value = "";
      if (el.customStatus) el.customStatus.textContent = "No custom font selected. Built-in device fonts active in preview.";
      if (el.customCmd) el.customCmd.textContent = "";
      if (el.customExport) el.customExport.disabled = true;
      if (el.customClear) el.customClear.hidden = true;
      renderPreview();
    });

    return { writeFormFromDraft, renderPreview, updateCapability, sanitizeAppearance };
  }

  function wireTimeInputs(state, renderSettingsForm) {
    for (const [elId, hKey, mKey] of [
      ["#set-night-start-time", "night_start", "night_start_m"],
      ["#set-night-end-time", "night_end", "night_end_m"],
    ]) {
      const input = document.querySelector(elId);
      if (input) {
        input.addEventListener("change", () => {
          const m = String(input.value || "").match(/^(\d{2}):(\d{2})/);
          if (!m) return;
          state.draft.settings[hKey] = Number(m[1]);
          state.draft.settings[mKey] = state.supportsV5Firmware ? Number(m[2]) : 0;
          renderSettingsForm();
        });
      }
    }
  }

  function wireDashboard(state, callbacks) {
    wireTimeInputs(state, callbacks.renderSettingsForm);
    const lm = document.querySelector("#lighting-mode");
    const lc = document.querySelector("#lighting-color");
    if (lm) {
      lm.addEventListener("change", () => {
        state.draft.lighting.mode = Number(lm.value);
        renderLighting(state, true);
      });
    }
    if (lc) {
      lc.addEventListener("input", () => {
        const hex = document.querySelector("#lighting-color-hex");
        if (hex) hex.textContent = String(lc.value || "#34a853").toUpperCase();
      });
    }
    const ctrl = init({
      getDraftAppearance: () => state.draft.appearance,
      setDraftAppearance: a => { state.draft.appearance = a; },
      getInstalledAppearance: () => state.auth.appearance,
      buildPreviewState: useLive => ({
        clock: state.draft.display,
        indoor: useLive ? state.lastOverview?.indoor?.data : null,
        weather: useLive ? state.lastOverview?.weather?.data : null,
        aqi: useLive ? state.lastOverview?.aqi?.data : null,
        forecast: useLive ? state.lastOverview?.forecast?.data : null,
        recommendation: useLive ? state.lastOverview?.recommendation : null,
        sensorValues: useLive ? state.measurements : [],
        sensorLayouts: state.draft.pages.sensors ? state.draft.pages.sensors.map(s => s.layout) : [],
        sensorTargets: state.draft.pages.sensors ? state.draft.pages.sensors.map(s => s.target) : [],
        transmission: useLive ? state.lastOverview?.transmission?.data : null,
        nas: useLive ? state.lastOverview?.nas?.data : null,
        backup: useLive ? state.lastOverview?.backup?.data : null,
        network: useLive ? state.lastOverview?.network?.data : null,
        routers: useLive ? state.lastOverview?.routers?.data : null,
        intel: useLive ? state.intelData : null,
        dotIndex: 2,
        dotTotal: 6,
      }),
      onAppearanceChanged: callbacks.renderDisplayView,
    });
    ctrl?.writeFormFromDraft(state.draft.appearance);
    ctrl?.updateCapability(state.lastOverview?.status?.data?.fw);
    ctrl?.renderPreview();
    return ctrl;
  }

  function appearancePayload(ap) {
    return {
      op: "appearance",
      profile: ap.profile,
      clock_font: ap.clock_font,
      sensor_font: ap.sensor_font,
      body_font: ap.body_font,
      diag_font: ap.diag_font,
      text_size: ap.text_size,
      num_weight: ap.num_weight,
      num_style: ap.num_style,
      indicator: ap.indicator,
      icon_style: ap.icon_style,
      render_mode: ap.render_mode ?? 0,
      overrides: ap.overrides,
    };
  }

  function renderLighting(state, isDirty) {
    const online = window.Cgdn1Shell.connection(state.lastOverview, state.controlCheck).ready;
    const l = state.draft.lighting;
    const $ = id => document.querySelector(id);
    $("#lighting-mode").value = String(l.mode);
    $("#lighting-scale").value = String(l.scale);
    $("#lighting-brightness").value = String(l.brightness);
    $("#lighting-manual-brightness").value = String(l.manual_brightness);
    $("#lighting-color").value = l.color;
    const hexBadge = $("#lighting-color-hex");
    if (hexBadge) hexBadge.textContent = String(l.color || "#34a853").toUpperCase();
    const autoGrp = $("#lighting-auto-group");
    const manGrp = $("#lighting-manual-group");
    const offNote = $("#lighting-off-note");
    const cpcbNote = $("#lighting-cpcb-note");
    if (autoGrp) autoGrp.hidden = l.mode !== 0;
    if (manGrp) manGrp.hidden = l.mode !== 1;
    if (offNote) offNote.hidden = l.mode !== 2;
    if (cpcbNote) cpcbNote.hidden = l.mode !== 0;
    const regional = $("#lighting-regional");
    const summary = $("#lighting-regional-summary");
    regional.hidden = !state.regionalPm;
    summary.hidden = !state.regionalPm;
    for (const input of regional.querySelectorAll("[data-regional-link]"))
      input.checked = Boolean(l.regional & Number(input.dataset.regionalLink));
    if (state.regionalPm) {
      const fields = [[1, "PM2.5 page", 0], [2, "PM10 page", 1], [4, "Air Assistant and prediction", 0]];
      const active = state.auth.lighting;
      const label = (settings, flag, index) => settings.regional & flag
        ? `${state.regionalPm.targets[settings.scale * 2 + index]} µg/m³` : "previous target source";
      const changes = fields.filter(([flag, , index]) =>
        (l.regional & flag) || (active.regional & flag) || label(l, flag, index) !== label(active, flag, index));
      summary.textContent = changes.length
        ? changes.map(([flag, name, index]) => {
            const before = label(active, flag, index), after = label(l, flag, index);
            return `${name} · ${before === after ? after : `${before} → ${after}`}`;
          }).join(" | ")
        : "Page and Air Assistant targets keep their existing sources.";
    }
    $("#lighting-conflict").hidden = !state.conflict.lighting;
    const pill = $("#lighting-draft-pill");
    pill.textContent = isDirty ? "Unsaved changes" : "Synced";
    pill.dataset.tone = isDirty ? "warn" : "ok";
    const lbar = $("#lighting-form .action-bar");
    window.Cgdn1Shell.setDirty(lbar, isDirty);
    $("#lighting-discard").disabled = !isDirty;
    $("#lighting-apply").disabled = !online || !isDirty;
  }

  function syncNightTimeInputs(state) {
    const s = state.draft.settings;
    const sm = String(state.supportsV5Firmware ? (s.night_start_m ?? 0) : 0).padStart(2, "0");
    const em = String(state.supportsV5Firmware ? (s.night_end_m ?? 0) : 0).padStart(2, "0");
    const sh = String(s.night_start).padStart(2, "0");
    const eh = String(s.night_end).padStart(2, "0");
    const st = document.querySelector("#set-night-start-time");
    const en = document.querySelector("#set-night-end-time");
    if (st) { st.value = `${sh}:${sm}`; st.step = state.supportsV5Firmware ? "60" : "3600"; }
    if (en) { en.value = `${eh}:${em}`; en.step = state.supportsV5Firmware ? "60" : "3600"; }
    const startMin = s.night_start * 60 + (state.supportsV5Firmware ? (s.night_start_m ?? 0) : 0);
    const endMin = s.night_end * 60 + (state.supportsV5Firmware ? (s.night_end_m ?? 0) : 0);
    const diffMin = (endMin - startMin + 1440) % 1440;
    const dh = Math.floor(diffMin / 60), dm = diffMin % 60;
    document.querySelector("#night-window-summary").textContent = diffMin === 0
      ? "Matching start and end times disable the schedule."
      : `${sh}:${sm} → ${eh}:${em} (${dh}h${dm ? ` ${dm}m` : ""}${endMin < startMin ? " overnight" : ""})`;
  }

  root.Cgdn1Appearance = {
    DEFAULT_APPEARANCE,
    PROFILE_PRESETS,
    sanitizeAppearance,
    supportsV051,
    countChanges,
    appearancePayload,
    renderLighting,
    syncNightTimeInputs,
    init,
    wireDashboard,
  };
})(window);
