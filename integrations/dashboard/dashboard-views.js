"use strict";

/* Smart Room Assistant — Shared formatters, Weather/Forecast, Infrastructure, History & Profiles. */
(function (root) {
  const formatTime = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
  const shortTime = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
  const hourTime = new Intl.DateTimeFormat(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" });

  function formatRelativeAge(ts, nowSec) {
    if (ts == null) return "unavailable";
    const now = nowSec || Math.floor(Date.now() / 1000);
    const diff = now - ts;
    if (diff < 0) return `in ${formatDurationSec(-diff)}`;
    if (diff < 10) return "just now";
    if (diff < 60) return `${diff}s ago`;
    if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)}h ${Math.floor((diff % 3600) / 60)}m ago`;
    return `${Math.floor(diff / 86400)}d ago`;
  }

  function formatDurationSec(sec) {
    if (sec < 60) return `${sec}s`;
    if (sec < 3600) return `${Math.floor(sec / 60)}m`;
    if (sec < 86400) return `${Math.floor(sec / 3600)}h ${Math.floor((sec % 3600) / 60)}m`;
    return `${Math.floor(sec / 86400)}d ${Math.floor((sec % 86400) / 3600)}h`;
  }

  function measurement(value, unit, digits = null) {
    if (value == null || !Number.isFinite(Number(value))) return null;
    const num = digits == null ? Number(value) : Number(Number(value).toFixed(digits));
    const formatted = num.toLocaleString(undefined, digits != null ? { minimumFractionDigits: digits, maximumFractionDigits: digits } : undefined);
    return unit ? `${formatted} ${unit}` : formatted;
  }

  function timestamp(record, label, nowSec) {
    if (!record || record.state === "missing") return `${label} unavailable`;
    const exact = formatTime.format(record.sample_at * 1000);
    const rel = formatRelativeAge(record.sample_at, nowSec);
    const state = record.state === "stale" ? "stale · last sample" : "updated";
    return `${label} ${state} ${rel} (${exact})`;
  }

  function renderReadings(id, rows) {
    const el = document.getElementById(id);
    if (!el) return;
    const items = rows.map(([label, value, title]) => {
      const item = document.createElement("div");
      const term = document.createElement("dt");
      const desc = document.createElement("dd");
      term.textContent = label;
      desc.textContent = value ?? "—";
      if (title) desc.title = title;
      item.append(term, desc);
      return item;
    });
    el.replaceChildren(...items);
  }

  function condition(code) {
    if (code == null) return null;
    if (code === 0) return "Clear";
    if (code < 3) return "Partly cloudy";
    if (code === 3) return "Overcast";
    if (code < 50) return "Fog";
    if ([71, 73, 75, 77, 85, 86].includes(code)) return "Snow";
    return code >= 95 ? "Thunderstorm" : "Rain";
  }

  function weatherSymbol(code, daylight) {
    if (code == null) return "weather";
    if (code === 0) return daylight ? "clear-day" : "clear-night";
    if (code < 3) return "partly-cloudy";
    if (code === 3) return "weather";
    if (code < 50) return "fog";
    if ([71, 73, 75, 77, 85, 86].includes(code)) return "snow";
    return code >= 95 ? "thunder" : "rain";
  }

  function aqiCategory(aqi) {
    if (aqi == null) return { label: "Unavailable", tone: "" };
    if (aqi <= 50) return { label: "Good", tone: "ok" };
    if (aqi <= 100) return { label: "Moderate", tone: "warn" };
    if (aqi <= 150) return { label: "Sensitive groups", tone: "warn" };
    if (aqi <= 200) return { label: "Unhealthy", tone: "danger" };
    if (aqi <= 300) return { label: "Very unhealthy", tone: "danger" };
    return { label: "Hazardous", tone: "danger" };
  }

  function formatRate(bps) {
    if (bps == null) return null;
    if (bps < 1024) return `${bps} B/s`;
    if (bps < 1048576) return `${(bps / 1024).toFixed(1)} KB/s`;
    if (bps < 1073741824) return `${(bps / 1048576).toFixed(2)} MB/s`;
    return `${(bps / 1073741824).toFixed(2)} GB/s`;
  }

  function renderWeather(snapshot) {
    const nowSec = snapshot?.generated_at;
    const w = snapshot?.weather?.data;
    const aqi = snapshot?.aqi?.data;
    const fc = snapshot?.forecast?.data;
    const indoor = snapshot?.indoor?.data;

    document.querySelector("#weather-state").textContent = timestamp(snapshot?.weather, "Modeled weather", nowSec);
    document.querySelector("#aqi-state").textContent = timestamp(snapshot?.aqi, "Modeled air quality", nowSec);

    const hIconUse = document.querySelector("#weather-hero-icon use");
    const isDay = new Date().getHours() >= 6 && new Date().getHours() < 19;
    if (hIconUse) hIconUse.setAttribute("href", `/icons.svg#${weatherSymbol(w?.wmo, isDay)}`);
    document.querySelector("#weather-hero-temp").textContent = w ? measurement(w.temp_c, "°C", 1) : "—";
    document.querySelector("#weather-hero-cond").textContent = condition(w?.wmo) || "Unavailable";
    document.querySelector("#weather-hero-meta").textContent = fc?.hi != null && fc?.lo != null
      ? `24h high ${measurement(fc.hi, "°C")} · low ${measurement(fc.lo, "°C")}`
      : (w ? "24h high/low pending" : "");

    renderReadings("weather-readings", [
      ["Humidity (modeled)", measurement(w?.rh, "%", 0)],
      ["Source", w?.src || "—"],
    ]);

    const cat = aqiCategory(aqi?.us_aqi);
    const pill = document.querySelector("#aqi-severity-pill");
    pill.textContent = cat.label;
    pill.dataset.tone = cat.tone;
    renderReadings("aqi-readings", [
      ["US AQI (modeled)", measurement(aqi?.us_aqi, "", 0)],
      ["Category", cat.label],
      ["Outdoor PM2.5", measurement(aqi?.pm25, "µg/m³", 1)],
      ["Outdoor PM10", measurement(aqi?.pm10, "µg/m³", 1)],
    ]);

    const tempDelta = indoor?.temp != null && w?.temp_c != null ? `${(indoor.temp - w.temp_c) >= 0 ? "+" : ""}${(indoor.temp - w.temp_c).toFixed(1)} °C indoors` : "—";
    const pmDelta = indoor?.pm25 != null && aqi?.pm25 != null ? `${(indoor.pm25 - aqi.pm25) >= 0 ? "+" : ""}${(indoor.pm25 - aqi.pm25).toFixed(1)} µg/m³ indoors` : "—";
    renderReadings("comparison", [
      ["Measured indoor PM2.5", measurement(indoor?.pm25, "µg/m³", 0)],
      ["Modeled outdoor PM2.5", measurement(aqi?.pm25, "µg/m³", 1)],
      ["Measured indoor temp", measurement(indoor?.temp, "°C", 1)],
      ["Modeled outdoor temp", measurement(w?.temp_c, "°C", 1)],
      ["PM2.5 difference", pmDelta],
      ["Temperature difference", tempDelta],
    ]);

    renderForecast(snapshot?.forecast, nowSec);
  }

  function renderForecast(record, now) {
    const hours = document.querySelector("#forecast-hours");
    const state = document.querySelector("#forecast-state");
    const summary = document.querySelector("#forecast-summary");
    const chart = document.querySelector("#forecast-trend");
    const range = document.querySelector("#forecast-range");
    const hover = document.querySelector("#forecast-hover");
    const accSummary = document.querySelector("#forecast-accessible-summary");

    hours.replaceChildren();
    hours.hidden = summary.hidden = range.hidden = true;
    chart.replaceChildren();
    chart.setAttribute("hidden", "");
    hover.textContent = "";
    accSummary.textContent = "";

    const data = record?.data;
    if (!data) {
      state.textContent = record?.state === "stale" ? timestamp(record, "Forecast", now) : "Forecast unavailable";
      return;
    }

    const ns = "http://www.w3.org/2000/svg";
    const entries = [];
    const points = [];
    for (let i = 0; i < 24; i++) {
      const ts = data.base + i * 3600;
      const slot = data.hourly.slice(i * 9, i * 9 + 9);
      const item = document.createElement("li");
      const time = document.createElement("time");
      const temperature = document.createElement("strong");
      const label = document.createElement("span");
      time.dateTime = new Date(ts * 1000).toISOString();
      time.textContent = hourTime.format(ts * 1000);
      label.className = "context";
      if (slot === "---------") {
        temperature.textContent = "—";
        label.textContent = "Unavailable";
        item.append(time, temperature, label);
      } else {
        const code = Number(slot.slice(3, 5));
        const daylight = slot[5] === "1";
        const tempC = Number(slot.slice(0, 3)) - 40;
        const rainRaw = slot.slice(6);
        const rain = rainRaw === "---" ? null : Number(rainRaw);
        const icon = document.createElementNS(ns, "svg");
        const use = document.createElementNS(ns, "use");
        icon.setAttribute("aria-hidden", "true");
        use.setAttribute("href", `/icons.svg#${weatherSymbol(code, daylight)}`);
        icon.append(use);
        temperature.textContent = measurement(tempC, "°C");
        label.textContent = condition(code) + (rain === null ? "" : ` · ${rain}% precip`);
        points.push({ slot: i, ts, temperature: tempC, rain, cond: condition(code) });
        item.append(time, icon, temperature, label);
      }
      entries.push(item);
    }
    if (!entries.length) {
      state.textContent = "No forecast hours available";
      return;
    }
    state.textContent = `Open-Meteo modeled forecast · updated ${formatRelativeAge(record.sample_at, now)} (${formatTime.format(record.sample_at * 1000)})`;
    if (data.hi != null && data.lo != null) {
      summary.textContent = `High ${measurement(data.hi, "°C")} · Low ${measurement(data.lo, "°C")}`;
      summary.hidden = false;
    }
    hours.replaceChildren(...entries);
    hours.hidden = false;

    if (points.length < 2) return;
    const temps = points.map(p => p.temperature);
    const low = Math.min(...temps);
    const high = Math.max(...temps);
    const padL = 42, padR = 14, padT = 14, padB = 26;
    const cw = 640 - padL - padR;
    const ch = 176 - padT - padB;
    const xOf = idx => padL + (idx * cw) / 23;
    const yOf = val => high === low ? padT + ch / 2 : padT + ch - ((val - low) * ch) / (high - low);

    for (const frac of [0, 0.5, 1]) {
      const val = low + (high - low) * frac;
      const y = yOf(val);
      const gl = document.createElementNS(ns, "line");
      gl.setAttribute("class", "chart-grid");
      gl.setAttribute("x1", padL);
      gl.setAttribute("x2", padL + cw);
      gl.setAttribute("y1", y.toFixed(1));
      gl.setAttribute("y2", y.toFixed(1));
      const lbl = document.createElementNS(ns, "text");
      lbl.setAttribute("class", "chart-axis");
      lbl.setAttribute("x", padL - 6);
      lbl.setAttribute("y", (y + 3).toFixed(1));
      lbl.setAttribute("text-anchor", "end");
      lbl.textContent = `${Math.round(val)}°C`;
      chart.append(gl, lbl);
    }
    for (const idx of [0, 6, 12, 18, 23]) {
      const ts = data.base + idx * 3600;
      const xl = document.createElementNS(ns, "text");
      xl.setAttribute("class", "chart-axis");
      xl.setAttribute("x", xOf(idx).toFixed(1));
      xl.setAttribute("y", "168");
      xl.setAttribute("text-anchor", idx === 0 ? "start" : idx === 23 ? "end" : "middle");
      xl.textContent = shortTime.format(ts * 1000);
      chart.append(xl);
    }
    for (const p of points) {
      if (!p.rain) continue;
      const barH = (p.rain / 100) * (ch * 0.55);
      const bar = document.createElementNS(ns, "rect");
      bar.setAttribute("class", "forecast-rain");
      bar.setAttribute("x", (xOf(p.slot) - 6).toFixed(1));
      bar.setAttribute("width", "12");
      bar.setAttribute("y", (padT + ch - barH).toFixed(1));
      bar.setAttribute("height", barH.toFixed(1));
      chart.append(bar);
    }
    const line = document.createElementNS(ns, "path");
    line.setAttribute("fill", "none");
    line.setAttribute("d", points.map((p, idx) => `${idx && points[idx - 1].slot + 1 === p.slot ? "L" : "M"}${xOf(p.slot).toFixed(1)} ${yOf(p.temperature).toFixed(1)}`).join(" "));
    chart.append(line);

    const inspectAt = clientX => {
      const rect = chart.getBoundingClientRect();
      const relX = ((clientX - rect.left) / rect.width) * 640;
      const slotGuess = ((relX - padL) / cw) * 23;
      let best = points[0], bestDist = Infinity;
      for (const p of points) {
        const dist = Math.abs(p.slot - slotGuess);
        if (dist < bestDist) { bestDist = dist; best = p; }
      }
      hover.textContent = `${hourTime.format(best.ts * 1000)}: ${best.temperature} °C · ${best.cond}${best.rain != null ? ` · ${best.rain}% precip` : ""}`;
    };
    chart.onmousemove = ev => inspectAt(ev.clientX);
    chart.ontouchstart = ev => { if (ev.touches[0]) inspectAt(ev.touches[0].clientX); };
    chart.ontouchmove = ev => { if (ev.touches[0]) inspectAt(ev.touches[0].clientX); };
    chart.removeAttribute("hidden");
    range.textContent = `${low} to ${high} °C · Shaded bars show precipitation probability (0–100%) · Tap or hover chart to inspect`;
    range.hidden = false;
    accSummary.textContent = `24-hour forecast spans ${low}°C to ${high}°C across ${points.length} available hours.`;
  }

  function renderTransmission(record, nowSec) {
    const card = document.querySelector("#infra-transmission");
    const badge = document.querySelector("#transmission-badge");
    const state = document.querySelector("#transmission-state");
    const wrap = document.querySelector("#transmission-progress-wrap");
    const fill = document.querySelector("#transmission-progress-fill");
    const barText = document.querySelector("#transmission-progress-text");
    const headline = document.querySelector("#transmission-summary-line");
    const idleDetails = document.querySelector("#transmission-idle-details");
    if (!card) return;

    const data = record?.data;
    const kind = !record || record.state === "missing" ? "missing"
      : record.state === "stale" ? "stale"
      : data?.avail ? "available" : data?.err === "auth_failed" ? "auth_failed" : "unavailable";
    card.dataset.state = kind;
    badge.textContent = { available: data?.active > 0 ? "Active" : "Idle", unavailable: "Unavailable", auth_failed: "Auth error", stale: "Stale", missing: "Missing" }[kind];
    state.textContent = timestamp(record, "Transmission", nowSec);

    const recent = !data ? "—"
      : data.last_event === "completed" ? `Completed ${formatRelativeAge(data.last_event_ts, nowSec)}`
      : data.last_event === "failed" ? `Failed ${formatRelativeAge(data.last_event_ts, nowSec)}`
      : "None recorded";

    if (!data || !data.avail) {
      wrap.hidden = true;
      idleDetails.hidden = true;
      headline.textContent = kind === "stale" ? "Telemetry stale — waiting for the collector."
        : data?.err === "auth_failed" ? "Transmission RPC authentication failed."
        : "Transmission daemon unavailable or unreachable.";
      renderReadings("transmission-readings", [["Service", badge.textContent], ["Recent event", recent]]);
      return;
    }

    const active = data.active > 0 || data.queued > 0;
    const showProgress = active && data.progress != null;
    wrap.hidden = !showProgress;
    if (showProgress) {
      fill.setAttribute("width", String(Math.max(0, Math.min(100, data.progress))));
      barText.textContent = `${data.progress}%`;
    }

    if (active) {
      idleDetails.hidden = true;
      headline.textContent = `${data.active} active · ${data.queued} queued${data.failed > 0 ? ` · ${data.failed} failed` : ""}`;
      renderReadings("transmission-readings", [
        ["Download rate", formatRate(data.down_bps)],
        ["Upload rate", formatRate(data.up_bps)],
        ["Failed tasks", String(data.failed)],
        ["Recent event", recent, data.last_event_ts ? formatTime.format(data.last_event_ts * 1000) : ""],
      ]);
    } else {
      headline.textContent = data.failed > 0 ? `Idle · ${data.failed} failed transfer(s) in queue` : "Idle — no active or queued transfers.";
      renderReadings("transmission-readings", [
        ["Status", "Available (idle)"],
        ["Recent event", recent, data.last_event_ts ? formatTime.format(data.last_event_ts * 1000) : ""],
      ]);
      idleDetails.hidden = false;
      renderReadings("transmission-extra", [
        ["Active / Queued", `${data.active} / ${data.queued}`],
        ["Rates (Down / Up)", `${formatRate(data.down_bps)} / ${formatRate(data.up_bps)}`],
        ["Failed", String(data.failed)],
        ["Last event timestamp", data.last_event_ts ? formatTime.format(data.last_event_ts * 1000) : "None"],
      ]);
    }
  }

  function renderNas(record, nowSec) {
    const card = document.querySelector("#infra-nas");
    const badge = document.querySelector("#nas-badge");
    const state = document.querySelector("#nas-state");
    const wrap = document.querySelector("#nas-progress-wrap");
    const svg = document.querySelector("#nas-capacity-svg");
    const fill = document.querySelector("#nas-capacity-fill");
    const barText = document.querySelector("#nas-progress-text");
    const capNote = document.querySelector("#nas-capacity-note");
    if (!card) return;

    const data = record?.data;
    const kind = !record || record.state === "missing" ? "missing"
      : record.state === "stale" ? "stale"
      : !data.mounted || !data.disk_ok || data.smart === "failed" || (data.used_pct != null && data.used_pct >= 95) ? "fault"
      : data.used_pct != null && data.used_pct >= 85 ? "warning"
      : data.power === "standby" ? "standby" : "healthy";
    card.dataset.state = kind;
    badge.textContent = {
      healthy: "Healthy", standby: "Standby (normal)", warning: "High usage",
      fault: data?.used_pct >= 95 && data?.mounted && data?.disk_ok && data?.smart !== "failed" ? "Critical" : "Fault",
      stale: "Stale", missing: "Missing",
    }[kind];
    state.textContent = timestamp(record, "NAS feed", nowSec);

    const showCap = Boolean(data?.mounted && data.used_pct != null);
    wrap.hidden = !showCap;
    if (showCap) {
      fill.setAttribute("width", String(Math.max(0, Math.min(100, data.used_pct))));
      svg.dataset.tone = data.used_pct >= 95 ? "danger" : data.used_pct >= 85 ? "warn" : "ok";
      barText.textContent = `${data.used_pct}% used${data.power === "standby" ? " (cached while in standby)" : ""}`;
      const estUsed = data.total_gb - data.avail_gb;
      const pctUsedGb = Math.round((data.used_pct / 100) * data.total_gb);
      const reservedGb = Math.max(0, estUsed - pctUsedGb);
      capNote.textContent = `Total ${data.total_gb.toLocaleString()} GiB · Available ${data.avail_gb.toLocaleString()} GiB · ~${reservedGb.toLocaleString()} GiB filesystem reserved`;
    }

    const powerLabels = { active: "Active", standby: "Standby (normal idle)", unknown: "Unknown", unavailable: "Unavailable" };
    const smartLabels = { passed: "Passed", failed: "Failed", unavailable: "Unavailable", unknown: "Unknown" };
    renderReadings("nas-readings", [
      ["Mount & identity", !data ? "—" : data.mounted ? (data.disk_ok ? "Mounted · Verified" : "Mounted · Mismatch!") : "Unmounted"],
      ["Disk power", !data ? "—" : powerLabels[data.power]],
      ["SMART health", !data ? "—" : `${smartLabels[data.smart]}${data.last_smart_ts ? ` (${formatRelativeAge(data.last_smart_ts, nowSec)})` : ""}`],
      ["Free capacity", data?.avail_gb != null ? `${data.avail_gb.toLocaleString()} GiB free` : "—"],
    ]);
    renderReadings("nas-freshness", [
      ["Feed updated", record?.sample_at ? formatTime.format(record.sample_at * 1000) : "—"],
      ["Capacity measured", data?.last_cap_ts ? `${formatRelativeAge(data.last_cap_ts, nowSec)} (${formatTime.format(data.last_cap_ts * 1000)})` : "Unavailable"],
      ["Last SMART check", data?.last_smart_ts ? `${formatRelativeAge(data.last_smart_ts, nowSec)} (${formatTime.format(data.last_smart_ts * 1000)})` : "Unavailable"],
      ["Recent event", data?.last_event ? `${data.last_event} (${formatTime.format(data.last_event_ts * 1000)})` : "None recorded"],
    ]);
  }

  function renderBackup(record, nowSec) {
    const card = document.querySelector("#infra-backup");
    const badge = document.querySelector("#backup-badge");
    const state = document.querySelector("#backup-state");
    const expl = document.querySelector("#backup-explanation");
    const chips = document.querySelector("#backup-router-chips");
    if (!card) return;

    const data = record?.data;
    const kind = !record || record.state === "missing" ? "missing"
      : record.state === "stale" ? "stale"
      : data.state;
    card.dataset.state = kind;
    const labels = {
      completed: "Completed", failed: "Failed", running: "Running",
      overdue: "Overdue", unknown: "Awaiting run", stale: "Stale", missing: "Missing",
    };
    badge.textContent = labels[kind] ?? "Unknown";
    state.textContent = timestamp(record, "Backup monitor", nowSec);

    if (!data) {
      expl.textContent = "Backup status feed is unavailable or stale.";
      renderReadings("backup-readings", []);
      chips.replaceChildren();
      return;
    }

    expl.textContent = data.state === "unknown"
      ? "Awaiting the first configured backup run."
      : data.state === "completed" ? `Last run succeeded across ${data.r_ok ?? "?"}/${data.r_total ?? "?"} routers.`
      : data.state === "running" ? "Weekly router backup is currently running."
      : data.state === "overdue" ? "Expected weekly backup run is overdue."
      : "Last backup attempt reported failures.";

    renderReadings("backup-readings", [
      ["Last success", data.last_success_ts ? formatRelativeAge(data.last_success_ts, nowSec) : "None recorded", data.last_success_ts ? formatTime.format(data.last_success_ts * 1000) : ""],
      ["Last attempt", data.last_attempt_ts ? formatRelativeAge(data.last_attempt_ts, nowSec) : "None recorded", data.last_attempt_ts ? formatTime.format(data.last_attempt_ts * 1000) : ""],
      ["Duration", data.duration_s != null ? `${data.duration_s} s` : "—"],
      ["Next expected run", data.next_ts ? `${formatRelativeAge(data.next_ts, nowSec)} (${formatTime.format(data.next_ts * 1000)})` : "—"],
    ]);

    if (data.routers) {
      const items = data.routers.split(",").map(tok => {
        const [id, st] = tok.split(":");
        const span = document.createElement("span");
        span.className = "pill";
        span.dataset.tone = st === "ok" ? "ok" : st === "fail" ? "danger" : "warn";
        span.textContent = `${id.toUpperCase()}: ${st.toUpperCase()}`;
        return span;
      });
      chips.replaceChildren(...items);
    } else {
      chips.replaceChildren();
    }
  }

  function renderNetwork(netRecord, rtrRecord, nowSec, labels) {
    const card = document.querySelector("#infra-network");
    const badge = document.querySelector("#network-badge");
    const state = document.querySelector("#network-state");
    const rtrRows = document.querySelector("#network-router-rows");
    const svcChips = document.querySelector("#network-services");
    const trafficNote = document.querySelector("#network-traffic-note");
    if (!card) return;

    const n = netRecord?.data, r = rtrRecord?.data;
    const fresh = netRecord?.state === "fresh";
    const hasFault = fresh && (n.err === "partial" || n.err === "unavailable" || n.restarted || n.svc_down > 0 || (r && r.online < r.total && !n.maint));
    const kind = !netRecord || netRecord.state === "missing" ? "missing"
      : netRecord.state === "stale" ? "stale"
      : n.maint ? "warning"
      : hasFault ? "fault" : "healthy";
    card.dataset.state = kind;
    badge.textContent = { healthy: "Healthy", warning: "Maintenance", fault: "Attention", stale: "Stale", missing: "Missing" }[kind];
    state.textContent = timestamp(netRecord, "Network monitor", nowSec);

    if (r) {
      const rows = [1, 2, 3, 4].map(idx => {
        const st = r[`r${idx}`];
        const ms = r[`r${idx}_ms`];
        const f = r[`r${idx}_f`];
        const row = document.createElement("div");
        row.className = "router-row";
        const name = document.createElement("strong");
        name.textContent = labels?.[idx - 1] || `Router ${idx}`;
        const reach = document.createElement("span");
        reach.className = "pill";
        reach.dataset.tone = st === "ok" ? "ok" : st === "down" ? "danger" : "warn";
        reach.textContent = st === "ok" ? (idx === 3 ? "Reachable + health OK" : "Reachable") : st === "down" ? "Unreachable" : st.toUpperCase();
        const lat = document.createElement("span");
        lat.className = "context";
        lat.textContent = ms != null ? `${ms} ms` : "— ms";
        const fails = document.createElement("span");
        fails.className = "context";
        fails.textContent = f > 0 ? `${f} fail(s)` : "0 fails";
        row.append(name, reach, lat, fails);
        return row;
      });
      rtrRows.replaceChildren(...rows);
    } else {
      rtrRows.replaceChildren();
    }

    if (n) {
      const chips = [
        ["Gateway", n.gw, n.gw === "ok" ? "ok" : n.gw === "down" ? "danger" : "warn"],
        ["Internet", n.inet, n.inet === "ok" ? "ok" : n.inet === "down" ? "danger" : "warn"],
        ["DNS", n.dns, n.dns === "ok" ? "ok" : n.dns === "down" ? "danger" : "warn"],
        ["MQTT", n.mqtt, n.mqtt === "ok" ? "ok" : "warn"],
        ["Tailscale", n.ts_online ? "Online" : n.ts_state, n.ts_online ? "ok" : "warn"],
        ["Services", n.svc_down === 0 ? "All active" : `${n.svc_down} down`, n.svc_down === 0 ? "ok" : "danger"],
      ].map(([k, v, tone]) => {
        const span = document.createElement("span");
        span.className = "pill";
        span.dataset.tone = tone;
        span.textContent = `${k}: ${String(v).toUpperCase()}`;
        return span;
      });
      svcChips.replaceChildren(...chips);

      const trafficVal = (n.rx_kbs != null && n.tx_kbs != null)
        ? `↓ ${n.rx_kbs.toFixed(1)} · ↑ ${n.tx_kbs.toFixed(1)} KB/s`
        : "Collecting baseline";
      renderReadings("network-hardware", [
        ["CPU load (1m)", n.load != null ? n.load.toFixed(2) : "—"],
        ["Memory used", n.ram_pct != null ? `${n.ram_pct}% (${n.ram_mb ?? "--"} MiB avail)` : "—"],
        ["Collector host temperature", n.temp_c != null ? `${n.temp_c} °C` : "—"],
        ["Uptime", `${formatDurationSec(n.up_s ?? 0)}${n.restarted ? " (unexpected restart!)" : n.maint ? " (maintenance)" : ""}`],
      ]);
      trafficNote.textContent = `Interface ${n.iface} traffic (LAN bridge — not internet bandwidth): ${trafficVal}`;
      renderReadings("network-diagnostics", [
        ["Monitored routers", r ? `${r.online} / ${r.total} reachable` : "—"],
        ["Monitor error flag", n.err || "None"],
        ["Tailscale daemon", `${n.ts_state} (${n.ts_online ? "peer online" : "offline"})`],
        ["Unexpected restart", n.restarted ? "Yes (outside maintenance)" : "No"],
      ]);
    } else {
      svcChips.replaceChildren();
      renderReadings("network-hardware", []);
      trafficNote.textContent = "";
      renderReadings("network-diagnostics", []);
    }
  }

  function renderInfraSummary(snapshot) {
    const tx = snapshot?.transmission, nas = snapshot?.nas, bkp = snapshot?.backup, net = snapshot?.network, rtr = snapshot?.routers;
    const items = [
      ["Downloads", tx?.state !== "fresh" ? "Unavailable" : (!tx.data?.avail ? "Error" : tx.data.active ? `${tx.data.active} active` : "Idle"),
        tx?.state === "fresh" && tx.data?.avail ? "available" : (tx?.state === "stale" ? "stale" : "unavailable")],
      ["NAS", nas?.state !== "fresh" ? "Unavailable" : (!nas.data?.mounted ? "Unmounted" : !nas.data?.disk_ok ? "Mismatch" : nas.data.power === "standby" ? `Standby (${nas.data.used_pct ?? "--"}%)` : `${nas.data.used_pct ?? "--"}% · ${nas.data.avail_gb ?? "--"}G free`),
        nas?.state !== "fresh" ? "stale" : (!nas.data?.mounted || !nas.data?.disk_ok || nas.data?.smart === "failed" ? "fault" : nas.data?.used_pct >= 85 ? "warning" : nas.data?.power === "standby" ? "standby" : "available")],
      ["Backups", bkp?.state !== "fresh" ? "Unavailable" : (bkp.data?.state === "completed" ? `${bkp.data.r_ok}/${bkp.data.r_total} OK` : bkp.data?.state === "unknown" ? "Awaiting run" : bkp.data?.state ?? "Unknown"),
        bkp?.state !== "fresh" ? "stale" : (bkp.data?.state === "failed" ? "failed" : bkp.data?.state === "overdue" ? "overdue" : "available")],
      ["Network", net?.state !== "fresh" ? "Unavailable" : (net.data?.maint ? "Maintenance" : rtr?.data ? `${rtr.data.online}/${rtr.data.total} routers · WAN ${net.data?.inet?.toUpperCase()}` : "OK"),
        net?.state !== "fresh" ? "stale" : (net.data?.err ? "fault" : net.data?.maint ? "warning" : "available")],
    ];
    for (const id of ["#overview-infra", "#infra-overall-summary"]) {
      const host = document.querySelector(id);
      if (!host) continue;
      host.replaceChildren(...items.map(([name, text, st]) => {
        const a = document.createElement("a");
        a.className = "infra-chip";
        a.href = "#infrastructure";
        a.dataset.state = st;
        const lbl = document.createElement("strong");
        lbl.textContent = name;
        const val = document.createElement("span");
        val.textContent = text;
        a.append(lbl, val);
        return a;
      }));
    }
    const overallText = document.querySelector("#infra-overall-text");
    if (overallText) {
      const issues = items.filter(([, , st]) => ["fault", "failed", "unavailable", "warning", "stale", "overdue"].includes(st));
      overallText.textContent = issues.length ? `${issues.length} subsystem(s) need attention or are unavailable.` : "All monitored subsystems are healthy or in normal standby.";
    }
  }

  let lastHistoryRequest = 0;
  async function refreshHistory(metricEl, settings) {
    const request = ++lastHistoryRequest;
    const series = metricEl.value;
    const status = document.querySelector("#history-state");
    const range = document.querySelector("#history-range");
    const hover = document.querySelector("#history-hover");
    const chart = document.querySelector("#history-chart");
    try {
      const response = await fetch(`/api/v1/history/${series}`, { cache: "no-store", signal: AbortSignal.timeout(5000) });
      if (!response.ok) throw new Error("History unavailable");
      const result = await response.json();
      if (request !== lastHistoryRequest) return;
      const points = result.points.filter(([t, v]) => Number.isFinite(t) && Number.isFinite(v));
      chart.replaceChildren();
      chart.toggleAttribute("hidden", points.length < 2);
      range.textContent = "";
      hover.textContent = "";
      status.textContent = !result.available ? "This series is unavailable from the current device"
        : points.length < 2 ? "Collecting samples" : `${points.length} recorded samples`;
      if (points.length < 2) return;
      const units = { co2: "ppm", pm25: "µg/m³", pm10: "µg/m³", temp: "°C", rh: "%", outdoor_temp: "°C", outdoor_pm25: "µg/m³", outdoor_pm10: "µg/m³" };
      const threshMap = { co2: settings?.co2_thresh || 1000, pm25: settings?.pm25_thresh || 25, outdoor_pm25: 25 };
      const first = points[0][0], last = points.at(-1)[0];
      const values = points.map(p => p[1]);
      let lower = Math.min(...values), upper = Math.max(...values);
      if (threshMap[series] && threshMap[series] >= lower * 0.8 && threshMap[series] <= upper * 1.2) {
        lower = Math.min(lower, threshMap[series]);
        upper = Math.max(upper, threshMap[series]);
      }
      const padL = 44, padR = 12, padT = 12, padB = 26, cw = 640 - padL - padR, ch = 168 - padT - padB;
      const gap = series.startsWith("outdoor_") ? 7200 : 180;
      const ns = "http://www.w3.org/2000/svg";
      const yOf = val => upper === lower ? padT + ch / 2 : padT + ch - (val - lower) * ch / (upper - lower);
      const xOf = t => padL + (t - first) * cw / Math.max(last - first, 1);

      for (const frac of [0, 0.5, 1]) {
        const val = lower + (upper - lower) * frac;
        const y = yOf(val);
        const gl = document.createElementNS(ns, "line");
        gl.setAttribute("class", "chart-grid");
        gl.setAttribute("x1", padL); gl.setAttribute("x2", padL + cw);
        gl.setAttribute("y1", y.toFixed(1)); gl.setAttribute("y2", y.toFixed(1));
        const lbl = document.createElementNS(ns, "text");
        lbl.setAttribute("class", "chart-axis");
        lbl.setAttribute("x", padL - 4); lbl.setAttribute("y", (y + 3).toFixed(1));
        lbl.setAttribute("text-anchor", "end");
        lbl.textContent = series === "temp" || series === "outdoor_temp" ? val.toFixed(1) : Math.round(val);
        chart.append(gl, lbl);
      }
      if (threshMap[series] && threshMap[series] >= lower && threshMap[series] <= upper) {
        const ty = yOf(threshMap[series]);
        const tl = document.createElementNS(ns, "line");
        tl.setAttribute("class", "chart-thresh");
        tl.setAttribute("x1", padL); tl.setAttribute("x2", padL + cw);
        tl.setAttribute("y1", ty.toFixed(1)); tl.setAttribute("y2", ty.toFixed(1));
        chart.append(tl);
      }
      for (const [frac, anchor] of [[0, "start"], [0.5, "middle"], [1, "end"]]) {
        const t = first + (last - first) * frac;
        const xl = document.createElementNS(ns, "text");
        xl.setAttribute("class", "chart-axis");
        xl.setAttribute("x", xOf(t).toFixed(1)); xl.setAttribute("y", 160);
        xl.setAttribute("text-anchor", anchor);
        xl.textContent = shortTime.format(t * 1000);
        chart.append(xl);
      }
      const path = document.createElementNS(ns, "path");
      path.setAttribute("d", points.map(([t, v], i) => `${i === 0 || t - points[i - 1][0] > gap ? "M" : "L"}${xOf(t).toFixed(1)} ${yOf(v).toFixed(1)}`).join(" "));
      path.setAttribute("fill", "none");
      chart.append(path);
      const inspect = clientX => {
        const rect = chart.getBoundingClientRect();
        const relX = ((clientX - rect.left) / rect.width) * 640;
        const targetT = first + ((relX - padL) / cw) * (last - first);
        let best = points[0], bestDist = Infinity;
        for (const p of points) {
          const d = Math.abs(p[0] - targetT);
          if (d < bestDist) { bestDist = d; best = p; }
        }
        hover.textContent = `${shortTime.format(best[0] * 1000)}: ${measurement(best[1], units[series])}`;
      };
      chart.onmousemove = ev => inspect(ev.clientX);
      chart.ontouchstart = ev => { if (ev.touches[0]) inspect(ev.touches[0].clientX); };
      range.textContent = `${measurement(lower, units[series])} to ${measurement(upper, units[series])} · ${formatTime.format(first * 1000)} to ${formatTime.format(last * 1000)}`;
      chart.setAttribute("aria-label", `${metricEl.selectedOptions[0].text} trend. ${range.textContent}`);
    } catch {
      if (request !== lastHistoryRequest) return;
      chart.setAttribute("hidden", "");
      range.textContent = "";
      hover.textContent = "";
      status.textContent = "History unavailable";
    }
  }

  const PROFILE_KEY = "cgdn1-dashboard-profiles-v1";
  const cloneObj = o => JSON.parse(JSON.stringify(o));
  const eqObj = (a, b) => JSON.stringify(a) === JSON.stringify(b);

  function loadProfiles() {
    try {
      const raw = localStorage.getItem(PROFILE_KEY);
      const list = raw ? JSON.parse(raw) : [];
      return Array.isArray(list) ? list : [];
    } catch { return []; }
  }
  function saveProfiles(list) {
    localStorage.setItem(PROFILE_KEY, JSON.stringify(list));
  }

  function wireConfigAndProfiles(ctx) {
    let pendingImport = null;
    const exportConfigObject = () => ({
      schema: "cgdn1-dashboard-config-v1",
      exported_at: new Date().toISOString(),
      fw: ctx.getFw() || "0.4.0",
      capabilities: { v4: ctx.isV4(), smart: ctx.isSmart() },
      pages: cloneObj(ctx.draft.pages),
      display: cloneObj(ctx.draft.display),
      settings: cloneObj(ctx.draft.settings),
      lighting: cloneObj(ctx.draft.lighting),
    });

    const validateImportedConfig = obj => {
      if (!obj || typeof obj !== "object" || obj.schema !== "cgdn1-dashboard-config-v1") {
        return { ok: false, error: "Unsupported schema. Expected cgdn1-dashboard-config-v1." };
      }
      if (!obj.pages || !Array.isArray(obj.pages.order) || !obj.display || !obj.settings) {
        return { ok: false, error: "Missing required pages, display, or settings blocks." };
      }
      const expectedLen = ctx.isV4() ? 14 : 10;
      if (obj.pages.order.length !== expectedLen) {
        return { ok: false, error: `Page count mismatch: exported ${obj.pages.order.length} pages, active firmware expects ${expectedLen}.` };
      }
      const errs = root.Cgdn1Pages.validatePagesDraft(obj.pages, ctx.isSmart());
      if (errs.length) return { ok: false, error: errs[0] };
      const s = obj.settings;
      if (s.pm25_thresh < 15 || s.pm25_thresh > 50 || s.co2_thresh < 800 || s.co2_thresh > 1400 ||
          s.dim_after < 0 || s.dim_after > 30 || s.sleep_after < 0 || s.sleep_after > 60) {
        return { ok: false, error: "Settings thresholds or timers are out of firmware-supported bounds." };
      }
      const diffs = [];
      if (!eqObj(obj.pages, ctx.draft.pages)) diffs.push("Pages & layouts (order, visibility, or targets)");
      if (!eqObj(obj.display, ctx.draft.display)) diffs.push("Display (clock style, rotation, or longevity)");
      if (!eqObj(obj.settings, ctx.draft.settings)) diffs.push("Settings (thresholds, timers, night schedule, or notifications)");
      if (obj.lighting && !eqObj(obj.lighting, ctx.draft.lighting)) diffs.push("Lighting (LED mode, scale, or color)");
      return { ok: true, config: obj, diffs };
    };

    const renderProfiles = () => {
      const listEl = document.querySelector("#profile-list");
      if (!listEl) return;
      const profiles = loadProfiles();
      if (!profiles.length) {
        const empty = document.createElement("li");
        empty.className = "context";
        empty.textContent = "No browser-local profiles saved yet.";
        listEl.replaceChildren(empty);
        return;
      }
      listEl.replaceChildren(...profiles.map((prof, idx) => {
        const li = document.createElement("li");
        const name = document.createElement("strong");
        name.textContent = prof.name;
        const btns = document.createElement("div");
        btns.className = "btn-row";
        const loadBtn = document.createElement("button");
        loadBtn.type = "button";
        loadBtn.className = "btn-secondary btn-sm";
        loadBtn.textContent = "Load to draft";
        loadBtn.onclick = () => {
          const res = validateImportedConfig(prof.data);
          const out = document.querySelector("#cfg-io-status");
          if (!res.ok) { out.textContent = res.error; return; }
          ctx.applyImportedDraft(res.config);
          out.textContent = `Loaded profile "${prof.name}" into drafts. Review and Apply on each tab.`;
        };
        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "btn-ghost";
        delBtn.textContent = "Delete";
        delBtn.onclick = () => {
          const next = loadProfiles();
          next.splice(idx, 1);
          saveProfiles(next);
          renderProfiles();
        };
        btns.append(loadBtn, delBtn);
        li.append(name, btns);
        return li;
      }));
    };

    const reviewImportJson = raw => {
      const out = document.querySelector("#cfg-io-status"), box = document.querySelector("#cfg-import-review");
      try {
        const res = validateImportedConfig(JSON.parse(raw));
        if (!res.ok) { box.hidden = true; pendingImport = null; out.textContent = `Import rejected: ${res.error}`; return; }
        pendingImport = res.config;
        document.querySelector("#cfg-import-summary").textContent = `Valid configuration (exported from v${res.config.fw}). ${res.diffs.length ? "Changes to load into draft:" : "Matches your current draft."}`;
        document.querySelector("#cfg-import-diff").replaceChildren(...res.diffs.map(d => { const li = document.createElement("li"); li.textContent = d; return li; }));
        box.hidden = false; out.textContent = "";
      } catch {
        box.hidden = true; pendingImport = null; out.textContent = "Invalid JSON syntax.";
      }
    };

    document.querySelector("#cfg-export").onclick = () => {
      const blob = new Blob([JSON.stringify(exportConfigObject(), null, 2)], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `cgdn1-config-${new Date().toISOString().slice(0, 10)}.json`;
      a.click();
      URL.revokeObjectURL(a.href);
      document.querySelector("#cfg-io-status").textContent = "Exported preferences (no credentials or private URLs included).";
    };
    document.querySelector("#cfg-import-file").onchange = async ev => {
      const file = ev.target.files?.[0];
      if (!file) return;
      reviewImportJson(await file.text());
      ev.target.value = "";
    };
    document.querySelector("#cfg-import-parse").onclick = () => reviewImportJson(document.querySelector("#cfg-import-text").value);
    document.querySelector("#cfg-import-load").onclick = () => {
      if (!pendingImport) return;
      ctx.applyImportedDraft(pendingImport);
      document.querySelector("#cfg-import-review").hidden = true;
      document.querySelector("#cfg-io-status").textContent = "Imported configuration loaded into drafts. Review and Apply on each tab.";
      pendingImport = null;
    };
    document.querySelector("#cfg-import-cancel").onclick = () => { pendingImport = null; document.querySelector("#cfg-import-review").hidden = true; };
    document.querySelector("#profile-save").onclick = () => {
      const inp = document.querySelector("#profile-name"), name = inp.value.trim(), out = document.querySelector("#cfg-io-status");
      if (!name) { out.textContent = "Enter a profile name first."; return; }
      const list = loadProfiles().filter(p => p.name !== name);
      list.unshift({ name, data: exportConfigObject() });
      saveProfiles(list.slice(0, 12));
      inp.value = "";
      renderProfiles();
      out.textContent = `Saved browser-local profile "${name}".`;
    };
    renderProfiles();
  }

  root.Cgdn1Views = {
    formatTime, shortTime, hourTime, formatRelativeAge, formatDurationSec, measurement, timestamp,
    renderReadings, aqiCategory, renderWeather, renderForecast, renderTransmission, renderNas,
    renderBackup, renderNetwork, renderInfraSummary, refreshHistory, wireConfigAndProfiles,
  };
})(window);
