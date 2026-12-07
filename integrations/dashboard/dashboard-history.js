"use strict";

/* Smart Room Assistant — historical analytics over the Router's bounded half-hour rollups.
   Everything above bind() is pure so host tests can execute it. */
(function (root) {
  const METRICS = {
    co2: { index: 2, label: "CO₂", unit: "ppm", levels: [800, 1000, 1200, 1400], compare: "≥", digits: 0, step: 50 },
    pm25: { index: 3, label: "PM2.5", unit: "µg/m³", levels: [15, 25, 35, 50], compare: ">", digits: 1, step: 3 },
    temp: { index: 4, label: "Temperature", unit: "°C", levels: null, digits: 1, step: 0.5 },
    rh: { index: 5, label: "Humidity", unit: "%", levels: null, digits: 0, step: 3 },
    pm1: { index: 7, label: "PM1.0", unit: "µg/m³", levels: null, digits: 1, step: 3 },
    pm10: { index: 8, label: "PM10", unit: "µg/m³", levels: null, digits: 1, step: 5 },
    out_temp: { outdoor: 0, label: "Outdoor temperature (modeled)", unit: "°C", levels: null, digits: 1, step: 1 },
    out_rh: { outdoor: 1, label: "Outdoor humidity (modeled)", unit: "%", levels: null, digits: 0, step: 5 },
    out_pm25: { outdoor: 2, label: "Outdoor PM2.5 (modeled)", unit: "µg/m³", levels: null, digits: 1, step: 5 },
    out_pm10: { outdoor: 3, label: "Outdoor PM10 (modeled)", unit: "µg/m³", levels: null, digits: 1, step: 8 },
    out_aqi: { outdoor: 4, label: "Outdoor US AQI (modeled)", unit: "AQI", levels: null, digits: 0, step: 10 },
  };
  const NAMES = Object.keys(METRICS);
  // Same fallback as router/history_report.uc, used when the server reports no windows.
  const DEFAULT_WINDOWS = { day: ["00:00", "00:00"], night: ["22:00", "07:00"] };

  function decodeStat(raw, levels) {
    if (!Array.isArray(raw) || raw.length !== (levels ? 8 : 4) || !raw.every(Number.isFinite) || raw[0] < 1) return null;
    return { n: raw[0], min: raw[1] / 10, max: raw[2] / 10, sum: raw[3] / 10, above: levels ? raw.slice(4) : null };
  }

  function decodeRows(rows) {
    const seen = new Map();
    for (const row of Array.isArray(rows) ? rows : []) {
      if (!Array.isArray(row) || row.length !== 10 || !Number.isSafeInteger(row[0])) continue;
      const out = { t: row[0], n: row[1], heap: Number.isFinite(row[6]) ? row[6] : null };
      for (const name of NAMES) {
        const m = METRICS[name];
        out[name] = decodeStat(m.outdoor === undefined ? row[m.index] : row[9]?.[m.outdoor], m.levels);
      }
      seen.set(out.t, out);
    }
    return [...seen.values()].sort((a, b) => a.t - b.t);
  }

  function combine(rows, name) {
    let out = null;
    for (const row of rows) {
      const s = row[name];
      if (!s) continue;
      if (!out) out = { n: 0, min: s.min, max: s.max, sum: 0, above: s.above ? s.above.map(() => 0) : null };
      out.n += s.n;
      out.sum += s.sum;
      out.min = Math.min(out.min, s.min);
      out.max = Math.max(out.max, s.max);
      if (s.above) s.above.forEach((v, i) => { out.above[i] += v; });
    }
    if (out) out.mean = out.sum / out.n;
    return out;
  }

  function minutesOf(text) {
    const found = /^([01]\d|2[0-3]):(00|30)$/.exec(text || "");
    return found ? Number(found[1]) * 60 + Number(found[2]) : null;
  }

  function sanitizeWindows(value) {
    const out = {};
    for (const key of ["day", "night"]) {
      const pair = value?.[key];
      out[key] = Array.isArray(pair) && pair.length === 2 && pair.every(v => minutesOf(v) !== null)
        ? [pair[0], pair[1]] : [...DEFAULT_WINDOWS[key]];
    }
    return out;
  }

  const clockText = m => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;

  // Converts the server's canonical windows (minutes) to text pairs, falling back as a whole.
  function windowsFrom(view) {
    const out = {};
    for (const key of ["day", "night"]) {
      const pair = view?.windows?.[key];
      const text = Array.isArray(pair) && pair.length === 2 && pair.every(Number.isInteger) ? pair.map(clockText) : null;
      if (!text || !text.every(v => minutesOf(v) !== null)) return { day: [...DEFAULT_WINDOWS.day], night: [...DEFAULT_WINDOWS.night] };
      out[key] = text;
    }
    return out;
  }

  // Router wall time when its UTC offset is known, otherwise browser local time.
  function wall(offsetMin) {
    const fixed = Number.isInteger(offsetMin);
    return {
      read: t => fixed ? new Date((t + offsetMin * 60) * 1000) : new Date(t * 1000),
      at(t, dayShift, minutes) {
        const d = this.read(t);
        const parts = fixed ? [d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()] : [d.getFullYear(), d.getMonth(), d.getDate()];
        const args = [parts[0], parts[1], parts[2] + dayShift, Math.floor(minutes / 60), minutes % 60];
        return fixed ? Date.UTC(...args) / 1000 - offsetMin * 60 : new Date(...args).getTime() / 1000;
      },
    };
  }

  // Most recent window that has started. Equal start and end means a full 24 hours.
  function windowAt(now, startText, endText, back = 0, offsetMin) {
    const start = minutesOf(startText) ?? 0, end = minutesOf(endText) ?? 0, clock = wall(offsetMin);
    const shift = (clock.at(now, 0, start) >= now ? -1 : 0) - back;
    const from = clock.at(now, shift, start);
    let to = clock.at(now, shift, end);
    if (to <= from) to = clock.at(now, shift + 1, end);
    return [from, to];
  }

  // Seven complete days ending at the most recent midnight; back counts earlier weeks.
  function weekWindow(now, back = 0, offsetMin) {
    const clock = wall(offsetMin);
    return [clock.at(now, -7 * (back + 1), 0), clock.at(now, -7 * back, 0)];
  }
  function report(rows, [start, end], now) {
    const inside = rows.filter(r => r.t >= start && r.t < end);
    const minutes = Math.max(0, Math.floor((Math.min(end, now) - start) / 60));
    const observed = inside.reduce((sum, r) => sum + r.n, 0);
    const stats = {};
    for (const name of NAMES) stats[name] = combine(inside, name);
    return { start, end, minutes, observed: Math.min(observed, minutes), stats };
  }

  function dayKey(t) {
    const d = new Date(t * 1000);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  }

  function dailySummaries(rows) {
    const groups = new Map();
    for (const row of rows) {
      const key = dayKey(row.t);
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(row);
    }
    return [...groups].map(([date, list]) => {
      const stats = {};
      for (const name of NAMES) stats[name] = combine(list, name);
      return { date, observed: list.reduce((s, r) => s + r.n, 0), stats };
    });
  }

  // Equal-width bins with null gaps, for charts and sparklines.
  function bins(rows, name, start, end, width) {
    const count = Math.max(1, Math.ceil((end - start) / width));
    const lists = Array.from({ length: count }, () => []);
    for (const row of rows) {
      const i = Math.floor((row.t - start) / width);
      if (i >= 0 && i < count) lists[i].push(row);
    }
    return lists.map((list, i) => ({ t: start + i * width, stat: combine(list, name) }));
  }

  // An hour recurs when its mean exceeds that day's mean by at least one metric step
  // on most days that observed it. At least three days are required.
  function recurringHours(rows, name) {
    const days = new Map();
    for (const row of rows) {
      if (!row[name]) continue;
      const key = dayKey(row.t);
      if (!days.has(key)) days.set(key, []);
      days.get(key).push(row);
    }
    const hours = Array.from({ length: 24 }, (_, hour) => ({ hour, days: 0, above: 0, below: 0, sum: 0, n: 0 }));
    for (const list of days.values()) {
      if (list.reduce((s, r) => s + r.n, 0) < 360) continue; // under six observed hours is not a baseline
      const day = combine(list, name);
      const byHour = new Map();
      for (const row of list) {
        const hour = new Date(row.t * 1000).getHours();
        if (!byHour.has(hour)) byHour.set(hour, []);
        byHour.get(hour).push(row);
      }
      for (const [hour, items] of byHour) {
        const s = combine(items, name), slot = hours[hour];
        slot.days++;
        slot.sum += s.sum;
        slot.n += s.n;
        if (s.mean - day.mean >= METRICS[name].step) slot.above++;
        if (day.mean - s.mean >= METRICS[name].step) slot.below++;
      }
    }
    return hours.map(h => ({
      hour: h.hour, days: h.days, mean: h.n ? h.sum / h.n : null,
      pattern: h.days >= 3 && h.above / h.days >= 0.7 ? "higher" : h.days >= 3 && h.below / h.days >= 0.7 ? "lower" : null,
      share: h.days ? Math.max(h.above, h.below) / h.days : 0,
    }));
  }

  function weekdayProfile(rows, name) {
    return Array.from({ length: 7 }, (_, weekday) => {
      const list = rows.filter(r => new Date(r.t * 1000).getDay() === weekday);
      return { weekday, days: new Set(list.map(r => dayKey(r.t))).size, stat: combine(list, name) };
    });
  }

  // Retrospective analysis at a fixed stored level. Episodes have half-hour resolution.
  function thresholdSummary(rows, name, level) {
    let observed = 0, above = 0, episodes = 0, longest = 0, run = 0, previous = null;
    const days = new Set(), seen = new Set(), starts = new Array(24).fill(0);
    for (const row of rows) {
      const s = row[name];
      if (!s?.above) continue;
      observed += s.n;
      above += s.above[level];
      seen.add(dayKey(row.t));
      if (!s.above[level]) { run = 0; previous = row.t; continue; }
      days.add(dayKey(row.t));
      if (!run || previous === null || row.t - previous > 1800) {
        episodes++;
        run = 0;
        starts[new Date(row.t * 1000).getHours()]++;
      }
      run++;
      longest = Math.max(longest, run);
      previous = row.t;
    }
    const peak = Math.max(...starts);
    return {
      observed, above, share: observed ? above / observed : null, episodes, longestMinutes: longest * 30,
      daysExceeded: days.size, daysObserved: seen.size, usualStartHour: peak >= 2 ? starts.indexOf(peak) : null,
    };
  }

  function median(values) {
    if (!values.length) return null;
    const v = [...values].sort((a, b) => a - b), m = Math.floor(v.length / 2);
    return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2;
  }

  function predictionSummary(events) {
    const out = {};
    for (const name of ["co2", "pm25"]) {
      const code = name === "co2" ? 1 : 2;
      const scored = events.filter(e => e[1] === "predeval" && e[2][0] === code);
      const count = result => scored.filter(e => e[2][1] === result).length;
      const hit = count("hit"), miss = count("miss");
      out[name] = {
        hit, miss, unscored: count("unscored"),
        intervened: scored.filter(e => e[2][3] === 1).length,
        precision: hit + miss ? hit / (hit + miss) : null,
        leadMinutes: median(scored.filter(e => e[2][1] === "hit").map(e => e[2][2])),
      };
    }
    return out;
  }

  function actionSummary(events) {
    const groups = new Map();
    for (const e of events) {
      if (e[1] !== "action") continue;
      const [outcome, base, current, elapsed] = e[2];
      if (!groups.has(outcome)) groups.set(outcome, { outcome, count: 0, changes: [], minutes: [] });
      const g = groups.get(outcome);
      g.count++;
      if (Number.isFinite(base) && base > 0 && Number.isFinite(current)) g.changes.push((current - base) / base * 100);
      if (Number.isFinite(elapsed)) g.minutes.push(elapsed / 60);
    }
    return [...groups.values()].map(g => ({
      outcome: g.outcome, count: g.count, medianChangePct: median(g.changes), medianMinutes: median(g.minutes),
    })).sort((a, b) => b.count - a.count);
  }

  const CATEGORY = {
    sev: "environment", pred: "environment", predeval: "environment", action: "environment",
    focus: "productivity", session: "productivity", agenda: "productivity", rule: "automation", profile: "automation",
    nas: "infrastructure", net: "infrastructure", routers: "infrastructure", backup: "infrastructure",
    download: "infrastructure", dev: "device", fw: "device", gap: "device",
  };
  const SESSIONS = ["Timer 1", "Timer 2", "Timer 3", "Stopwatch", "Focus"];
  const SESSION_END = { 0: "reset", 3: "completed", 4: "cancelled" };
  const AGENDA = ["upcoming", "due", "snoozed", "dismissed", "expired"];
  const PHASES = ["Focus", "Short break", "Long break"];

  function describeEvent([, kind, v]) {
    const metric = code => code === 1 ? "CO₂" : "PM2.5";
    switch (kind) {
      case "sev": return `Air status changed to ${v[0]}`;
      case "pred": return `${metric(v[0])} predicted to reach ${v[1]} in ${v[2]}–${v[3]} min`;
      case "predeval": return `${metric(v[0])} prediction ${v[1] === "hit" ? "was reached" : v[1] === "miss" ? "was not reached" : "could not be scored"}` +
        ` after ${v[2]} min${v[3] ? " (an action was tracked)" : ""}`;
      case "action": return `Tracked action ended: ${v[0]}${Number.isFinite(v[1]) && Number.isFinite(v[2]) ? ` (${v[1]} → ${v[2]})` : ""}`;
      case "focus": return `Productivity phase: ${PHASES[v[0]] ?? v[0]}, cycle ${v[1]}`;
      case "rule": return `Rule ${v[0]}: ${({ 1: "fired", 7: "rate limited", 8: "queue full" })[v[1]] ?? "outcome " + v[1]}`;
      case "profile": return `Profile ${v[0]} applied ${v[1] === 2 ? "by a rule" : "manually"}${v[2] ? ` · ${v[2]} setting(s) failed` : ""}`;
      case "session": return `${SESSIONS[v[0]] ?? "Session"} ${SESSION_END[v[1]] ?? "ended"} after ${Math.round(v[2] / 60)} min`;
      case "agenda": return `Reminder or alarm ${AGENDA[v[1]] ?? "changed"}`;
      case "gap": return v[0] === "restart" ? "Device restarted: automation records not yet received may be missing"
        : `History incomplete: ${v[1]} automation or profile record(s) ${v[0] === "overflow" ? "were overwritten before delivery" : "were never received"}`;
      case "nas": return `NAS ${v[0] ? "mounted" : "unmounted"}, disk ${v[1] ? "verified" : "not verified"}, SMART ${v[2]}`;
      case "net": return `Upstream router ${v[0]}, internet ${v[1]}, DNS ${v[2]}, services down ${v[3]}`;
      case "routers": return `Routers reachable ${v[0]}/${v[1]}`;
      case "backup": return `Backup ${v[0]}`;
      case "download": return `Download ${v[0]}`;
      case "dev": return `Device ${v[0]}`;
      case "fw": return `Firmware ${v[0]}`;
      default: return kind;
    }
  }

  function cleanEvents(events) {
    return (Array.isArray(events) ? events : []).filter(e => Array.isArray(e) && e.length === 3 &&
      Number.isSafeInteger(e[0]) && Object.hasOwn(CATEGORY, e[1]) && Array.isArray(e[2])).sort((a, b) => a[0] - b[0]);
  }

  // Per-category history totals for productivity, automation, infrastructure and device health.
  function activitySummary(rows, events) {
    const count = test => events.filter(test).length;
    const heaps = rows.map(r => r.heap).filter(Number.isFinite);
    let focusEnded = 0, phase = null;
    for (const e of events) {
      if (e[1] !== "focus") continue;
      if (phase === 0 && e[2][0] !== 0) focusEnded++;
      phase = e[2][0];
    }
    return {
      focusEnded,
      sessionsCompleted: count(e => e[1] === "session" && e[2][1] === 3),
      missingRecords: events.filter(e => e[1] === "gap").reduce((s, e) => s + (e[2][1] || 0), 0),
      gaps: count(e => e[1] === "gap"),
      rulesFired: count(e => e[1] === "rule" && e[2][1] === 1),
      rulesLimited: count(e => e[1] === "rule" && e[2][1] !== 1),
      profileChanges: count(e => e[1] === "profile"),
      infraChanges: count(e => CATEGORY[e[1]] === "infrastructure"),
      disconnects: count(e => e[1] === "dev" && e[2][0] === "offline"),
      firmwareChanges: count(e => e[1] === "fw"),
      lowestHeap: heaps.length ? Math.min(...heaps) : null,
    };
  }

  // Text cells that a spreadsheet could read as formulas are prefixed.
  function csvCell(value) {
    if (value == null) return "";
    if (typeof value === "number") return String(value);
    let text = String(value);
    if (/^[=+\-@\t\r]/.test(text)) text = "'" + text;
    return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
  }

  function rowsCsv(rows) {
    const head = ["start_utc", "observed_minutes"];
    for (const name of NAMES) head.push(`${name}_mean`, `${name}_min`, `${name}_max`, `${name}_samples`);
    for (const name of ["co2", "pm25"]) for (const level of METRICS[name].levels) head.push(`${name}_minutes_over_${level}`);
    head.push("lowest_heap_bytes");
    const lines = rows.map(row => {
      const cells = [new Date(row.t * 1000).toISOString(), row.n];
      for (const name of NAMES) {
        const s = row[name];
        cells.push(...(s ? [Number((s.sum / s.n).toFixed(2)), s.min, s.max, s.n] : [null, null, null, 0]));
      }
      for (const name of ["co2", "pm25"]) cells.push(...(row[name]?.above ?? [null, null, null, null]));
      cells.push(row.heap);
      return cells.map(csvCell).join(",");
    });
    return [head.join(","), ...lines].join("\r\n");
  }

  function eventsCsv(events) {
    return ["time_utc,category,kind,description", ...events.map(e =>
      [new Date(e[0] * 1000).toISOString(), CATEGORY[e[1]], e[1], describeEvent(e)].map(csvCell).join(","))].join("\r\n");
  }

  /* ---- DOM ---- */
  let state = null;

  const $ = id => document.getElementById(id);
  const fmt = (value, name) => value == null ? "—" : value.toFixed(METRICS[name].digits);
  const hourLabel = h => `${String(h).padStart(2, "0")}:00`;
  const when = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

  function list(id, pairs) {
    $(id).replaceChildren(...pairs.flatMap(([term, text]) => {
      const dt = document.createElement("dt"), dd = document.createElement("dd");
      dt.textContent = term;
      dd.textContent = text;
      return [dt, dd];
    }));
  }

  function items(id, texts, empty) {
    $(id).replaceChildren(...(texts.length ? texts : [empty]).map(text => {
      const li = document.createElement("li");
      li.textContent = text;
      return li;
    }));
  }

  function svg(tag, attrs, text) {
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    if (text != null) el.textContent = text;
    return el;
  }

  function drawChart(rows, name, days, now) {
    const chart = $("archive-chart"), width = days <= 1 ? 1800 : days <= 7 ? 3600 * 3 : days <= 30 ? 3600 * 12 : 86400;
    const end = Math.ceil(now / width) * width, series = bins(rows, name, end - days * 86400, end, width);
    const present = series.filter(b => b.stat);
    chart.replaceChildren();
    chart.toggleAttribute("hidden", !present.length);
    $("archive-hover").textContent = "";
    if (!present.length) { $("archive-chart-range").textContent = "No recorded values in this range."; return; }
    let low = Math.min(...present.map(b => b.stat.min)), high = Math.max(...present.map(b => b.stat.max));
    if (low === high) { low -= 1; high += 1; }
    const x = i => 48 + i * 580 / Math.max(1, series.length - 1);
    const y = v => 150 - (v - low) * 138 / (high - low);
    for (const frac of [0, 0.5, 1]) {
      const value = low + (high - low) * frac;
      chart.append(svg("line", { class: "chart-grid", x1: 48, x2: 628, y1: y(value), y2: y(value) }),
        svg("text", { class: "chart-axis", x: 44, y: y(value) + 3, "text-anchor": "end" }, fmt(value, name)));
    }
    // Min–max whiskers keep short peaks visible after averaging.
    series.forEach((b, i) => {
      if (b.stat) chart.append(svg("line", { class: "chart-band", x1: x(i), x2: x(i), y1: y(b.stat.min), y2: y(b.stat.max) }));
    });
    let d = "", pen = "M";
    series.forEach((b, i) => {
      if (!b.stat) { pen = "M"; return; }
      d += `${pen}${x(i).toFixed(1)} ${y(b.stat.mean).toFixed(1)} `;
      pen = "L";
    });
    chart.append(svg("path", { d, fill: "none" }));
    for (const [i, anchor] of [[0, "start"], [series.length - 1, "end"]])
      chart.append(svg("text", { class: "chart-axis", x: x(i), y: 166, "text-anchor": anchor }, when.format(series[i].t * 1000)));
    chart.onpointermove = chart.onpointerdown = ev => {
      const box = chart.getBoundingClientRect();
      const i = Math.round(((ev.clientX - box.left) / box.width * 640 - 48) / 580 * (series.length - 1));
      const b = series[Math.max(0, Math.min(series.length - 1, i))];
      $("archive-hover").textContent = when.format(b.t * 1000) + ": " + (b.stat
        ? `mean ${fmt(b.stat.mean, name)}, ${fmt(b.stat.min, name)}–${fmt(b.stat.max, name)} ${METRICS[name].unit}, ${b.stat.n} minutes`
        : "not recorded");
    };
    $("archive-chart-range").textContent =
      `${METRICS[name].label}: ${fmt(low, name)} to ${fmt(high, name)} ${METRICS[name].unit}. Line shows the mean, vertical bars show min–max, gaps were not recorded.`;
  }

  const percent = (observed, minutes) => minutes ? Math.floor(observed * 100 / minutes) : 0;
  const offset = () => state.data?.report?.tz_offset_min;

  function renderReport() {
    if (!state?.data) return;
    const kind = $("archive-report-kind").value, back = Number($("archive-report-back").value);
    const windows = windowsFrom(state.data.report), now = state.data.generated_at;
    const span = kind === "week" ? weekWindow(now, back, offset()) : windowAt(now, ...windows[kind], back, offset());
    const out = report(state.rows, span, now);
    $("archive-report-range").textContent =
      `${when.format(out.start * 1000)} – ${when.format(out.end * 1000)} · ${out.observed}/${out.minutes} minutes observed` +
      ` (${percent(out.observed, out.minutes)}%${out.observed < out.minutes ? ", incomplete" : ""})`;
    list("archive-report", NAMES.map(name => {
      const s = out.stats[name], m = METRICS[name];
      if (!s) return [m.label, "Unavailable"];
      let text = `mean ${fmt(s.mean, name)}, range ${fmt(s.min, name)}–${fmt(s.max, name)} ${m.unit}`;
      if (s.above) text += ` · ${s.above[1]} min ${m.compare}${m.levels[1]}`;
      if (name === "pm25") text += ` · ${(s.sum / 60).toFixed(1)} µg·h/m³ observed exposure`;
      return [m.label, text];
    }));
  }

  // Reports prepared by the Router on its own schedule, shown as delivered.
  function renderScheduled() {
    const view = state.data.report, reports = [...(view?.reports || [])].sort((a, b) => b.end - a.end);
    const mean = (r, name) => r.stats?.[name] ? (r.stats[name][3] / r.stats[name][0] / 10).toFixed(METRICS[name].digits) : "—";
    const title = { day: "Daily", night: "Overnight", week: "Weekly" };
    items("archive-scheduled", reports.slice(0, 16).map(r =>
      `${title[r.kind]} ${when.format(r.start * 1000)} – ${when.format(r.end * 1000)}: CO₂ ${mean(r, "co2")} ppm, PM2.5 ${mean(r, "pm25")} µg/m³, ` +
      `${mean(r, "temp")} °C, ${mean(r, "rh")}% · ${percent(r.observed, r.minutes)}% observed`),
    "No completed report period has recorded data yet.");
  }

  function renderWindows() {
    const view = state.data.report, windows = windowsFrom(view), mode = view?.windows?.mode ?? "device";
    $("archive-window-mode").value = mode;
    for (const key of ["day", "night"])
      ["start", "end"].forEach((edge, i) => {
        const input = $(`archive-${key}-${edge}`);
        input.value = windows[key][i];
        input.disabled = mode !== "custom";
      });
    $("archive-window-status").textContent = !view ? "This server has no Router reporting configuration; defaults apply."
      : view.windows.source === "custom" ? "Independent windows saved on the Router."
      : view.windows.source === "device" ? "Following the device night schedule (rounded to half hours)."
      : "Device night schedule not received yet; defaults apply.";
  }

  async function post(path, fields) {
    const session = await fetch("/api/v1/control/session", { cache: "no-store", signal: AbortSignal.timeout(5000) });
    if (!session.ok) throw Error("Changes are disabled on this server.");
    const { csrf } = await session.json();
    const response = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...fields, csrf }), signal: AbortSignal.timeout(8000) });
    if (!response.ok) throw Error("The Router rejected the change.");
    return response.json();
  }

  async function saveWindows() {
    const mode = $("archive-window-mode").value, body = { mode };
    if (mode === "custom") {
      for (const key of ["day", "night"]) {
        body[key] = ["start", "end"].map(edge => minutesOf($(`archive-${key}-${edge}`).value));
        if (body[key].includes(null)) { $("archive-window-status").textContent = "Use half-hour steps."; return; }
      }
    }
    try {
      await post("/api/v1/report-config", body);
      await refresh();
    } catch (error) {
      $("archive-window-status").textContent = error.message;
    }
  }

  async function removeCategory() {
    const category = $("archive-delete-category").value;
    if (!root.confirm(`Permanently delete recorded ${category} history up to now? This cannot be undone.`)) return;
    try {
      await post("/api/v1/archive-delete", { category, confirm: category });
      await refresh();
      $("archive-delete-status").textContent = `Deleted ${category} history recorded before now.`;
    } catch (error) {
      $("archive-delete-status").textContent = error.message;
    }
  }

  function storageText(disk) {
    if (disk?.policy === "awake") return "Written only while the drive is already spinning";
    if (disk?.policy === "daily")
      return disk.daily_wake_approved ? "Daily archive: may wake the drive once before the nightly restart"
        : "Daily archive selected, but the drive wake is not approved — written only while already spinning";
    return "RAM only — history is lost when the Router restarts";
  }
  function render() {
    const { data, rows, events } = state;
    const name = $("archive-metric").value, days = Number($("archive-days").value), m = METRICS[name];
    const now = data.generated_at, cutoff = now - days * 86400;
    const inRange = rows.filter(r => r.t >= cutoff), ranged = events.filter(e => e[0] >= cutoff);
    drawChart(inRange, name, days, now);
    renderReport();
    renderScheduled();
    renderWindows();
    items("archive-daily", dailySummaries(inRange).reverse().slice(0, 14).map(d => {
      const s = d.stats[name];
      return `${d.date}: ${s ? `mean ${fmt(s.mean, name)}, peak ${fmt(s.max, name)} ${m.unit}` : "unavailable"} · ${d.observed} min`;
    }), "No daily summaries yet.");
    items("archive-patterns", recurringHours(inRange, name).filter(h => h.pattern).map(h =>
      `${hourLabel(h.hour)} is usually ${h.pattern} than the daily mean (${Math.round(h.share * 100)}% of ${h.days} days, mean ${fmt(h.mean, name)} ${m.unit})`),
    "No recurring hourly pattern. At least three days with six observed hours are required.");
    items("archive-weekdays", weekdayProfile(inRange, name).filter(w => w.stat).map(w =>
      `${["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"][w.weekday]}: mean ${fmt(w.stat.mean, name)} ${m.unit} (${w.days} day${w.days === 1 ? "" : "s"})`),
    "No weekday data.");
    const levels = $("archive-level");
    levels.disabled = !m.levels;
    if (levels.dataset.metric !== name) {
      levels.dataset.metric = name;
      levels.replaceChildren(...(m.levels || []).map((value, i) => new Option(`${m.compare} ${value} ${m.unit}`, String(i))));
      if (m.levels) levels.value = "1";
    }
    if (m.levels) {
      const t = thresholdSummary(inRange, name, Number(levels.value));
      list("archive-threshold", t.observed ? [
        ["Time over level", `${t.above} of ${t.observed} observed minutes (${(t.share * 100).toFixed(1)}%)`],
        ["Days exceeded", `${t.daysExceeded} of ${t.daysObserved}`],
        ["Episodes", `${t.episodes}, longest about ${t.longestMinutes} min`],
        ["Usual start", t.usualStartHour == null ? "No repeated start hour" : `around ${hourLabel(t.usualStartHour)}`],
      ] : [["Time over level", "No observed values"]]);
    } else list("archive-threshold", [["Threshold analysis", "Available for CO₂ and PM2.5"]]);
    const prediction = predictionSummary(ranged);
    list("archive-predictions", ["co2", "pm25"].map(key => {
      const p = prediction[key];
      return [METRICS[key].label + " predictions", p.hit + p.miss + p.unscored
        ? `${p.hit} reached, ${p.miss} not reached, ${p.unscored} unscored` +
          (p.precision == null ? "" : ` · ${Math.round(p.precision * 100)}% of scored`) +
          (p.leadMinutes == null ? "" : ` · median lead ${p.leadMinutes} min`) +
          (p.intervened ? ` · ${p.intervened} with a tracked action` : "")
        : "No scored predictions"];
    }));
    items("archive-actions", actionSummary(ranged).map(a => `${a.outcome}: ${a.count}` +
      (a.medianChangePct == null ? "" : ` · median change ${a.medianChangePct.toFixed(0)}%`) +
      (a.medianMinutes == null ? "" : ` · median ${a.medianMinutes.toFixed(0)} min`)), "No completed actions recorded.");
    const activity = activitySummary(inRange, ranged);
    list("archive-activity", [
      ["Focus blocks ended", String(activity.focusEnded)],
      ["Timers and sessions completed", String(activity.sessionsCompleted)],
      ["Rules fired / limited", `${activity.rulesFired} / ${activity.rulesLimited}`],
      ["Profile changes", String(activity.profileChanges)],
      ["Automation history gaps", activity.gaps ? `${activity.gaps} (${activity.missingRecords} record(s) known missing)` : "None detected"],
      ["Infrastructure changes", String(activity.infraChanges)],
      ["Device disconnects", String(activity.disconnects)],
      ["Firmware changes", String(activity.firmwareChanges)],
      ["Lowest reported free heap", activity.lowestHeap == null ? "—" : `${(activity.lowestHeap / 1024).toFixed(1)} KiB`],
    ]);
    renderTimeline(ranged);
    const disk = data.disk?.last;
    list("archive-storage", [
      ["Recorded days", `${data.stored_days} of up to ${data.retention_days}`],
      ["Persistence", storageText(data.disk)],
      ["Events dropped by daily limits", String(data.dropped ?? 0)],
      ["Last disk run", disk?.ts ? `${when.format(disk.ts * 1000)} · ${disk.mode} · ${disk.ok ? "ok" : "failed"}` +
        `${disk.rejected ? ` · ${disk.rejected} unreadable file(s) skipped` : ""}` : "None since the Router started"],
    ]);
  }

  function renderTimeline(ranged) {
    const filter = $("archive-filter").value;
    items("archive-timeline", ranged.filter(e => filter === "all" || CATEGORY[e[1]] === filter).slice(-100).reverse()
      .map(e => `${when.format(e[0] * 1000)} — ${describeEvent(e)}`), "No events in this range.");
  }

  function download(name, type, body) {
    const url = URL.createObjectURL(new Blob([body], { type }));
    const link = document.createElement("a");
    link.href = url;
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function refresh() {
    if (!state) return;
    const token = ++state.generation, status = $("archive-status");
    status.textContent = "Reading history…";
    try {
      // Always fetch the full retention so the report selector is independent of the chart range.
      // 15-day pages, newest first, so each request stays within the Router script limit.
      const page = async index => {
        const response = await fetch(`/api/v1/archive/${index}`, { cache: "no-store", signal: AbortSignal.timeout(8000) });
        if (!response.ok) throw Error();
        const part = await response.json();
        if (part.v !== 1 || !Number.isSafeInteger(part.generated_at) || !Array.isArray(part.rows) || !Array.isArray(part.events)) throw Error();
        return part;
      };
      const data = await page(0);
      for (let index = 1; index < Math.min(data.pages ?? 1, 6); index++) {
        const part = await page(index);
        data.rows = part.rows.concat(data.rows);
        data.events = part.events.concat(data.events);
        data.stored_days += part.stored_days;
        data.dropped += part.dropped;
      }
      if (token !== state.generation) return;
      state.data = data;
      state.rows = decodeRows(data.rows);
      state.events = cleanEvents(data.events);
      status.textContent = state.rows.length ? `${state.rows.length} half-hour records, ${state.events.length} events` : "No history recorded yet.";
      for (const id of ["archive-export-csv", "archive-export-events", "archive-export-json"]) $(id).disabled = false;
      render();
    } catch {
      if (token === state.generation) status.textContent = "History is unavailable from this server.";
    }
  }

  function bind() {
    if (!$("history") || state) return;
    state = { generation: 0, data: null, rows: [], events: [] };
    $("archive-metric").replaceChildren(...NAMES.map(name => new Option(METRICS[name].label, name)));
    const periods = () => {
      const count = $("archive-report-kind").value === "week" ? 12 : 7;
      $("archive-report-back").replaceChildren(...Array.from({ length: count }, (_, i) =>
        new Option(i === 0 ? "Latest" : i === 1 ? "Previous" : `${i} back`, String(i))));
    };
    periods();
    $("archive-window-mode").addEventListener("change", () => {
      for (const key of ["day", "night"])
        for (const edge of ["start", "end"]) $(`archive-${key}-${edge}`).disabled = $("archive-window-mode").value !== "custom";
    });
    $("archive-window-save").onclick = saveWindows;
    $("archive-delete").onclick = removeCategory;
    $("archive-report-kind").addEventListener("change", periods);
    for (const id of ["archive-metric", "archive-days", "archive-level"])
      $(id).addEventListener("change", () => { if (state.data) render(); });
    for (const id of ["archive-report-kind", "archive-report-back"]) $(id).addEventListener("change", renderReport);
    $("archive-filter").addEventListener("change", () => {
      if (state.data) renderTimeline(state.events.filter(e => e[0] >= state.data.generated_at - Number($("archive-days").value) * 86400));
    });
    $("archive-refresh").onclick = refresh;
    const stamp = () => new Date().toISOString().slice(0, 10);
    $("archive-export-csv").onclick = () => download(`room-history-${stamp()}.csv`, "text/csv", rowsCsv(state.rows));
    $("archive-export-events").onclick = () => download(`room-events-${stamp()}.csv`, "text/csv", eventsCsv(state.events));
    $("archive-export-json").onclick = () => download(`room-history-${stamp()}.json`, "application/json", JSON.stringify(state.data));
  }

  root.Cgdn1History = {
    METRICS, decodeRows, combine, sanitizeWindows, windowsFrom, windowAt, weekWindow, report, dailySummaries, bins, recurringHours,
    weekdayProfile, thresholdSummary, predictionSummary, actionSummary, activitySummary, cleanEvents, describeEvent,
    csvCell, rowsCsv, eventsCsv, bind, refresh,
  };
})(window);
