"use strict";

/* V0.5 Predictive Environmental Intelligence UI (CSP-safe: no inline style, no external libs). */
(function (root) {
  const METRIC_META = {
    co2: { label: "CO₂", unit: "ppm", target: 1000, digits: 0 },
    pm25: { label: "PM2.5", unit: "µg/m³", target: 25, digits: 1 },
    pm10: { label: "PM10", unit: "µg/m³", target: 50, digits: 1 },
    temp: { label: "Temperature", unit: "°C", target: null, digits: 1 },
    rh: { label: "Humidity", unit: "%", target: null, digits: 1 },
    pm1: { label: "PM1.0", unit: "µg/m³", target: null, digits: 1 },
  };
  const ACTION_TYPES = [
    ["vent_start", "Opened windows / started ventilation"],
    ["purifier_start", "Turned on air purifier"],
    ["source_reduced", "Reduced indoor source"],
    ["vent_end", "Closed windows / stopped ventilation"],
    ["purifier_end", "Stopped air purifier"],
    ["other", "Other indoor change"],
  ];
  const DIR_LABEL = { rising: "Rising", falling: "Falling", stable: "Stable", unknown: "Unknown" };
  const CONF_LABEL = { high: "High conf", medium: "Med conf", low: "Low conf", none: "No conf" };
  const OLED_LABEL = {
    active: "Active",
    dimmed: "Dimmed",
    notify_wake: "Popup wake",
    ota: "OTA update",
    sleep: "Sleeping",
    night: "Night sleep",
    manual_off: "Screen off",
    power_off: "Powering off",
  };
  const SVG_NS = "http://www.w3.org/2000/svg";

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = String(text);
    return node;
  }

  function svgEl(tag, attrs) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v != null) node.setAttribute(k, String(v));
    }
    return node;
  }

  function fmtVal(v, digits) {
    if (v == null || Number.isNaN(Number(v))) return "—";
    return Number(v).toFixed(digits ?? 1);
  }

  function fmtSigned(v, unit, digits) {
    if (v == null || Number.isNaN(Number(v))) return "—";
    const num = Number(v);
    const sign = num > 0 ? "+" : "";
    return `${sign}${num.toFixed(digits ?? 1)}${unit ? ` ${unit}` : ""}`;
  }

  function fmtClock(ts) {
    if (!ts) return "—";
    return new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  function pillClassForSev(sev) {
    if (sev === "ALERT") return "pill pill-alert";
    if (sev === "HIGH") return "pill pill-high";
    if (sev === "MOD") return "pill pill-mod";
    if (sev === "OK") return "pill pill-ok";
    return "pill";
  }

  function badgeClassForConf(conf) {
    if (conf === "high") return "pill pill-ok";
    if (conf === "medium") return "pill pill-mod";
    if (conf === "low") return "pill pill-high";
    return "pill";
  }

  function applyV5Capabilities(state, isV5) {
    const v5Only = document.querySelectorAll("[data-v05-only]");
    v5Only.forEach(node => { node.hidden = !isV5; });
    const v4Note = document.querySelector("#settings-v04-note");
    if (v4Note) {
      const online = state?.lastOverview?.status?.data?.state === "online";
      v4Note.hidden = isV5 || !online;
    }
    const ttlInp = document.querySelector("#set-notify-ttl");
    const ttlHint = document.querySelector("#set-notify-ttl-hint");
    if (ttlInp) ttlInp.max = isV5 ? "120" : "60";
    if (ttlHint) {
      ttlHint.textContent = isV5
        ? "5–120 seconds."
        : "5–60 seconds. Newer device firmware allows up to 120 seconds.";
    }
    const nightHint = document.querySelector("#night-precision-hint");
    if (nightHint) {
      nightHint.textContent = isV5
        ? "Set the schedule to the minute."
        : "Whole hours only. Newer device firmware allows minutes.";
    }
    renderOledAuthBanner(state);
  }

  function renderOledAuthBanner(state) {
    const box = document.querySelector("#oled-auth-state");
    if (!box) return;
    const intel = state?.intelData;
    const indoor = state?.lastOverview?.indoor?.data;
    const fwState = intel?.firmware?.oled_state || indoor?.oled || null;
    const lvl = state?.brightness?.view().reported ?? null;
    const ctrlState = state?.controlState;
    if (!fwState && lvl == null && !ctrlState) {
      box.textContent = "Waiting for the device to report its screen state.";
      return;
    }
    const label = OLED_LABEL[fwState] || (ctrlState?.display?.on === false ? "Sleeping" : "Active");
    box.textContent = `Screen: ${label} · Brightness ${lvl != null ? `${lvl}/6` : "—"}`;
  }

  function renderOverviewStrip(intel) {
    const card = document.querySelector("#overview-intel-card");
    const summaryEl = document.querySelector("#overview-intel-summary");
    const chipsEl = document.querySelector("#overview-intel-chips");
    if (!card || !summaryEl || !chipsEl) return;
    if (!intel || !intel.summary) {
      summaryEl.textContent = "Room insights are not available yet. They appear after the next sensor readings.";
      chipsEl.replaceChildren();
      return;
    }
    const s = intel.summary;
    const basis = intel.source === "device_v05"
      ? "From the device"
      : (intel.source === "router3_v04_compat" ? "Estimated by the Router" : "Last known");
    summaryEl.textContent = `${s.headline || "Monitoring"}${s.reason ? ` — ${s.reason}` : ""}`;
    const chips = [
      el("span", pillClassForSev(s.severity), `${s.severity || "WAIT"} · Tier ${s.tier ?? "—"}`),
      el("span", "pill", basis),
    ];
    if (intel.prediction && intel.prediction.state === "approaching") {
      chips.push(el("span", "pill pill-high",
        `${intel.prediction.label} ~${intel.prediction.eta_low_min}–${intel.prediction.eta_high_min}m`));
    } else if (intel.trends?.co2?.ready) {
      chips.push(el("span", "pill", `CO₂ ${DIR_LABEL[intel.trends.co2.direction] || "—"}`));
    }
    if (intel.ventilation && intel.ventilation.state !== "unavailable") {
      const vcls = intel.ventilation.conflict ? "pill pill-high" : (intel.ventilation.favorable ? "pill pill-ok" : "pill");
      chips.push(el("span", vcls, intel.ventilation.headline || "Ventilation"));
    }
    if (intel.action && intel.action.recent_visible) {
      chips.push(el("span", "pill pill-mod", intel.action.summary || "Action tracked"));
    }
    chipsEl.replaceChildren(...chips);
  }

  function renderSummaryCard(intel) {
    const headline = document.querySelector("#insights-summary-headline");
    const reason = document.querySelector("#insights-summary-reason");
    const pills = document.querySelector("#insights-summary-pills");
    if (!headline || !reason || !pills) return;
    if (!intel || !intel.summary) {
      headline.textContent = "Waiting for environmental intelligence data";
      reason.textContent = "Check that the device is online. Insights appear within a few minutes.";
      pills.replaceChildren();
      return;
    }
    const s = intel.summary;
    headline.textContent = s.headline || "Environmental status";
    reason.textContent = s.reason || "No active advisories.";
    const basis = intel.source === "device_v05"
      ? "From the device"
      : (intel.source === "router3_v04_compat" ? "Estimated by the Router" : "Last known");
    const items = [
      el("span", pillClassForSev(s.severity), s.severity || "WAIT"),
      el("span", "pill", `Tier ${s.tier ?? "—"}`),
      el("span", "pill", basis),
      el("span", badgeClassForConf(s.confidence), CONF_LABEL[s.confidence] || "No conf"),
    ];
    if (s.predictive) items.push(el("span", "pill pill-high", "Predictive warning"));
    if (s.snoozed) items.push(el("span", "pill pill-mod", "Advisory snoozed"));
    pills.replaceChildren(...items);
  }

  function renderMetricChart(intel, state, historyPoints) {
    const svg = document.querySelector("#insights-chart");
    const inspect = document.querySelector("#insights-chart-inspect");
    const note = document.querySelector("#insights-chart-note");
    if (!svg || !inspect || !note) return;

    const metric = state.intelMetric || "co2";
    const horizon = Number(state.intelHorizon || 15);
    const meta = METRIC_META[metric] || METRIC_META.co2;
    const trend = intel?.trends?.[metric] || null;
    const pred = intel?.prediction;
    const nowTs = intel?.generated_at || Math.floor(Date.now() / 1000);

    const rawPts = Array.isArray(historyPoints) ? historyPoints : [];
    const startTs = nowTs - 3600;
    const obs = rawPts.filter(p => Array.isArray(p) && p[0] >= startTs && p[0] <= nowTs && p[1] != null && Number.isFinite(Number(p[1])))
      .map(p => [Number(p[0]), Number(p[1])]);

    svg.replaceChildren();
    if (!obs.length && (!trend || trend.current == null)) {
      note.textContent = `No recent ${meta.label} samples in the last 60 minutes.`;
      inspect.textContent = "Hover or tap a point after samples arrive.";
      return;
    }
    if (!obs.length && trend?.current != null) obs.push([nowTs, trend.current]);

    const showPred = Boolean(pred && pred.metric === metric && pred.state === "approaching" && pred.eta_min != null && trend?.rate_per_min != null);
    const horizonEnd = nowTs + (showPred ? horizon * 60 : 600);
    const minTs = Math.min(startTs, obs[0][0]);

    const ys = obs.map(p => p[1]);
    let targetVal = meta.target;
    if (pred && pred.metric === metric && pred.target != null) targetVal = Number(pred.target);
    if (targetVal != null) ys.push(targetVal);
    if (showPred) {
      const lastV = obs[obs.length - 1][1];
      const projV = lastV + Number(trend.rate_per_min) * horizon;
      ys.push(projV);
    }
    let yMin = Math.min(...ys);
    let yMax = Math.max(...ys);
    if (yMax - yMin < (metric === "co2" ? 40 : 4)) {
      const pad = metric === "co2" ? 25 : 2;
      yMin -= pad;
      yMax += pad;
    } else {
      const pad = (yMax - yMin) * 0.14;
      yMin -= pad;
      yMax += pad;
    }

    const W = 680, H = 220, PL = 52, PR = 20, PT = 16, PB = 28;
    const xMap = ts => PL + ((ts - minTs) / Math.max(60, horizonEnd - minTs)) * (W - PL - PR);
    const yMap = v => PT + (1 - (v - yMin) / Math.max(0.001, yMax - yMin)) * (H - PT - PB);

    // Subtle horizontal guide lines + labels
    for (let g = 0; g <= 3; g++) {
      const frac = g / 3;
      const val = yMin + frac * (yMax - yMin);
      const y = yMap(val);
      svg.appendChild(svgEl("line", { x1: PL, y1: y, x2: W - PR, y2: y, class: "chart-grid" }));
      const lbl = svgEl("text", { x: PL - 6, y: y + 4, "text-anchor": "end", class: "chart-axis" });
      lbl.textContent = fmtVal(val, meta.digits);
      svg.appendChild(lbl);
    }

    // Now divider
    const nowX = xMap(nowTs);
    svg.appendChild(svgEl("line", { x1: nowX, y1: PT, x2: nowX, y2: H - PB, class: "chart-now-line" }));
    const nowLbl = svgEl("text", { x: nowX, y: H - 8, "text-anchor": "middle", class: "chart-axis" });
    nowLbl.textContent = "Now";
    svg.appendChild(nowLbl);

    // Threshold line if relevant
    if (targetVal != null) {
      const ty = yMap(targetVal);
      svg.appendChild(svgEl("line", { x1: PL, y1: ty, x2: W - PR, y2: ty, class: "chart-thresh" }));
      const tLbl = svgEl("text", { x: PL + 6, y: Math.max(PT + 11, ty - 5), "text-anchor": "start", class: "chart-thresh-label" });
      tLbl.textContent = `Target ${targetVal} ${meta.unit}`;
      svg.appendChild(tLbl);
    }

    // Gap-breaking observed polyline segments (>300s starts a new path)
    let seg = [];
    const flushSeg = () => {
      if (seg.length >= 2) {
        const d = seg.map((p, idx) => `${idx === 0 ? "M" : "L"}${xMap(p[0]).toFixed(1)},${yMap(p[1]).toFixed(1)}`).join(" ");
        svg.appendChild(svgEl("path", { d, class: "chart-obs-line" }));
      }
      seg = [];
    };
    for (let i = 0; i < obs.length; i++) {
      if (seg.length && obs[i][0] - seg[seg.length - 1][0] > 300) flushSeg();
      seg.push(obs[i]);
    }
    flushSeg();

    // Predicted dashed segment + uncertainty wedge (only when threshold approaching & supported)
    const lastPt = obs[obs.length - 1];
    if (showPred) {
      const predHorizonMin = Math.min(horizon, Math.max(pred.eta_high_min || horizon, horizon));
      const endTs = nowTs + predHorizonMin * 60;
      const rate = Number(trend.rate_per_min);
      const endVal = lastPt[1] + rate * predHorizonMin;
      const loVal = lastPt[1] + rate * 0.72 * predHorizonMin;
      const hiVal = lastPt[1] + rate * 1.28 * predHorizonMin;
      const sx = xMap(lastPt[0]), sy = yMap(lastPt[1]);
      const ex = xMap(endTs), ey = yMap(endVal);
      const bandD = `M${sx.toFixed(1)},${sy.toFixed(1)} L${ex.toFixed(1)},${yMap(hiVal).toFixed(1)} L${ex.toFixed(1)},${yMap(loVal).toFixed(1)} Z`;
      svg.appendChild(svgEl("path", { d: bandD, class: "chart-pred-band" }));
      svg.appendChild(svgEl("path", { d: `M${sx.toFixed(1)},${sy.toFixed(1)} L${ex.toFixed(1)},${ey.toFixed(1)}`, class: "chart-pred-line" }));
    }

    // Interactive observed points
    const stride = Math.max(1, Math.floor(obs.length / 28));
    obs.forEach((pt, idx) => {
      if (idx % stride !== 0 && idx !== obs.length - 1) return;
      const c = svgEl("circle", { cx: xMap(pt[0]).toFixed(1), cy: yMap(pt[1]).toFixed(1), r: idx === obs.length - 1 ? 4 : 3, class: "chart-dot" });
      const showPoint = () => {
        inspect.textContent = `Observed ${fmtClock(pt[0])}: ${fmtVal(pt[1], meta.digits)} ${meta.unit}`;
      };
      c.addEventListener("mouseenter", showPoint);
      c.addEventListener("click", showPoint);
      svg.appendChild(c);
    });

    if (showPred) {
      note.textContent = `Solid: observed (${obs.length} pts). Dashed + shaded: modeled ${horizon}m trend projection (${pred.eta_low_min}–${pred.eta_high_min} min to ${targetVal} ${meta.unit}).`;
      inspect.textContent = `Latest ${fmtClock(lastPt[0])}: ${fmtVal(lastPt[1], meta.digits)} ${meta.unit} · Rate ${fmtSigned(trend.rate_per_min, `${meta.unit}/m`, 2)}`;
    } else if (pred && pred.metric === metric && pred.state === "exceeded") {
      note.textContent = `Solid: observed (${obs.length} pts). Current reading already meets or exceeds ${targetVal} ${meta.unit}.`;
      inspect.textContent = `Latest ${fmtClock(lastPt[0])}: ${fmtVal(lastPt[1], meta.digits)} ${meta.unit}`;
    } else {
      note.textContent = `Solid: observed (${obs.length} pts over last hour). Dashed prediction appears when rising steadily toward threshold.`;
      inspect.textContent = trend?.rate_per_min != null
        ? `Latest ${fmtClock(lastPt[0])}: ${fmtVal(lastPt[1], meta.digits)} ${meta.unit} · Rate ${fmtSigned(trend.rate_per_min, `${meta.unit}/m`, 2)}`
        : `Latest ${fmtClock(lastPt[0])}: ${fmtVal(lastPt[1], meta.digits)} ${meta.unit}`;
    }
  }

  function renderTrendCards(intel, state, onSelectMetric) {
    const grid = document.querySelector("#insights-trend-cards");
    if (!grid) return;
    const trends = intel?.trends || {};
    const cards = Object.entries(METRIC_META).map(([key, meta]) => {
      const tr = trends[key] || { ready: false, fresh: false, direction: "unknown", confidence: "none", coverage_pct: 0 };
      const card = el("button", `trend-card${state.intelMetric === key ? " active" : ""}`);
      card.type = "button";
      card.dataset.metric = key;
      const head = el("div", "trend-card-head");
      head.append(el("strong", "", meta.label), el("span", badgeClassForConf(tr.confidence), DIR_LABEL[tr.direction] || "Unknown"));
      const val = el("div", "trend-card-val", tr.current != null ? `${fmtVal(tr.current, meta.digits)} ${meta.unit}` : "Unavailable");
      const d15 = fmtSigned(tr.delta_15m, meta.unit, meta.digits);
      const rate = tr.rate_per_min != null ? fmtSigned(tr.rate_per_min, "/m", 2) : "—";
      const sub = el("div", "context", `15m: ${d15} · Rate: ${rate}`);
      const foot = el("div", "context", `Coverage ${tr.coverage_pct ?? 0}% · ${CONF_LABEL[tr.confidence] || "No conf"}`);
      card.append(head, val, sub, foot);
      card.onclick = () => onSelectMetric(key);
      return card;
    });
    grid.replaceChildren(...cards);
  }

  function renderVentilation(intel) {
    const box = document.querySelector("#insights-vent-card");
    const strip = document.querySelector("#insights-aqi-outlook");
    if (!box || !strip) return;
    const v = intel?.ventilation;
    if (!v) {
      box.replaceChildren(el("p", "context", "Ventilation assessment waiting for sensor and outdoor data."));
      strip.replaceChildren();
      return;
    }
    const cls = v.conflict ? "banner banner-warn" : (v.favorable ? "banner banner-ok" : "banner banner-info");
    const banner = el("div", cls);
    banner.append(el("strong", "", v.headline || "Ventilation outlook"), el("p", "", v.guidance || ""));
    const stats = el("div", "chip-row");
    if (v.pm25_diff != null) stats.append(el("span", "pill", `Indoor − Outdoor PM2.5: ${fmtSigned(v.pm25_diff, "µg/m³", 1)}`));
    if (v.temp_delta_c != null) stats.append(el("span", "pill", `Outdoor ΔT: ${fmtSigned(v.temp_delta_c, "°C", 1)}`));
    stats.append(el("span", "pill", `Outdoor 6h PM2.5: ${v.outdoor_trend || "unknown"}`));
    if (v.opportunity_in_hours === 0) stats.append(el("span", "pill pill-ok", "Cleaner window: Now"));
    else if (v.opportunity_in_hours != null) stats.append(el("span", "pill", `Lower modeled PM2.5 in ~${v.opportunity_in_hours}h`));
    box.replaceChildren(banner, stats);

    const hours = intel?.aqi_forecast?.hours;
    if (!intel?.aqi_forecast?.available || !Array.isArray(hours) || !hours.length) {
      strip.replaceChildren(el("p", "context", "Hourly outdoor PM2.5 forecast unavailable (waiting for Open-Meteo sync)."));
      return;
    }
    const list = el("div", "aqi-strip");
    hours.slice(0, 12).forEach(h => {
      const cell = el("div", "aqi-cell");
      const lbl = new Date(h.ts * 1000).toLocaleTimeString([], { hour: "2-digit", hour12: false });
      cell.append(el("span", "context", `${lbl}:00`), el("strong", "", h.pm25 != null ? `${h.pm25}` : "—"), el("span", "context", h.us_aqi != null ? `AQI ${h.us_aqi}` : "—"));
      list.appendChild(cell);
    });
    strip.replaceChildren(el("p", "context", "Next 12h modeled outdoor PM2.5 (µg/m³) & US AQI (Open-Meteo):"), list);
  }

  function renderActionTracker(intel, state, postAction) {
    const typeSel = document.querySelector("#insights-action-type");
    const startBtn = document.querySelector("#insights-action-start");
    const finishBtn = document.querySelector("#insights-action-finish");
    const cancelBtn = document.querySelector("#insights-action-cancel");
    const statusBox = document.querySelector("#insights-action-status");
    if (!typeSel || !startBtn || !finishBtn || !cancelBtn || !statusBox) return;

    if (!typeSel.options.length) {
      ACTION_TYPES.forEach(([val, lbl]) => typeSel.add(new Option(lbl, val)));
    }
    const act = intel?.action || { active: false, recent_visible: false };
    const busy = Boolean(state.actionBusy);
    startBtn.disabled = busy || Boolean(act.active);
    finishBtn.disabled = busy || !act.active;
    cancelBtn.disabled = busy || !act.active;

    if (!act.active && !act.recent_visible) {
      statusBox.replaceChildren(el("p", "context", "No action currently tracked. Start one above when opening windows, running a purifier, or removing an indoor source."));
    } else {
      const wrap = el("div", "action-summary");
      const pills = el("div", "chip-row");
      const outCls = act.target_reached || act.outcome === "Improving" ? "pill pill-ok"
        : (act.outcome === "Worsening" ? "pill pill-high" : "pill pill-mod");
      pills.append(el("span", outCls, act.outcome || "Tracking"));
      pills.append(el("span", "pill", act.active ? "Live in RAM" : "Recent summary"));
      if (act.elapsed_s != null) pills.append(el("span", "pill", `${Math.floor(act.elapsed_s / 60)}m elapsed`));
      if (act.coverage_pct != null) pills.append(el("span", "pill", `Coverage ${act.coverage_pct}%`));
      if (act.confidence) pills.append(el("span", badgeClassForConf(act.confidence), CONF_LABEL[act.confidence] || act.confidence));

      const detailText = [];
      if (act.primary_metric && act.primary_baseline != null && act.primary_current != null) {
        const unit = act.primary_unit === "ug/m3" ? "µg/m³" : (act.primary_unit || "");
        detailText.push(`${act.primary_metric.toUpperCase()}: baseline ${act.primary_baseline} ${unit} → ${act.primary_current} ${unit}`);
      }
      if (act.delta != null) {
        const unit = act.primary_unit === "ug/m3" ? "µg/m³" : (act.primary_unit || "");
        let chg = `Change ${fmtSigned(act.delta, unit, 1)}`;
        if (act.pct_change != null) chg += ` (${fmtSigned(act.pct_change, "%", 1)})`;
        detailText.push(chg);
      }
      if (act.rate_per_min != null) detailText.push(`Rate ${fmtSigned(act.rate_per_min, "/min", 2)}`);
      wrap.append(pills, el("strong", "", act.summary || "Action tracked"), el("p", "context", detailText.join(" · ") || "Waiting for enough indoor samples."));
      if (act.mixed_changes) wrap.append(el("p", "context", "Note: CO₂ and PM moved in opposite directions during this window."));
      statusBox.replaceChildren(wrap);
    }

    startBtn.onclick = () => postAction({ cmd: "start", type: typeSel.value || "vent_start" });
    finishBtn.onclick = () => postAction({ cmd: "finish" });
    cancelBtn.onclick = () => postAction({ cmd: "cancel" });
  }

  function wireTabs(state, rerender) {
    const metricTabs = document.querySelector("#insights-metric-tabs");
    if (metricTabs && !metricTabs.dataset.wired) {
      metricTabs.dataset.wired = "1";
      metricTabs.replaceChildren(...Object.entries(METRIC_META).map(([k, m]) => {
        const b = el("button", `tab-btn${state.intelMetric === k ? " active" : ""}`, m.label);
        b.type = "button";
        b.dataset.metric = k;
        b.onclick = () => {
          state.intelMetric = k;
          rerender(true);
        };
        return b;
      }));
    }
    if (metricTabs) {
      metricTabs.querySelectorAll("button").forEach(b => b.classList.toggle("active", b.dataset.metric === state.intelMetric));
    }
    const hTabs = document.querySelector("#insights-horizon-tabs");
    if (hTabs && !hTabs.dataset.wired) {
      hTabs.dataset.wired = "1";
      [5, 15, 30].forEach(m => {
        const b = el("button", `tab-btn${Number(state.intelHorizon || 15) === m ? " active" : ""}`, `${m} min`);
        b.type = "button";
        b.dataset.horizon = String(m);
        b.onclick = () => {
          state.intelHorizon = m;
          rerender(false);
        };
        hTabs.appendChild(b);
      });
    }
    if (hTabs) {
      hTabs.querySelectorAll("button").forEach(b => b.classList.toggle("active", Number(b.dataset.horizon) === Number(state.intelHorizon || 15)));
    }
  }

  async function postActionCommand(state, payload, onDone) {
    state.actionBusy = true;
    const msg = document.querySelector("#insights-action-feedback");
    if (msg) msg.textContent = "Submitting action update…";
    try {
      const sRes = await fetch("/api/v1/control/session", { cache: "no-store" });
      if (!sRes.ok) throw new Error(`Session HTTP ${sRes.status}`);
      const sJson = await sRes.json();
      if (!sJson?.csrf) throw new Error("Missing CSRF token");
      const res = await fetch("/api/v1/intel/action", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CGDN1-CSRF": sJson.csrf },
        body: JSON.stringify({ ...payload, csrf: sJson.csrf }),
      });
      const out = await res.json().catch(() => ({}));
      if (!res.ok || !out.ok) throw new Error(out.error || `HTTP ${res.status}`);
      if (msg) msg.textContent = "Action state saved in RAM.";
      await onDone();
    } catch (err) {
      if (msg) msg.textContent = `Could not update action (${err.message}).`;
    } finally {
      state.actionBusy = false;
    }
  }

  async function refreshIntel(state, forceMetricHistory) {
    try {
      const res = await fetch("/api/v1/intel", { cache: "no-store" });
      if (res.ok) state.intelData = await res.json();
    } catch { /* keep prior snapshot when temporarily unreachable */ }

    const metric = state.intelMetric || "co2";
    const needHist = forceMetricHistory || !state.intelHistory || state.intelHistoryMetric !== metric ||
      (Date.now() - (state.intelHistoryAt || 0) > 25000);
    if (needHist) {
      try {
        const hRes = await fetch(`/api/v1/history/${encodeURIComponent(metric)}`, { cache: "no-store" });
        if (hRes.ok) {
          const hJson = await hRes.json();
          state.intelHistory = hJson.points || [];
          state.intelHistoryMetric = metric;
          state.intelHistoryAt = Date.now();
        }
      } catch { /* keep prior trace */ }
    }
    window.Cgdn1Shell.safely("Insights", "#insights", () => renderAll(state.lastOverview, state));
  }

  function renderAll(snapshot, state) {
    const intel = state?.intelData || null;
    renderOverviewStrip(intel);
    applyV5Capabilities(state, Boolean(state?.supportsV5Firmware));

    const view = document.querySelector("#insights");
    if (!view || view.hidden) return;
    wireTabs(state, needHist => {
      refreshIntel(state, needHist);
    });
    renderSummaryCard(intel);
    renderMetricChart(intel, state, state.intelHistoryMetric === (state.intelMetric || "co2") ? state.intelHistory : []);
    renderTrendCards(intel, state, metric => {
      state.intelMetric = metric;
      refreshIntel(state, true);
    });
    renderVentilation(intel);
    renderActionTracker(intel, state, payload => postActionCommand(state, payload, () => refreshIntel(state, false)));
  }

  root.Cgdn1Insights = {
    refreshIntel,
    renderAll,
    applyV5Capabilities,
    renderOledAuthBanner,
  };
})(window);
