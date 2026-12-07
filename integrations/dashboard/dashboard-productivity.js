"use strict";

(function (root) {
  const states = ["Idle", "Running", "Paused", "Complete", "Cancelled", "Ready"];
  const dispositions = ["Upcoming", "Awaiting acknowledgement", "Snoozed", "Dismissed", "Expired"];
  const phases = ["Focus", "Short break", "Long break"];
  const presets = { classic: [25, 5, 15, 4], extended: [50, 10, 20, 4], short: [15, 5, 15, 4] };
  const duration = seconds => {
    const value = Math.max(0, Math.floor(seconds));
    const parts = [Math.floor(value / 3600), Math.floor(value / 60) % 60, value % 60];
    return (parts[0] ? parts : parts.slice(1)).map(n => String(n).padStart(2, "0")).join(":");
  };
  const active = row => row && [1, 2, 5].includes(row[0]);
  const localDate = (epoch, offset) => new Date((epoch + offset * 60) * 1000).toISOString().slice(0, 16);
  const epoch = (input, offset) => Date.parse(`${input}:00Z`) / 1000 - offset * 60;
  const printable = value => !/[^ -~]/.test(value);
  const when = ts => new Date(ts * 1000).toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" });

  function init({ liveCommand, onScheduleChange }) {
    const get = id => document.getElementById(`productivity-${id}`);
    const focus = get("focus"), timer = get("timer"), schedule = get("schedule"), policy = get("policy");
    if (!focus) return null;
    let live = null, plan = null, sample = performance.now(), busy = false, loading = false;
    let editId = 0, draftRevision = null, edited = false, policyEdited = false;
    let listSignature = "";
    const feedback = text => { get("feedback").textContent = text; };
    const make = (tag, content) => {
      const node = document.createElement(tag);
      if (content) node.textContent = content;
      return node;
    };
    function button(label, callback) {
      const node = make("button", label);
      node.type = "button";
      node.onclick = callback;
      return node;
    }
    const input = (form, name) => form.elements.namedItem(name);
    const read = (form, name) => input(form, name).value;
    const checked = (form, name) => input(form, name).checked;
    const online = () => Number.isInteger(live?.sessions?.ts) && Number.isInteger(live.ts) &&
      live.sessions.ts <= live.ts && live.ts - live.sessions.ts + (performance.now() - sample) / 1000 < 45;

    async function request(url, body) {
      const headers = body ? { "Content-Type": "application/json" } : undefined;
      const response = await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(5000),
        ...(body ? { method: "POST", headers, body: JSON.stringify(body) } : {}) });
      const value = await response.json();
      if (!response.ok) {
        const error = new Error(value.error || (response.status === 409 ? "Schedule changed on another client." : "Request unavailable."));
        error.status = response.status;
        error.value = value;
        throw error;
      }
      return value;
    }

    async function run(command) {
      if (busy || !online()) return;
      busy = true;
      feedback("Waiting for device acknowledgement…");
      renderSessions();
      try {
        const ack = await liveCommand({ op: "productivity", command });
        feedback(ack.status === "applied" ? "Applied on device." : "The device rejected that action. Refresh the session state and try again.");
        await refresh();
      } catch (error) { feedback(error.message); }
      finally { busy = false; renderSessions(); }
    }

    function startTimer(minutes, label = "") {
      const index = live?.sessions?.sessions?.slice(0, 3).findIndex(row => !active(row));
      if (!Number.isInteger(index) || index < 0) return feedback("All three timers are in use.");
      if (!printable(label)) return feedback("Use regular ASCII characters for the OLED label.");
      return run(`timer start ${index} ${minutes * 60}${label ? ` ${label}` : ""}`);
    }

    const quick = [1, 5, 10, 15, 25, 30, 45, 60].map(minutes =>
      button(`${minutes} min`, () => startTimer(minutes)));
    get("presets").append(...quick);
    timer.onsubmit = event => {
      event.preventDefault();
      startTimer(Number(read(timer, "minutes")), read(timer, "title"));
    };
    const cards = Array.from({ length: 5 }, (_, index) => {
      const stopwatch = index === 3, isFocus = index === 4;
      const title = make("strong"), status = make("p"), actions = make("div");
      actions.className = "btn-row";
      const holder = isFocus ? get("focus-session") : stopwatch ? get("stopwatch") : get("timers");
      const card = make("div");
      card.className = "productivity-session";
      const target = stopwatch ? "stopwatch" : isFocus ? "focus" : "timer";
      const send = (verb, extra = "") => run(`${target} ${verb}${index < 3 ? ` ${index}` : ""}${extra}`);
      const definitions = {
        start: button("Start stopwatch", () => send("start")),
        toggle: button("Pause", () => send(live.sessions.sessions[index][0] === 1 ? "pause" : "resume")),
        cancel: button(isFocus ? "End" : "Cancel", () => {
          if (!isFocus || confirm("End this focus cycle?")) send("cancel");
        }),
        restart: button("Restart", () => {
          if (!active(live.sessions.sessions[index]) || confirm("Restart and discard elapsed time?")) send("restart");
        }),
        extend: button("Add 1 min", () => send("extend", " 60")),
        reset: button("Reset", () => {
          if (!live.sessions.sessions[index][1] || confirm("Reset the stopwatch?")) send("reset");
        }),
        lap: button("Record lap", () => send("lap")),
        clearLaps: button("Clear laps", () => {
          if (confirm("Clear all stopwatch laps?")) send("clear-laps");
        }),
        skip: button("Skip phase", () => send("skip")),
        oled: button("Select for OLED", () => run(`view select ${isFocus ? 3 : stopwatch ? 2 : 1} ${index < 3 ? index : 0}`)),
      };
      definitions.oled.dataset.advanced = "";
      actions.append(...Object.values(definitions));
      card.append(title, status, actions);
      holder.append(card);
      return { card, title, status, definitions };
    });

    function renderSessions() {
      const available = online();
      const rows = available ? live.sessions.sessions : [];
      const gap = available ? Math.max(0, live.ts - live.sessions.ts + (performance.now() - sample) / 1000) : 0;
      get("status").textContent = available ? "Device connected · Sessions reset if it reboots" : "Device state unavailable. Timers continue locally while the unit stays powered.";
      quick.forEach(item => { item.disabled = !available || busy || rows.slice(0, 3).every(active); });
      timer.querySelector("button").disabled = !available || busy || rows.slice(0, 3).every(active);
      focus.querySelector("button").disabled = !available || busy || active(rows[4]);
      policy.querySelector("button").disabled = !available || busy;
      for (const [i, card] of cards.entries()) {
        const row = rows[i], stopwatch = i === 3, isFocus = i === 4;
        const title = i < 3 ? `Timer ${i + 1}` : stopwatch ? "Stopwatch" : "Focus cycle";
        card.title.textContent = row?.[3] ? `${title} · ${row[3]}` : title;
        // Unused timer slots stay out of the way until one is started.
        card.card.hidden = i < 3 && (!row || row[0] === 0 || row[0] === 4);
        if (row) {
          const elapsed = row[1] + (row[0] === 1 ? gap : 0);
          const value = stopwatch ? Math.floor(elapsed) : Math.ceil(Math.max(0, row[2] - elapsed));
          const awaiting = row[0] === 1 && !stopwatch && value === 0;
          card.status.textContent = `${isFocus ? `${phases[live.sessions.phase]} ${live.sessions.cycle} · ` : ""}${duration(value)} · ${awaiting ? "Awaiting device update" : states[row[0]]}`;
        } else card.status.textContent = "Unavailable";
        const laps = stopwatch && row ? live.sessions.laps_ms : null;
        if (laps?.length) {
          const summary = laps.map((total, index) => {
            const split = total - (laps[index - 1] || 0);
            return `Lap ${index + 1}: ${(split / 1000).toFixed(2)} s (${(total / 1000).toFixed(2)} s total)`;
          });
          card.status.textContent += " | " + summary.join(" | ");
        }
        const enabled = {
          lap: Array.isArray(laps) && laps.length < 4 && row[0] === 1,
          clearLaps: Boolean(laps?.length),
          start: stopwatch && row && !active(row), toggle: active(row), cancel: !stopwatch && active(row),
          restart: !stopwatch && row?.[0] > 0, extend: i < 3 && active(row) && row[2] <= 86340,
          reset: stopwatch && row?.[0] > 0, skip: isFocus && active(row), oled: Boolean(row),
        };
        card.definitions.toggle.textContent = row?.[0] === 1 ? "Pause" : "Resume";
        for (const [key, element] of Object.entries(card.definitions)) {
          element.hidden = !enabled[key];
          element.disabled = busy || !available;
        }
      }
    }

    input(focus, "preset").onchange = () => {
      const preset = presets[read(focus, "preset")];
      if (preset) ["work", "rest", "long", "cycles"].forEach((name, i) => { input(focus, name).value = preset[i]; });
    };
    focus.onsubmit = event => {
      event.preventDefault();
      const label = read(focus, "label");
      if (!printable(label)) return feedback("Use regular ASCII characters for the OLED label.");
      const custom = read(focus, "preset") === "custom";
      const detailed = get("focus").closest("[data-mode]")?.dataset.mode === "advanced";
      if (custom && !detailed) return feedback("Switch Productivity to Advanced to configure a custom focus cycle.");
      const values = ["work", "rest", "long", "cycles"].map(name => Number(read(focus, name)));
      run(`focus start ${values.join(" ")} ${Number(checked(focus, "automatic"))} ${Number(checked(focus, "notify"))} ${read(focus, "environment")}${label ? ` ${label}` : ""}`);
    };
    function showPolicy() {
      const bits = live?.sessions?.policy?.[Number(read(policy, "category"))];
      if (bits == null) return;
      ["enabled", "oled", "led", "wake"].forEach((name, i) => { input(policy, name).checked = Boolean(bits & (1 << i)); });
    }
    policy.oninput = event => {
      policyEdited = event.target.name !== "category";
      if (!policyEdited) showPolicy();
    };
    policy.onsubmit = async event => {
      event.preventDefault();
      const bits = ["enabled", "oled", "led", "wake"].reduce((out, name, i) => out | (Number(checked(policy, name)) << i), 0);
      await run(`policy set ${read(policy, "category")} ${bits}`);
    };

    const offset = -new Date().getTimezoneOffset();
    const weekdays = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].map((name, i) => {
      const label = make("label", name), field = make("input");
      field.type = "checkbox";
      field.value = String(1 << i);
      label.prepend(field);
      get("days").append(label);
      return field;
    });
    get("zone").textContent = `Times shown in ${Intl.DateTimeFormat().resolvedOptions().timeZone}. Recurrence follows the saved UTC offset.`;
    input(schedule, "offset").value = offset;
    input(schedule, "template").onchange = () => {
      input(schedule, "title").value = read(schedule, "template") === "Open windows when appropriate" ? "Check window ventilation" : read(schedule, "template");
    };
    function markDraft() {
      if (!edited) draftRevision = plan?.revision ?? null;
      edited = true;
      get("draft").textContent = "Unsaved reminder draft. Switch to Advanced to review recurrence and other options.";
    }
    schedule.oninput = markDraft;
    schedule.onreset = () => {
      edited = false;
      editId = 0;
      draftRevision = null;
      get("draft").textContent = "";
      setTimeout(() => { input(schedule, "offset").value = offset; }, 0);
    };
    function edit(item) {
      if (edited && !confirm("Replace the unsaved reminder draft?")) return;
      editId = item.id;
      edited = true;
      draftRevision = plan.revision;
      for (const key of ["title", "body", "kind", "repeat", "offset", "interval"]) input(schedule, key).value = key === "interval" && !item.interval ? 60 : item[key];
      input(schedule, "enabled").checked = item.enabled;
      input(schedule, "start").value = localDate(item.start, item.offset);
      input(schedule, "end").value = item.end ? localDate(item.end, item.offset) : "";
      weekdays.forEach(field => { field.checked = Boolean(item.days & Number(field.value)); });
      get("draft").textContent = `Editing ${item.title}. The stored definition stays active until you save.`;
      const section = schedule.closest("details");
      if (section) section.open = true;
      input(schedule, "title").focus();
    }

    async function saveSchedule(change) {
      const { csrf } = await request("/api/v1/control/session");
      plan = await request("/api/v1/productivity/schedule", { csrf, ...change });
      renderAgenda();
    }

    schedule.onsubmit = async event => {
      event.preventDefault();
      if (!plan || busy) return;
      const zone = Number(read(schedule, "offset"));
      const start = read(schedule, "start") ? epoch(read(schedule, "start"), zone) : plan.ts + Number(read(schedule, "minutes")) * 60;
      const end = read(schedule, "end") ? epoch(read(schedule, "end"), zone) : 0;
      const days = weekdays.reduce((bits, field) => bits | (field.checked ? Number(field.value) : 0), 0);
      const item = { id: editId, title: read(schedule, "title"), body: read(schedule, "body"),
        kind: read(schedule, "kind"), repeat: read(schedule, "repeat"), start, offset: zone, end, days,
        interval: read(schedule, "repeat") === "interval" ? Number(read(schedule, "interval")) : 0,
        enabled: checked(schedule, "enabled") };
      if (!item.title.trim() || !printable(item.title) || !printable(item.body) || !Number.isInteger(start) ||
          (end && end < start) || (item.repeat === "weekdays" && !days)) return feedback("Check the title, dates, or selected weekdays. OLED text supports ASCII.");
      if (edited && draftRevision != null && draftRevision !== plan.revision) {
        if (!confirm("The schedule changed elsewhere. Review your draft and choose OK to apply it to the latest schedule.")) return;
      }
      busy = true;
      try {
        await saveSchedule({ op: "save", revision: plan.revision, item });
        schedule.reset();
        feedback("Reminder schedule saved on the Router.");
      } catch (error) {
        if (error.status === 409 && Array.isArray(error.value?.definitions)) { plan = error.value; renderAgenda(); }
        feedback(`${error.message} Your draft was kept.`);
      } finally { busy = false; }
    };

    function renderAgenda() {
      const items = plan?.upcoming || [];
      get("next").textContent = !plan ? "Scheduler unavailable." : items.length ? `Next · ${when(items[0].due)} · ${items[0].title}` : "No reminders or alarms in the next two days.";
      get("agenda").replaceChildren(...items.map(item => make("li", `${when(item.due)} · ${item.title}${item.kind === "alarm" ? " · visual alarm" : ""}`)));
      schedule.querySelector("button[type=submit]").disabled = !plan;
      const signature = JSON.stringify(plan?.definitions || []);
      if (signature !== listSignature) {
        listSignature = signature;
        get("definitions").replaceChildren(...(plan?.definitions || []).map(item => {
          const row = make("li", `${item.title} · ${item.repeat} · ${item.enabled ? "Enabled" : "Disabled"} `);
          row.append(button("Edit", () => edit(item)), button("Delete", async () => {
            if (busy || !confirm(`Delete “${item.title}”?`)) return;
            busy = true;
            try { await saveSchedule({ op: "delete", id: item.id, revision: plan.revision }); }
            catch (error) { feedback(error.message); }
            finally { busy = false; }
          }));
          return row;
        }));
      }
      const notices = (online() ? live.events?.events || [] : []).filter(event => event[2] >= 1);
      get("notices").replaceChildren(...notices.map(([id, due, state, category]) => {
        const definitionId = Number(/^d(\d+)-/.exec(id)?.[1]);
        const name = plan?.definitions?.find(item => item.id === definitionId)?.title || (category === 2 ? "Alarm" : "Reminder");
        const row = make("li", `${name} · ${when(due)} · ${dispositions[state]} `);
        if (state === 1) row.append(button("Snooze 5 min", () => run(`event snooze ${id}`)), button("Dismiss", () => run(`event dismiss ${id}`)));
        return row;
      }));
      if (!notices.length) get("notices").append(make("li", "No current or recent reminder alerts."));
    }

    async function refresh(anywhere = false) {
      if (loading || (anywhere !== true && document.getElementById("productivity").hidden)) return;
      loading = true;
      try {
        const [device, definitions] = await Promise.allSettled([
          request("/api/v1/productivity/state"), request("/api/v1/productivity/schedule"),
        ]);
        sample = performance.now();
        live = device.status === "fulfilled" ? device.value : null;
        plan = definitions.status === "fulfilled" ? definitions.value : null;
        if (!policyEdited) showPolicy();
        renderSessions();
        renderAgenda();
        onScheduleChange?.();
      } finally { loading = false; }
    }

    setInterval(() => { if (!document.getElementById("productivity").hidden) renderSessions(); }, 1000);
    setInterval(refresh, 8000);
    function getNextReminder() {
      if (!online() || !Number.isInteger(live.events?.ts) || live.events.ts > live.ts ||
          live.ts - live.events.ts + (performance.now() - sample) / 1000 >= 45) return null;
      const next = live.events.events.filter(row => row[2] < 3 && row[3] === 3)
        .sort((a, b) => a[1] - b[1])[0];
      if (!next) return "No cached reminder";
      const id = Number(/^d(\d+)-/.exec(next[0])?.[1]);
      return plan?.definitions?.find(item => item.id === id)?.title || "Reminder";
    }
    async function quickTimer(minutes) {
      await refresh(true);
      if (!online()) return "Timer not started: device session state is unavailable.";
      if (busy) return "Another timer action is still waiting.";
      feedback("");
      await startTimer(minutes);
      return get("feedback").textContent || "Timer not started.";
    }
    async function scheduleOneShot({ title, body = "", start, kind = "reminder" }) {
      if (!plan) throw new Error("Agenda scheduler is unavailable.");
      const item = { id: 0, title, body, kind, repeat: "once", start, offset, end: 0, days: 0, interval: 0, enabled: true };
      await saveSchedule({ op: "save", revision: plan.revision, item });
      onScheduleChange?.();
    }
    return { refresh, quickTimer, getPreview: () => online() ? live.sessions : null, getNextReminder,
      schedulerReady: () => Boolean(plan), scheduleOneShot };
  }

  root.Cgdn1Productivity = { init, duration };
})(typeof window === "undefined" ? globalThis : window);
