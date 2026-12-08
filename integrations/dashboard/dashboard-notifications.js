"use strict";

(function (root) {
  const MAX_WIRE_BYTES = 512;
  const MAX_TITLE_BYTES = 48;
  const MAX_BODY_BYTES = 180;
  const SCHED_TITLE_MAX = 24;
  const SCHED_BODY_MAX = 48;
  const CONTROLS_RE = /[\u0000-\u001f\u007f-\u009f]/;
  const NON_ASCII_RE = /[^ -~]/;
  const encoder = new TextEncoder();

  function utf8Bytes(text) {
    return encoder.encode(String(text || "")).length;
  }

  function supportsExtendedNotify(fw) {
    if (typeof fw !== "string" || !fw.trim()) return false;
    const m = /^(\d+)\.(\d+)\.(\d+)(?:-rc(\d+))?/.exec(fw.trim());
    if (!m) return false;
    const major = Number(m[1]), minor = Number(m[2]), patch = Number(m[3]);
    if (major !== 1) return major > 1;
    if (minor > 0 || patch > 0) return true;
    return m[4] === undefined ? true : Number(m[4]) >= 3;
  }

  function buildNotifyPacket({ title = "", body = "", duration = 20, wake = true, urgent = false, persistent = false, led = true }) {
    const packet = {
      op: "notify",
      title: String(title),
      body: String(body),
      duration: persistent ? 0 : Number(duration),
      wake: Boolean(wake),
      urgent: Boolean(urgent),
    };
    if (persistent) packet.persistent = true;
    if (led === false) packet.led = false;
    return packet;
  }

  function serializedNotifyBytes(draft) {
    const wireObj = {
      v: 1,
      ts: 4294967295,
      ttl: 15,
      id: "00000000000000000000000000000000",
      ...buildNotifyPacket(draft),
    };
    // Account for OpenWrt ucode/json-c escaping '/' as '\/' so the browser never underestimates.
    const serialized = JSON.stringify(wireObj).replace(/\//g, "\\/");
    return utf8Bytes(serialized);
  }

  function validateNotifyDraft(draft) {
    const title = String(draft.title ?? "");
    const body = String(draft.body ?? "");
    const persistent = Boolean(draft.persistent);
    const duration = Number(draft.duration);
    const titleBytes = utf8Bytes(title);
    const bodyBytes = utf8Bytes(body);
    const badTitle = titleBytes > MAX_TITLE_BYTES || CONTROLS_RE.test(title);
    const badBody = bodyBytes > MAX_BODY_BYTES || CONTROLS_RE.test(body);
    const emptyBody = !body.trim();
    const badDuration = persistent ? duration !== 0 : (!Number.isInteger(duration) || duration < 5 || duration > 120);
    const wireBytes = serializedNotifyBytes({ ...draft, title, body, duration: persistent ? 0 : (Number.isFinite(duration) ? duration : 20), persistent });
    const remainingBytes = MAX_WIRE_BYTES - wireBytes;
    const badWire = wireBytes > MAX_WIRE_BYTES;
    let error = "";
    if (CONTROLS_RE.test(title) || CONTROLS_RE.test(body)) {
      error = "Use single-line plain text without control characters.";
    } else if (titleBytes > MAX_TITLE_BYTES) {
      error = `Title is ${titleBytes - MAX_TITLE_BYTES} B over the ${MAX_TITLE_BYTES} B limit. Shorten it — nothing is truncated.`;
    } else if (bodyBytes > MAX_BODY_BYTES) {
      error = `Message is ${bodyBytes - MAX_BODY_BYTES} B over the ${MAX_BODY_BYTES} B limit. Shorten it — nothing is truncated.`;
    } else if (badWire) {
      error = `Message is ${wireBytes - MAX_WIRE_BYTES} B over the ${MAX_WIRE_BYTES} B device limit (quotes, backslashes, slashes, and accents take extra bytes). Shorten the text — nothing is truncated.`;
    } else if (badDuration) {
      error = "Duration must be a whole number from 5 to 120 seconds.";
    }
    return {
      ok: !badTitle && !badBody && !emptyBody && !badDuration && !badWire,
      titleBytes, bodyBytes, wireBytes, remainingBytes,
      badTitle, badBody, badWire, emptyBody, badDuration, error,
    };
  }

  function validateScheduleDraft({ title = "", body = "", startTs = 0, nowTs = 0, kind = "reminder" }) {
    const t = String(title), b = String(body);
    const titleBytes = utf8Bytes(t), bodyBytes = utf8Bytes(b);
    const badTitle = !t.trim() || titleBytes > SCHED_TITLE_MAX || NON_ASCII_RE.test(t);
    const badBody = bodyBytes > SCHED_BODY_MAX || NON_ASCII_RE.test(b);
    const badTime = !Number.isInteger(startTs) || startTs <= nowTs;
    const badKind = kind !== "reminder" && kind !== "alarm";
    let error = "";
    if (NON_ASCII_RE.test(t) || NON_ASCII_RE.test(b)) error = "Scheduled Agenda items support regular ASCII characters only.";
    else if (!t.trim()) error = "Add a short title (1–24 characters) to schedule in Agenda.";
    else if (titleBytes > SCHED_TITLE_MAX) error = `Agenda title is ${titleBytes - SCHED_TITLE_MAX} chars over the ${SCHED_TITLE_MAX}-char limit. Nothing is truncated.`;
    else if (bodyBytes > SCHED_BODY_MAX) error = `Agenda message is ${bodyBytes - SCHED_BODY_MAX} chars over the ${SCHED_BODY_MAX}-char limit. Nothing is truncated.`;
    else if (badTime) error = "Choose a future time for scheduled delivery.";
    else if (badKind) error = "Choose Reminder or Visual alarm.";
    return { ok: !badTitle && !badBody && !badTime && !badKind, titleBytes, bodyBytes, badTitle, badBody, error };
  }

  function formatAckReply(ack, action) {
    if (!ack || typeof ack !== "object") return "No confirmation from the device.";
    if (ack.status === "applied") {
      if (action === "snooze") return "Persistent notification snoozed for 5 minutes.";
      const rem = Number.isInteger(ack.active) && ack.active > 0 ? ` (${ack.active} remaining)` : "";
      return `Persistent notification dismissed.${rem}`;
    }
    if (ack.status === "blocked" && ack.reason === "none") {
      return action === "snooze"
        ? "Nothing to snooze — no active persistent notification."
        : "Nothing to dismiss — no persistent notification is active.";
    }
    return `Device did not apply the request (${ack.status || "unconfirmed"}).`;
  }

  function init({ state, liveCommand, getProductivity, getSnapshot }) {
    const $ = id => document.getElementById(id);
    const form = $("notification-fixture");
    const titleEl = $("message-title");
    const bodyEl = $("message");
    if (!form || !titleEl || !bodyEl) return null;

    const durEl = $("notification-duration");
    const wakeEl = $("notification-wake");
    const ledEl = $("notification-led");
    const urgentEl = $("notification-urgent");
    const modeNowEl = $("notify-delivery-now");
    const modeSchedEl = $("notify-delivery-schedule");
    const timedEl = $("notify-mode-timed");
    const persistentEl = $("notify-mode-persistent");
    const schedAtEl = $("notify-sched-at");
    const schedKindEl = $("notify-sched-kind");
    const feedbackEl = $("notification-feedback");
    const ackDismissBtn = $("notify-ack-dismiss");
    const ackSnoozeBtn = $("notify-ack-snooze");
    const ackOutEl = $("notify-ack-feedback");
    const submitBtn = form.querySelector("button[type='submit']");

    let ackBusy = false;
    let sendBusy = false;

    const isScheduleMode = () => Boolean(modeSchedEl?.checked);
    const isPersistent = () => Boolean(persistentEl?.checked && !persistentEl.disabled);

    function extendedSupported() {
      const snap = getSnapshot?.();
      if (snap?.fixture) return true;
      return supportsExtendedNotify(state.gatewayFirmware || snap?.status?.data?.fw || "");
    }

    function localIso(epochSec) {
      const offset = -new Date().getTimezoneOffset();
      return new Date((epochSec + offset * 60) * 1000).toISOString().slice(0, 16);
    }

    function parseLocalEpoch(value) {
      if (!value) return 0;
      const offset = -new Date().getTimezoneOffset();
      const ms = Date.parse(`${value}:00Z`);
      return Number.isFinite(ms) ? Math.floor(ms / 1000 - offset * 60) : 0;
    }

    function setScheduleDelay(minutes) {
      const target = Math.floor(Date.now() / 1000) + minutes * 60;
      if (schedAtEl) schedAtEl.value = localIso(target);
      render();
    }

    function updateCapabilities() {
      const ext = extendedSupported();
      const fw = state.gatewayFirmware || getSnapshot?.()?.status?.data?.fw || "";
      const schedAvail = Boolean(getProductivity?.()?.schedulerReady?.());

      if (modeSchedEl) {
        modeSchedEl.disabled = !schedAvail;
        if (!schedAvail && modeSchedEl.checked && modeNowEl) modeNowEl.checked = true;
      }
      const schedHint = $("notify-sched-unavail");
      if (schedHint) schedHint.hidden = schedAvail;

      if (persistentEl) {
        persistentEl.disabled = !ext;
        if (!ext && persistentEl.checked && timedEl) timedEl.checked = true;
      }
      if (ledEl) {
        ledEl.disabled = !ext;
        if (!ext) ledEl.checked = true;
      }
      const compatNote = $("notify-compat-note");
      if (compatNote) {
        compatNote.hidden = ext || !fw;
        compatNote.textContent = !ext && fw
          ? `Persistent mode, per-message LED toggle, and dashboard dismiss require newer firmware (device runs ${fw}).`
          : "";
      }
      const canAck = ext && state.liveControls && !ackBusy;
      if (ackDismissBtn) ackDismissBtn.disabled = !canAck;
      if (ackSnoozeBtn) ackSnoozeBtn.disabled = !canAck;
      render();
    }

    function render() {
      const sched = isScheduleMode();
      const pers = isPersistent();
      $("notify-immediate-opts").hidden = sched;
      $("notify-schedule-opts").hidden = !sched;
      $("notify-duration-wrap").hidden = pers;
      $("notify-persistent-note").hidden = !pers;
      $("notify-ack-bar").hidden = sched;

      const wireEl = $("notify-wire-meter");
      const valEl = $("message-validation");
      if (submitBtn) submitBtn.textContent = sched ? "Schedule in Agenda" : "Send notification";

      if (sched) {
        if (schedAtEl && !schedAtEl.value) schedAtEl.value = localIso(Math.floor(Date.now() / 1000) + 900);
        const startTs = parseLocalEpoch(schedAtEl?.value || "");
        const check = validateScheduleDraft({
          title: titleEl.value, body: bodyEl.value, startTs,
          nowTs: Math.floor(Date.now() / 1000), kind: schedKindEl?.value || "reminder",
        });
        $("title-count").value = `${check.titleBytes} / ${SCHED_TITLE_MAX} ASCII (required)`;
        $("count").value = `${check.bodyBytes} / ${SCHED_BODY_MAX} ASCII (optional)`;
        if (wireEl) { wireEl.hidden = true; wireEl.textContent = ""; }
        titleEl.setAttribute("aria-invalid", String(check.badTitle));
        bodyEl.setAttribute("aria-invalid", String(check.badBody));
        if (valEl) valEl.textContent = check.error || "Schedules a one-time item in the existing Agenda below.";
        if (submitBtn) submitBtn.disabled = sendBusy || !check.ok;
      } else {
        const check = validateNotifyDraft({
          title: titleEl.value, body: bodyEl.value,
          duration: pers ? 0 : Number(durEl.value),
          wake: wakeEl.checked, urgent: urgentEl.checked,
          persistent: pers, led: ledEl ? ledEl.checked : true,
        });
        $("title-count").value = `${check.titleBytes} / ${MAX_TITLE_BYTES} bytes`;
        $("count").value = `${check.bodyBytes} / ${MAX_BODY_BYTES} bytes`;
        if (wireEl) {
          wireEl.hidden = false;
          wireEl.dataset.state = check.badWire ? "bad" : (check.remainingBytes <= 48 ? "warn" : "ok");
          wireEl.textContent = check.badWire
            ? `Wire size: ${check.wireBytes} / ${MAX_WIRE_BYTES} B (${check.wireBytes - MAX_WIRE_BYTES} B over limit)`
            : `Wire size: ${check.wireBytes} / ${MAX_WIRE_BYTES} B (${check.remainingBytes} B remaining)`;
        }
        titleEl.setAttribute("aria-invalid", String(check.badTitle || check.badWire));
        bodyEl.setAttribute("aria-invalid", String(check.badBody || check.badWire));
        if (valEl) valEl.textContent = check.error || "Send a message to the device screen over your home network.";
        if (submitBtn) submitBtn.disabled = sendBusy || !check.ok;
      }

      const screenEl = $("screen");
      if (screenEl) screenEl.textContent = [titleEl.value, bodyEl.value].filter(Boolean).join("\n") || "Your message";
      const canvas = $("notify-oled-canvas");
      if (root.Cgdn1OledPreview && canvas) {
        root.Cgdn1OledPreview.renderNotification(canvas, {
          title: titleEl.value, body: bodyEl.value,
          urgent: !sched && urgentEl.checked,
          persistent: !sched && pers,
        });
      }
    }

    async function followNotification(id, seconds, generation, persistent) {
      const end = Date.now() + (persistent ? 36 : (seconds + 36)) * 1000;
      const visible = {
        displayed: persistent ? "Displayed on device (persistent until acknowledged)." : "Device displayed the notification.",
        completed: "Display duration completed.",
        dismissed: "Device confirmed dismissal.",
        snoozed: "Device confirmed 5 min snooze.",
        expired_before_display: "Expired before display.",
        cleared: "Device cleared the notification.",
        dropped: "Device dropped the notification.",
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
          feedbackEl.value = visible[msg.response];
          if (msg.response !== "displayed") return;
          displayed = true;
          if (persistent) return;
        } catch { /* Resume bounded polling */ }
      }
      if (generation === state.noticeGeneration) {
        feedbackEl.value = displayed ? "Display confirmed. Completion unconfirmed." : "Display unconfirmed.";
      }
    }

    async function sendAck(action) {
      if (ackBusy || !state.liveControls || !extendedSupported()) return;
      ackBusy = true;
      updateCapabilities();
      if (ackOutEl) ackOutEl.value = "Waiting for the device…";
      try {
        const ack = await liveCommand({ op: "notify_ack", target: "", action });
        if (ackOutEl) ackOutEl.value = formatAckReply(ack, action);
      } catch (error) {
        if (ackOutEl) ackOutEl.value = error?.message || "Device response unconfirmed.";
      } finally {
        ackBusy = false;
        updateCapabilities();
      }
    }

    form.addEventListener("submit", async ev => {
      ev.preventDefault();
      if (submitBtn?.disabled || sendBusy) return;
      const generation = ++state.noticeGeneration;
      sendBusy = true;
      render();
      try {
        if (isScheduleMode()) {
          const prod = getProductivity?.();
          if (!prod?.scheduleOneShot) throw new Error("Agenda scheduler is unavailable.");
          const start = parseLocalEpoch(schedAtEl.value);
          feedbackEl.value = "Saving to Agenda…";
          await prod.scheduleOneShot({
            title: titleEl.value, body: bodyEl.value,
            start, kind: schedKindEl?.value || "reminder",
          });
          feedbackEl.value = "Scheduled in Agenda on the Router.";
          return;
        }
        const pers = isPersistent();
        const ext = extendedSupported();
        const draft = {
          title: titleEl.value, body: bodyEl.value,
          duration: pers ? 0 : Number(durEl.value),
          wake: wakeEl.checked, urgent: urgentEl.checked,
          persistent: ext && pers,
          led: ext ? (ledEl ? ledEl.checked : true) : true,
        };
        const check = validateNotifyDraft(draft);
        if (!check.ok) {
          feedbackEl.value = check.error || "Check the message fields.";
          return;
        }
        feedbackEl.value = state.liveControls ? "Waiting for the device…" : "Validating fixture…";
        if (state.liveControls) {
          const packet = buildNotifyPacket(draft);
          const ack = await liveCommand(packet);
          feedbackEl.value = ack.status === "accepted"
            ? (pers ? "Device accepted persistent notification. Waiting for display…" : "Device queued the message. Display is unconfirmed.")
            : `Device did not queue the message (${ack.status}).`;
          if (ack.status === "accepted" && /^[0-9a-f]{32}$/.test(ack.id)) {
            followNotification(ack.id, ack.duration ?? draft.duration, generation, pers);
          }
          return;
        }
        const setup = await fetch("/api/v1/control/session", { cache: "no-store", signal: AbortSignal.timeout(4000) });
        if (!setup.ok) throw new Error("Fixture unavailable");
        const { csrf } = await setup.json();
        const bodyObj = { ...buildNotifyPacket(draft) };
        delete bodyObj.op;
        const response = await fetch("/api/v1/control/notification", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CGDN1-CSRF": csrf },
          signal: AbortSignal.timeout(4000),
          body: JSON.stringify(bodyObj),
        });
        if (response.status === 429) { feedbackEl.value = "Fixture rate limit reached."; return; }
        if (response.status === 413) { feedbackEl.value = "Message exceeds the 512-byte device limit."; return; }
        const outcome = response.ok ? await response.json() : null;
        feedbackEl.value = outcome?.fixture && outcome.status === "validated"
          ? "Fixture validated. No device message was sent."
          : "Fixture rejected the message.";
      } catch (error) {
        feedbackEl.value = error?.message || (state.liveControls ? "Device response unconfirmed." : "Fixture response unavailable.");
      } finally {
        sendBusy = false;
        render();
      }
    });

    for (const el of [titleEl, bodyEl, durEl, wakeEl, ledEl, urgentEl, modeNowEl, modeSchedEl, timedEl, persistentEl, schedAtEl, schedKindEl]) {
      if (el) {
        el.addEventListener("input", render);
        el.addEventListener("change", render);
      }
    }
    for (const btn of form.querySelectorAll("[data-notify-preset]")) {
      btn.addEventListener("click", () => {
        if (timedEl) timedEl.checked = true;
        durEl.value = btn.dataset.notifyPreset;
        render();
      });
    }
    for (const btn of form.querySelectorAll("[data-notify-delay]")) {
      btn.addEventListener("click", () => setScheduleDelay(Number(btn.dataset.notifyDelay)));
    }
    if (ackDismissBtn) ackDismissBtn.addEventListener("click", () => sendAck("dismiss"));
    if (ackSnoozeBtn) ackSnoozeBtn.addEventListener("click", () => sendAck("snooze"));

    updateCapabilities();
    return { render, updateCapabilities };
  }

  root.Cgdn1Notifications = {
    MAX_WIRE_BYTES, MAX_TITLE_BYTES, MAX_BODY_BYTES,
    utf8Bytes, supportsExtendedNotify, buildNotifyPacket, serializedNotifyBytes,
    validateNotifyDraft, validateScheduleDraft, formatAckReply, init,
  };
})(typeof window === "undefined" ? globalThis : window);
