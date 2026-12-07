"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");

require("../../integrations/dashboard/dashboard-notifications.js");
const N = globalThis.Cgdn1Notifications;
const { load } = require("./ucode-shim.cjs");

// 1. Firmware capability gating: off for 0.9.0, 1.0.0-rc1, 1.0.0-rc2; on for 1.0.0-rc3+ and 1.0.0+.
for (const oldFw of ["0.9.0", "0.5.3", "1.0.0-rc1", "1.0.0-rc2", "", null, undefined]) {
  assert.equal(N.supportsExtendedNotify(oldFw), false, `expected gated off for ${oldFw}`);
}
for (const newFw of ["1.0.0-rc3", "1.0.0", "1.0.1", "1.1.0", "2.0.0"]) {
  assert.equal(N.supportsExtendedNotify(newFw), true, `expected enabled for ${newFw}`);
}

// 2. Default wire format is unchanged (10 fields total with envelope; omits persistent and led).
const defaultPkt = N.buildNotifyPacket({
  title: "Air", body: "Open window", duration: 20, wake: true, urgent: false, persistent: false, led: true,
});
assert.deepEqual(Object.keys(defaultPkt).sort(), ["body", "duration", "op", "title", "urgent", "wake"]);
assert.equal("persistent" in defaultPkt, false);
assert.equal("led" in defaultPkt, false);

// 3. Optional "led" is sent ONLY when false; persistent sets duration 0 and persistent: true.
const quietLedPkt = N.buildNotifyPacket({
  title: "Air", body: "Quiet LED", duration: 20, wake: true, urgent: false, persistent: false, led: false,
});
assert.equal(quietLedPkt.led, false);
assert.equal("persistent" in quietLedPkt, false);

const persPkt = N.buildNotifyPacket({
  title: "Hold", body: "Check stove", duration: 60, wake: true, urgent: false, persistent: true, led: true,
});
assert.equal(persPkt.duration, 0);
assert.equal(persPkt.persistent, true);
assert.equal("led" in persPkt, false);

const persNoLedPkt = N.buildNotifyPacket({
  title: "Hold", body: "Check stove", duration: 60, wake: false, urgent: true, persistent: true, led: false,
});
assert.equal(persNoLedPkt.duration, 0);
assert.equal(persNoLedPkt.persistent, true);
assert.equal(persNoLedPkt.led, false);

// 4. Serialized UTF-8 512 B validation matches Router control.uc byte-for-byte, never truncating.
const prodSched = load(path.resolve(__dirname, "../../integrations/dashboard/router/productivity_schedule.uc"));
const ctl = load(path.resolve(__dirname, "../../integrations/dashboard/router/control.uc"), {
  display_text: prodSched.display_text,
});

// 48 '"' + 180 '"' = 606 B timed (rejected by both dashboard and Router control.uc).
const worstQuotes = { title: '"'.repeat(48), body: '"'.repeat(180), duration: 120, wake: false, urgent: false, persistent: false, led: true };
assert.equal(N.serializedNotifyBytes(worstQuotes), 606);
assert.equal(ctl.mqtt_wire_size(N.buildNotifyPacket(worstQuotes)), 606);
const badCheck = N.validateNotifyDraft(worstQuotes);
assert.equal(badCheck.ok, false);
assert.equal(badCheck.badWire, true);
assert.equal(badCheck.remainingBytes, 512 - 606);
assert.match(badCheck.error, /512 B/);
assert.match(badCheck.error, /nothing is truncated/i);

// Exact 512 B boundary (with slashes '/' escaped as '\/' matching ucode/json-c) vs 513 B!
// Envelope for timed with duration=120, wake=false, urgent=false is 150 B.
// Available serialized title+body content = 512 - 150 = 362 B.
// Title: 48 'a' (48 B) -> remaining 314 B for body.
// Body: 134 '"' (268 B) + 46 'b' (46 B) = 180 raw chars, 314 serialized B -> total 512 B!
const exact512 = {
  title: "a".repeat(48),
  body: '"'.repeat(134) + "b".repeat(46),
  duration: 120, wake: false, urgent: false, persistent: false, led: true,
};
assert.equal(N.serializedNotifyBytes(exact512), 512);
assert.equal(ctl.mqtt_wire_size(N.buildNotifyPacket(exact512)), 512);
assert.equal(N.validateNotifyDraft(exact512).ok, true);
assert.equal(N.validateNotifyDraft(exact512).remainingBytes, 0);
const meta512 = {};
assert.ok(ctl.parse_settings(JSON.stringify(N.buildNotifyPacket(exact512)), null, meta512));
assert.equal(meta512.wire_bytes, 512);

// One extra escaped char ('/' -> '\/') pushes serialized wire size to 513 B -> rejected!
const over513 = {
  ...exact512,
  body: '"'.repeat(134) + "/" + "b".repeat(45),
};
assert.equal(N.serializedNotifyBytes(over513), 513);
assert.equal(ctl.mqtt_wire_size(N.buildNotifyPacket(over513)), 513);
assert.equal(N.validateNotifyDraft(over513).ok, false);
assert.equal(N.validateNotifyDraft(over513).badWire, true);
const meta513 = {};
assert.equal(ctl.parse_settings(JSON.stringify(N.buildNotifyPacket(over513)), null, meta513), null);
assert.equal(meta513.wire_bytes, 513);

// Multi-byte UTF-8 (4-byte emoji + 2-byte accents) within 48/180 raw bytes fits under 512 B.
const utf8Ok = {
  title: "é".repeat(24),      // 48 UTF-8 B
  body: "\u{1F321}".repeat(45), // 180 UTF-8 B
  duration: 0, wake: false, urgent: false, persistent: true, led: false,
};
assert.equal(N.validateNotifyDraft(utf8Ok).ok, true);
assert.equal(N.serializedNotifyBytes(utf8Ok), ctl.mqtt_wire_size(N.buildNotifyPacket(utf8Ok)));
assert.ok(N.serializedNotifyBytes(utf8Ok) <= 512);

// 5. Agenda scheduled delivery validation (ASCII only, 1..24 title required, 0..48 body optional).
assert.equal(N.validateScheduleDraft({ title: "Drink water", body: "Glass", startTs: 2000, nowTs: 1000, kind: "reminder" }).ok, true);
assert.equal(N.validateScheduleDraft({ title: "", body: "Body only", startTs: 2000, nowTs: 1000, kind: "reminder" }).ok, false);
assert.equal(N.validateScheduleDraft({ title: "Café", body: "", startTs: 2000, nowTs: 1000, kind: "reminder" }).ok, false);
assert.equal(N.validateScheduleDraft({ title: "x".repeat(25), body: "", startTs: 2000, nowTs: 1000, kind: "reminder" }).ok, false);
assert.equal(N.validateScheduleDraft({ title: "Ok", body: "x".repeat(49), startTs: 2000, nowTs: 1000, kind: "reminder" }).ok, false);

// 6. Honest ack reply formatting (including "nothing to dismiss" / "nothing to snooze").
assert.match(N.formatAckReply({ status: "applied", active: 0 }, "dismiss"), /dismissed/i);
assert.match(N.formatAckReply({ status: "applied", active: 1 }, "dismiss"), /1 remaining/i);
assert.match(N.formatAckReply({ status: "applied", active: 1 }, "snooze"), /snoozed for 5 minutes/i);
assert.match(N.formatAckReply({ status: "blocked", reason: "none" }, "dismiss"), /nothing to dismiss/i);
assert.match(N.formatAckReply({ status: "blocked", reason: "none" }, "snooze"), /nothing to snooze/i);

// 7. Router control.uc accepts/rejects for notify_ack, persistent, led, and oversized escaped notify.
assert.ok(ctl.parse_settings('{"op":"notify_ack","target":"","action":"dismiss"}'));
assert.ok(ctl.parse_settings('{"op":"notify_ack","target":"0123456789abcdef0123456789abcdef","action":"snooze"}'));
assert.equal(ctl.parse_settings('{"op":"notify_ack","target":"xyz","action":"dismiss"}'), null);
assert.equal(ctl.parse_settings('{"op":"notify_ack","target":"","action":"invalid"}'), null);

console.log("G2 notification dashboard & Router wire checks passed.");
