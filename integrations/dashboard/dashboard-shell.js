// Ambient shell: five destinations over the existing views, plain-language health
// and the Home quick controls. A control reports success only from a device reply.
(function (root) {
  "use strict";

  const DESTINATIONS = {
    home: { title: "Home", tabs: [["#overview", "Now"], ["#insights", "Insights"], ["#weather", "Weather"]] },
    history: { title: "History", tabs: [["#history", "History"]] },
    activity: { title: "Activity", tabs: [["#productivity", "Activity"]] },
    screens: { title: "Screens", tabs: [["#pages", "Screens"]] },
    display: { title: "Display", tabs: [["#display", "Display"]] },
    lighting: { title: "Lighting", tabs: [["#lighting", "Lighting"]] },
    system: { title: "System health", tabs: [["#system", "System health"]] },
    settings: { title: "Settings", tabs: [["#settings", "General"], ["#notifications", "Notifications"]] },
  };
  const ALIASES = {
    "#infrastructure": "#system",
    "#screens": "#pages",
    "#home": "#overview",
    "#activity": "#productivity",
    "#health": "#system",
  };
  const VIEWS = Object.values(DESTINATIONS).flatMap(item => item.tabs.map(tab => tab[0])).concat("#infrastructure");

  function route(hash) {
    const redirected = Object.hasOwn(ALIASES, hash);
    const active = redirected ? ALIASES[hash] : (VIEWS.includes(hash) ? hash : "#overview");
    const key = Object.keys(DESTINATIONS).find(k => DESTINATIONS[k].tabs.some(tab => tab[0] === active));
    const views = active === "#system" ? ["#system", "#infrastructure"] : [active];
    return { active, destination: key, title: DESTINATIONS[key].title, tabs: DESTINATIONS[key].tabs, views, redirected };
  }

  function age(ts, now) {
    if (!Number.isFinite(ts) || !Number.isFinite(now)) return "";
    const seconds = Math.max(0, Math.round(now - ts));
    if (seconds < 90) return `${seconds} s ago`;
    if (seconds < 5400) return `${Math.round(seconds / 60)} min ago`;
    return `${Math.round(seconds / 3600)} h ago`;
  }

  // The one answer to "what is the state of the device, and may this page control it".
  // snapshot: undefined before the first reply, null when the dashboard is unreachable.
  // check: the control check against the Router, "pending" | "ok" | "failed".
  function connection(snapshot, check) {
    const make = (key, label, help) => ({ key, label, help, ready: key === "online" });
    const waiting = "Connecting to the device. Controls unlock in a moment.";
    if (snapshot === undefined) return make("connecting", "Connecting…", waiting);
    if (!snapshot) return make("unavailable", "Dashboard unavailable",
      "The Router cannot be reached. Check that you are on the home network.");
    if (!snapshot.broker_connected) return make("unavailable", "Message service disconnected",
      "Controls are paused until the Router's message service reconnects.");
    const device = snapshot.status?.data;
    if (device?.state === "offline") return make("offline", "Device offline", "Available when the device is online.");
    if (device?.state !== "online") return make("connecting", "Waiting for device status", waiting);
    const online = `Device online (${device.fw})`;
    if (snapshot.fixture) return { key: "sample", label: online, help: "Sample data. Controls are not connected.", ready: false };
    if (check === "failed") return make("unavailable", "Online · controls unavailable",
      "The device is online, but the Router did not answer the control check. Retrying automatically.");
    if (check !== "ok") return make("connecting", "Connecting to controls…", waiting);
    return make("online", online, "");
  }

  // A section that cannot draw says so and leaves the rest of the page working.
  const logged = new Set();
  function safely(name, selector, draw) {
    const host = typeof selector === "string" ? document.querySelector(selector) : selector;
    let notice = host?.querySelector(`:scope > .render-error[data-section="${name}"]`);
    try {
      draw();
      notice?.remove();
      return true;
    } catch (error) {
      // Report each distinct fault once, not on every poll.
      const fault = `${name}|${error}`;
      if (!logged.has(fault)) console.error(`Dashboard section failed: ${name}`, error);
      logged.add(fault);
      if (host && !notice) {
        notice = document.createElement("p");
        notice.className = "render-error";
        notice.dataset.section = name;
        notice.setAttribute("role", "alert");
        notice.textContent = `${name} could not be shown, so it may be incomplete or out of date. `
          + "Reload the page; if it persists, check the Router service that supplies it.";
        host.prepend(notice);
      }
      return false;
    }
  }

  // Apply and Discard exist only while there is something to apply or discard.
  function setDirty(bar, dirty) {
    if (!bar) return;
    // Keep keyboard focus inside the bar when its buttons disappear.
    if (!dirty && bar.dataset.dirty === "true" && bar.contains(document.activeElement)
        && document.activeElement.matches("[data-pending]")) {
      const status = bar.querySelector("output");
      if (status) { status.tabIndex = -1; status.focus({ preventScroll: true }); }
    }
    bar.dataset.dirty = String(Boolean(dirty));
  }

  // Serialized command transport: at least 2.3 s apart, never retried automatically.
  function createTransport(onReply) {
    let chain = Promise.resolve(), nextAt = 0;
    const fail = (code, message) => Object.assign(new Error(message), { code });
    const unsent = "The Router is not accepting controls right now, so nothing was sent. Try again shortly.";
    const unconfirmed = "No confirmation from the device. Check it before sending again.";
    return function send(fields) {
      const run = async () => {
        const wait = nextAt - Date.now();
        if (wait > 0) await new Promise(resolve => setTimeout(resolve, wait));
        try {
          let csrf;
          try {
            const session = await fetch("/api/v1/control/session", { cache: "no-store", signal: AbortSignal.timeout(4000) });
            if (!session.ok) throw new Error();
            ({ csrf } = await session.json());
          } catch { throw fail("unsent", unsent); }
          let response, reply;
          try {
            response = await fetch("/api/v1/control/set", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ ...fields, csrf }),
              signal: AbortSignal.timeout(7000),
            });
          } catch { throw fail("unconfirmed", unconfirmed); }
          if (response.status === 429) throw fail("busy", "Too many changes at once. Wait a few seconds, then try again.");
          if (response.status === 413) {
            let detail = null;
            try { detail = await response.json(); } catch { /* ignore */ }
            const msg = detail?.bytes
              ? `Message is ${detail.bytes} B, exceeding the ${detail.limit || 512} B device limit. Shorten it — nothing was sent.`
              : "Message exceeds the 512 B device limit. Shorten it — nothing was sent.";
            throw fail("rejected", msg);
          }
          if ([400, 403, 405, 415].includes(response.status))
            throw fail("rejected", "The Router refused this change. Reload the page and try again.");
          if (!response.ok) throw fail("unconfirmed", unconfirmed);
          try { reply = await response.json(); } catch { throw fail("unconfirmed", unconfirmed); }
          onReply?.(fields, reply);
          return reply;
        } finally {
          nextAt = Date.now() + 2300;
        }
      };
      const task = chain.then(run, run);
      chain = task.catch(() => {});
      return task;
    };
  }

  // One row per dependency. level: good | warn | bad | unknown.
  function health(snapshot) {
    const rows = [];
    const add = (key, name, level, word, detail = "", help = "") => rows.push({ key, name, level, word, detail, help });
    if (!snapshot) {
      add("dashboard", "Dashboard service", "bad", "Not reachable", "This page cannot get data from the Router.",
        "Check that you are on the home network and that the Router is powered. The device keeps working on its own.");
      return rows;
    }
    const now = snapshot.generated_at;
    add("dashboard", "Dashboard service", "good", "Working", snapshot.fixture ? "Sample data, not a real device." : "");
    const broker = snapshot.broker_connected;
    add("broker", "Message service", broker ? "good" : "bad", broker ? "Connected" : "Disconnected", "",
      broker ? "" : "Readings and controls pause until the Router's message service is back.");

    const status = snapshot.status;
    const online = status?.data?.state === "online";
    if (!broker) add("device", "Room device", "unknown", "Unknown", "Cannot tell while the message service is down.");
    else if (online) add("device", "Room device", "good", "Online", status.data.fw ? `Firmware ${status.data.fw}` : "");
    else if (status?.data?.state === "offline") add("device", "Room device", "bad", "Offline",
      status.received_at ? `Last heard ${age(status.received_at, now)}.` : "",
      "Check USB power and Wi-Fi. Timers and the screen keep running while it has power.");
    else add("device", "Room device", "unknown", "Not seen yet", "", "Wait a minute after a Router restart, then check the device's power.");

    const feed = (key, name, record, help, good = "Up to date") => {
      if (record?.state === "fresh") add(key, name, "good", good, age(record.sample_at ?? record.received_at, now));
      else if (record?.state === "stale") add(key, name, "warn", "Out of date",
        `Last value ${age(record.sample_at ?? record.received_at, now)}.`, help);
      else add(key, name, "unknown", "No data yet", "", help);
    };
    feed("indoor", "Room sensors", snapshot.indoor, "Readings arrive from the device. Check the device row above.");
    feed("weather", "Weather", snapshot.weather, "Outdoor data comes from an online forecast service. Check the internet connection.");
    feed("aqi", "Outdoor air quality", snapshot.aqi, "Outdoor data comes from an online forecast service. Check the internet connection.");

    const service = (key, name, record, judge, help) => {
      if (record?.state !== "fresh" || !record.data) return feed(key, name, record, help);
      // One unreadable record must not take the other rows with it.
      let result;
      try { result = judge(record.data); }
      catch { result = ["unknown", "Unreadable data"]; }
      const [level, word, detail = ""] = result;
      add(key, name, level, word, detail, level === "good" ? "" : help);
    };
    service("downloads", "Downloads", snapshot.transmission, d => {
      if (!d.avail) return ["bad", "Not responding"];
      if (d.failed > 0) return [d.ferr === "local" ? "bad" : "warn", `${d.failed} failed`, d.fname || ""];
      return ["good", d.active ? `${d.active} active` : "Idle"];
    }, "Check the download service on the Router.");
    service("nas", "Network storage", snapshot.nas, d => {
      if (!d.mounted) return ["bad", "Not mounted"];
      if (!d.disk_ok) return ["bad", "Unexpected disk"];
      if (d.smart === "failed") return ["bad", "Drive reports a fault"];
      if (d.used_pct >= 85) return ["warn", "Nearly full", `${d.used_pct}% used`];
      return ["good", d.power === "standby" ? "Sleeping" : "Available", d.used_pct == null ? "" : `${d.used_pct}% used`];
    }, "Check the USB drive on the Router. Back up important files if it reports a fault.");
    service("backup", "Router backups", snapshot.backup, d => {
      if (d.state === "completed") return ["good", "Completed", `${d.r_ok} of ${d.r_total}`];
      if (d.state === "failed") return ["bad", "Failed"];
      if (d.state === "overdue") return ["warn", "Overdue"];
      return ["unknown", d.state === "running" ? "Running" : "Awaiting a run"];
    }, "Open the backup details below.");
    service("network", "Home network", snapshot.network, d => {
      const routers = snapshot.routers?.data;
      const counted = Number.isInteger(routers?.online) && Number.isInteger(routers?.total);
      const reach = counted ? `${routers.online} of ${routers.total} routers reachable` : "";
      const states = [1, 2, 3, 4].map(i => routers?.[`r${i}`]);
      const partial = states.some(v => v !== undefined) && states.some(v => typeof v !== "string");
      if (routers && (!counted || partial)) return ["warn", "Router report incomplete"];
      if (d.err) return ["bad", "Fault", reach];
      if (d.maint) return ["warn", "Maintenance", reach];
      if (routers && routers.online < routers.total) return ["warn", "A router is unreachable", reach];
      return ["good", "Working", reach];
    }, "Open the network details below.");
    return rows;
  }

  function historyRow(archive) {
    const base = { key: "history", name: "History storage", detail: "", help: "" };
    if (!archive) return { ...base, level: "unknown", word: "Unknown" };
    const { policy, last, daily_wake_approved: approved } = archive.disk || {};
    if (policy !== "awake" && policy !== "daily")
      return { ...base, level: "warn", word: "Memory only", help: "History is lost when the Router restarts." };
    if (last && !last.ok)
      return { ...base, level: "bad", word: "Last save failed", help: "Check the network storage row, then History › Storage." };
    return { ...base, level: "good", word: "Saved to disk",
      detail: policy === "daily" && approved ? "Once a day" : policy === "daily" ? "Daily, drive permission missing" : "While the drive is awake" };
  }

  // Result of the Router's last attempt to reapply customizations after a device restart.
  function restoreRow(report) {
    if (!report) return null;
    const base = { key: "restore", name: "Restore after restart", detail: `${report.restored} of ${report.total} settings`, help: "" };
    if (report.outcome === "restored") return { ...base, level: "good", word: "Restored" };
    return { ...base, level: "warn", word: report.outcome === "conflict" ? "Stopped: changed elsewhere"
      : report.outcome === "partial" ? "Some not supported" : "Incomplete",
      help: "Open Screens and Light, check your custom items, and apply the missing ones again." };
  }

  function evaluateQuietHours(settings, display, nowDate = new Date()) {
    if (!settings) return "Quiet hours: not loaded yet.";
    const pad = n => String(n).padStart(2, "0");
    const startMin = settings.night_start * 60 + (settings.night_start_m ?? 0);
    const endMin = settings.night_end * 60 + (settings.night_end_m ?? 0);
    const windowText = `${pad(Math.floor(startMin / 60))}:${pad(startMin % 60)}–${pad(Math.floor(endMin / 60))}:${pad(endMin % 60)}`;
    const enabled = Boolean(display?.night ?? settings.night);
    if (!enabled) return `Quiet hours: off (schedule ${windowText} disabled).`;
    const nowMin = nowDate.getHours() * 60 + nowDate.getMinutes();
    const active = startMin !== endMin && (startMin < endMin ? (nowMin >= startMin && nowMin < endMin) : (nowMin >= startMin || nowMin < endMin));
    const policy = settings.notify_quiet ? "non-urgent alerts muted" : "alerts allowed";
    return `Quiet hours: ${active ? "active now" : "inactive"} (${windowText}, ${policy}).`;
  }

  function verdict(rows) {
    const bad = rows.filter(row => row.level === "bad");
    const warn = rows.filter(row => row.level === "warn");
    if (bad.length) return { level: "bad", title: bad.length === 1 ? `${bad[0].name}: ${bad[0].word.toLowerCase()}` : `${bad.length} problems need attention` };
    if (warn.length) return { level: "warn", title: warn.length === 1 ? `${warn[0].name}: ${warn[0].word.toLowerCase()}` : `${warn.length} things to check` };
    if (rows.some(row => row.level === "unknown")) return { level: "unknown", title: "Some information has not arrived yet" };
    return { level: "good", title: "Everything is working" };
  }

  // Only conditions that stop everyday use get a banner on every screen.
  function bannerFor(snapshot) {
    const rows = health(snapshot);
    const row = key => rows.find(item => item.key === key);
    for (const key of ["dashboard", "broker", "device"]) {
      const item = row(key);
      if (item?.level === "bad") return {
        level: "bad",
        text: key === "device" ? "The device is offline. Controls are paused."
          : key === "broker" ? "Live updates are disconnected. Controls are paused."
          : "The dashboard cannot be reached. Values shown may be old.",
      };
    }
    if (row("indoor")?.level === "warn") return { level: "warn", text: "Room readings are out of date." };
    return null;
  }

  const SWATCHES = [["White", "#ffffff"], ["Mint", "#34d399"], ["Blue", "#4285f4"],
    ["Amber", "#fbbc04"], ["Red", "#ea4335"], ["Violet", "#a855f7"]];

  function init({ state, liveCommand, adoptLighting, productivity, brightness }) {
    const $ = selector => document.querySelector(selector);
    const make = (tag, text, className) => {
      const node = document.createElement(tag);
      if (text) node.textContent = text;
      if (className) node.className = className;
      return node;
    };
    let current = route(location.hash), snapshot, loaded = false, archive = null, archiveAt = 0, restore = null, busy = false;

    function navigate(hash) {
      current = route(hash);
      if (current.redirected && typeof history?.replaceState === "function")
        history.replaceState(null, "", current.active);
      for (const id of VIEWS) $(id).hidden = !current.views.includes(id);
      for (const link of document.querySelectorAll("nav.primary a")) {
        if (link.dataset.destination === current.destination) link.setAttribute("aria-current", "page");
        else link.removeAttribute("aria-current");
      }
      const tabs = $("#subtabs");
      tabs.hidden = current.tabs.length < 2;
      tabs.replaceChildren(...current.tabs.map(([href, label]) => {
        const link = make("a", label);
        link.href = href;
        if (href === current.active) link.setAttribute("aria-current", "page");
        return link;
      }));
      $("#page-title").textContent = current.title;
      document.title = `${current.title} · Smart Room Assistant`;
      renderHealth();
      return current;
    }

    function renderHealth() {
      if (!loaded || !current.views.includes("#system")) return;
      const quietNode = $("#health-quiet-hours");
      if (quietNode) quietNode.textContent = evaluateQuietHours(state.auth.settings, state.auth.display);
      const rows = health(snapshot);
      if (snapshot && !snapshot.fixture) rows.push(historyRow(archive));
      const restored = restoreRow(restore);
      if (restored) rows.push(restored);
      const summary = verdict(rows);
      const title = $("#health-title");
      title.textContent = summary.title;
      title.dataset.level = summary.level;
      const order = { bad: 0, warn: 1, unknown: 2, good: 3 };
      $("#health-rows").replaceChildren(...rows.sort((a, b) => order[a.level] - order[b.level]).map(item => {
        const li = make("li");
        li.dataset.level = item.level;
        const main = make("div", "", "grow");
        main.append(make("strong", item.name));
        if (item.detail) main.append(make("span", item.detail, "context"));
        if (item.help) main.append(make("span", item.help, "health-help"));
        li.append(make("span", "", "dot"), main, make("span", item.word, "health-word"));
        return li;
      }));
      if (snapshot && !snapshot.fixture && Date.now() - archiveAt > 60000) refreshArchive();
    }

    async function refreshArchive() {
      archiveAt = Date.now();
      try {
        const response = await fetch("/api/v1/archive/0", { cache: "no-store", signal: AbortSignal.timeout(5000) });
        archive = response.ok ? await response.json() : null;
      } catch { archive = null; }
      try {
        const response = await fetch("/api/v1/customization", { cache: "no-store", signal: AbortSignal.timeout(5000) });
        restore = response.ok ? (await response.json()).restore || null : null;
      } catch { restore = null; }
      renderHealth();
    }

    const link = () => connection(snapshot, state.controlCheck);
    const ready = () => link().ready;

    function say(text) { $("#quick-result").textContent = text; }

    async function send(task) {
      if (busy || !ready()) return;
      busy = true;
      say("Waiting for the device…");
      renderQuick();
      try { say(await task()); }
      catch (error) { say(error.message); }
      finally { busy = false; renderQuick(); }
    }

    function light(mode, color, name) {
      return send(async () => {
        const base = state.auth.lighting;
        const ack = await liveCommand({ op: "lighting", mode, scale: base.scale, brightness: base.brightness,
          manual_brightness: base.manual_brightness, color: (color || base.color).slice(1) });
        if (ack.status !== "applied") return `The device did not change the light (${ack.status}).`;
        adoptLighting(ack);
        return `Light set to ${name}. Confirmed by the device.`;
      });
    }

    const lightButtons = [];
    function buildSwatches() {
      const host = $("#quick-swatches");
      const add = (name, mode, color, className) => {
        const button = make("button", className === "mode" ? name : "", className);
        button.type = "button";
        button.setAttribute("aria-label", name);
        button.title = name;
        if (color) button.style.background = color;
        button.onclick = () => light(mode, color, name);
        lightButtons.push({ button, mode, color });
        host.append(button);
      };
      add("Auto", 0, null, "mode");
      for (const [name, color] of SWATCHES) add(name, 1, color, "colour");
      add("Off", 2, null, "mode");
    }

    function renderQuick() {
      const available = ready() && !busy;
      const lighting = state.auth.lighting;
      for (const { button, mode, color } of lightButtons) {
        button.disabled = !available || !lighting;
        const on = Boolean(lighting) && lighting.mode === mode && (mode !== 1 || lighting.color.toLowerCase() === color);
        button.setAttribute("aria-pressed", String(on));
      }
      for (const button of document.querySelectorAll("[data-quick-timer]")) button.disabled = !available;
      const slider = $("#quick-brightness");
      const { reported, applying } = brightness.view();
      slider.disabled = !available || applying !== null;
      const level = applying ?? reported;
      if ((document.activeElement !== slider || applying !== null) && !busy && level !== null) slider.value = String(level);
      if (document.activeElement !== slider || applying !== null)
        $("#quick-brightness-value").textContent = applying !== null ? `Applying level ${applying}…`
          : reported !== null ? `Level ${reported} of 6` : "Not reported yet";
      $("#quick-unavailable").textContent = link().help;
      $("#quick-unavailable").hidden = ready();
    }

    function update(next) {
      snapshot = next;
      loaded = true;
      const banner = bannerFor(snapshot), node = $("#global-banner");
      node.hidden = !banner;
      if (banner) {
        node.dataset.level = banner.level;
        $("#global-banner-text").textContent = banner.text;
      }
      renderQuick();
      renderHealth();
    }

    buildSwatches();
    const slider = $("#quick-brightness");
    slider.oninput = () => { $("#quick-brightness-value").textContent = `Level ${slider.value} of 6`; };
    slider.onchange = () => {
      const value = Number(slider.value);
      send(async () => {
        const ack = await brightness.apply(value);
        return ack.status === "applied" ? `Screen brightness is ${ack.value}. Confirmed by the device.`
          : `The device did not change brightness (${ack.status}).`;
      });
    };
    for (const button of document.querySelectorAll("[data-quick-timer]")) {
      button.onclick = () => send(() => productivity().quickTimer(Number(button.dataset.quickTimer)));
    }
    renderQuick();
    return { navigate, update, renderQuick };
  }

  root.Cgdn1Shell = { init, route, connection, safely, setDirty, createTransport,
    health, historyRow, restoreRow, evaluateQuietHours, verdict, bannerFor, VIEWS, SWATCHES };
})(typeof window === "undefined" ? globalThis : window);
