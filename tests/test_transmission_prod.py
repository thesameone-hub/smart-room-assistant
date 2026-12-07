"""Production ucode tests for V0.4.1 Transmission integration."""
from __future__ import annotations

import json
from pathlib import Path
import re
import secrets
import shutil
import subprocess

import paho.mqtt.client as mqtt
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.reasoncodes import ReasonCodes
import pytest

from integrations.dashboard import backend

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
SHIM = ROOT / "tests" / "fixtures" / "ucode-shim.cjs"
UC_PATH = ROOT / "integrations" / "transmission" / "cgdn1-transmission.uc"
RPC_FIXTURE = ROOT / "tests" / "fixtures" / "transmission-rpc.json"
STATUS_TOPIC = backend.TRANSMISSION_TOPIC
NOW = 1796120060
RPC_FIELDS = (
    "id", "hashString", "name", "status", "percentDone", "rateDownload", "rateUpload",
    "error", "errorString", "leftUntilDone", "sizeWhenDone", "doneDate", "activityDate", "isFinished",
)
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


def _valid_tx_status(obj: dict, now: int) -> bool:
    ov = backend.Overview(lambda: now)
    ov.connected(True)
    wire = json.dumps(obj, separators=(",", ":")).encode("utf-8")
    return len(wire) <= 512 and ov.ingest(STATUS_TOPIC, wire, expiry=180)


def _valid_tx_event(obj: dict, now: int) -> bool:
    if set(obj.keys()) != {"v", "ts", "id", "src", "event", "count", "reason"}:
        return False
    if obj["v"] != 1 or obj["src"] != "transmission" or not (1704067200 <= obj["ts"] <= now and now - obj["ts"] < 300):
        return False
    if not isinstance(obj["id"], str) or not ID_RE.fullmatch(obj["id"]):
        return False
    if obj["event"] not in ("completed", "failed") or not (type(obj["count"]) is int and 1 <= obj["count"] <= 999):
        return False
    if obj["event"] == "completed" and obj["reason"] != "ok":
        return False
    if obj["event"] == "failed" and obj["reason"] not in ("local_error", "tracker_error"):
        return False
    return len(json.dumps(obj, separators=(",", ":")).encode("utf-8")) <= 512


def _valid_notification(obj: dict, now: int) -> bool:
    if set(obj.keys()) != {"v", "ts", "id", "title", "text", "ttl", "urgent"}:
        return False
    if obj["v"] != 1 or type(obj["urgent"]) is not bool or not (type(obj["ttl"]) is int and 5 <= obj["ttl"] <= 120):
        return False
    if not (1704067200 <= obj["ts"] <= now and now - obj["ts"] < obj["ttl"]):
        return False
    if not isinstance(obj["id"], str) or not ID_RE.fullmatch(obj["id"]):
        return False
    for key, lim, empty_ok in (("title", 48, True), ("text", 180, False)):
        t = obj[key]
        if not isinstance(t, str) or len(t.encode("utf-8")) > lim or (not empty_ok and not t.strip(" ")):
            return False
        if any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in t):
            return False
    return len(json.dumps(obj, separators=(",", ":")).encode("utf-8")) <= 512


def _run_uc(script: str, payload: dict | None = None):
    if not NODE:
        pytest.skip("node is required for ucode shim tests")
    run = subprocess.run(
        [NODE, "-e", script, str(SHIM), str(UC_PATH)],
        input=json.dumps(payload or {}),
        capture_output=True,
        text=True,
    )
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


@pytest.fixture
def rpc_cases():
    return json.loads(RPC_FIXTURE.read_text(encoding="utf-8"))


def test_empty_queue_and_payload_budget(rpc_cases):
    res = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const { rpc, now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const m = require(shim).load(uc);
console.log(JSON.stringify({ max: m.MAX_PAYLOAD, out: m.process_rpc(m.default_state(), rpc.empty_queue, now, 60) }));
""",
        {"rpc": rpc_cases, "now": NOW},
    )
    status = res["out"]["status"]
    assert res["out"]["events"] == [] and res["out"]["notifications"] == []
    assert status["avail"] is True and status["err"] is None
    assert status["active"] == 0 and status["queued"] == 0
    assert status["down_bps"] == 0 and status["up_bps"] == 0
    assert status["progress"] is None
    assert status["failed"] == 0 and status["fid"] == 0
    assert status["last_event"] is None and status["last_event_ts"] is None
    wire = json.dumps(status, separators=(",", ":")).encode("utf-8")
    assert len(wire) <= res["max"]
    assert _valid_tx_status(status, NOW)


def test_active_downloads_and_no_progress_notification_spam(rpc_cases):
    res = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const { rpc, now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const m = require(shim).load(uc);
const st = m.default_state();
const a1 = m.process_rpc(st, rpc.active_downloads, now, 60);
const a2 = m.process_rpc(st, rpc.active_downloads_progress_75, now + 30, 60);
console.log(JSON.stringify({ a1, a2 }));
""",
        {"rpc": rpc_cases, "now": NOW},
    )
    s1 = res["a1"]["status"]
    assert res["a1"]["events"] == [] and res["a1"]["notifications"] == []
    assert s1["avail"] is True
    assert s1["active"] == 1 and s1["queued"] == 1
    assert s1["down_bps"] == 1250000 and s1["up_bps"] == 57000
    assert s1["progress"] == 40
    assert s1["failed"] == 0
    assert _valid_tx_status(s1, NOW)
    assert res["a2"]["status"]["progress"] == 50
    assert res["a2"]["events"] == [] and res["a2"]["notifications"] == []


def test_completed_download_emits_single_event_and_notification(rpc_cases):
    res = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const { rpc, now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const m = require(shim).load(uc);
const st = m.default_state();
m.process_rpc(st, rpc.active_downloads, now, 60);
const done = m.process_rpc(st, rpc.completed_download, now + 30, 60);
const done_dup = m.process_rpc(st, rpc.completed_download, now + 60, 60);
console.log(JSON.stringify({ done, done_dup }));
""",
        {"rpc": rpc_cases, "now": NOW},
    )
    status = res["done"]["status"]
    assert len(res["done"]["events"]) == 1 and len(res["done"]["notifications"]) == 1
    ev, note = res["done"]["events"][0], res["done"]["notifications"][0]
    assert ev["event"] == "completed" and ev["count"] == 1 and ev["reason"] == "ok"
    assert ev["id"].startswith("tx-done-")
    assert note["id"] == ev["id"] and note["title"] == "Download complete"
    assert note["urgent"] is False and note["ttl"] == 20
    assert status["last_event"] == "completed" and status["last_event_ts"] == NOW + 30
    assert _valid_tx_status(status, NOW + 30)
    assert _valid_tx_event(ev, NOW + 30)
    assert _valid_notification(note, NOW + 30)
    assert res["done_dup"]["events"] == [] and res["done_dup"]["notifications"] == []
    assert res["done_dup"]["status"]["last_event"] == "completed" and res["done_dup"]["status"]["last_event_ts"] == NOW + 30


def test_failure_transitions_and_warning_ignored(rpc_cases):
    res = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const { rpc, now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const m = require(shim).load(uc);
const st = m.default_state();
m.process_rpc(st, rpc.active_downloads, now, 60);
const warn = m.process_rpc(st, rpc.warning_only, now + 15, 60);
const flocal = m.process_rpc(st, rpc.failed_local, now + 30, 60);
const ftrk = m.process_rpc(st, rpc.failed_tracker, now + 45, 60);
console.log(JSON.stringify({ warn, flocal, ftrk }));
""",
        {"rpc": rpc_cases, "now": NOW},
    )
    assert res["warn"]["status"]["failed"] == 0
    assert res["warn"]["events"] == [] and res["warn"]["notifications"] == []
    assert res["flocal"]["status"]["failed"] == 1 and res["flocal"]["status"]["fid"] != 0
    assert len(res["flocal"]["events"]) == 1 and len(res["flocal"]["notifications"]) == 1
    assert res["flocal"]["events"][0]["event"] == "failed" and res["flocal"]["events"][0]["reason"] == "local_error"
    assert "local error" in res["flocal"]["notifications"][0]["text"]
    assert _valid_tx_event(res["flocal"]["events"][0], NOW + 30)
    assert _valid_notification(res["flocal"]["notifications"][0], NOW + 30)
    assert len(res["ftrk"]["events"]) == 1
    assert res["ftrk"]["events"][0]["reason"] == "tracker_error"
    assert res["ftrk"]["notifications"] == []
    assert res["ftrk"]["status"]["last_event"] == "failed" and res["ftrk"]["status"]["last_event_ts"] == NOW + 45


def test_duplicate_event_id_blocked_even_across_reappearance(rpc_cases):
    res = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const { rpc, now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const m = require(shim).load(uc);
const st = m.default_state();
m.process_rpc(st, rpc.active_downloads, now, 0);
const d1 = m.process_rpc(st, rpc.failed_local, now + 30, 0);
m.process_rpc(st, rpc.empty_queue, now + 60, 0);
const d2 = m.process_rpc(st, rpc.failed_local, now + 90, 0);
console.log(JSON.stringify({ d1, d2 }));
""",
        {"rpc": rpc_cases, "now": NOW},
    )
    assert len(res["d1"]["events"]) == 1 and len(res["d1"]["notifications"]) == 1
    assert res["d2"]["events"] == [] and res["d2"]["notifications"] == []


def test_unavailable_service_and_rpc_session_handshake(rpc_cases):
    res = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const { rpc, now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
let written = [], call = 0, responses = [];
const m = require(shim).load(uc, {
  open: () => ({ write: s => { written.push(s); }, close: () => 0 }),
  unlink: () => true,
  sleep: () => {},
  popen: () => ({ read: () => responses[call++] ?? "", close: () => 0 }),
});
const st = m.default_state();
m.process_rpc(st, rpc.active_downloads, now, 60);
m.process_rpc(st, rpc.completed_download, now + 30, 60);
const unavail = m.unavailable_status(st, now + 90, "unavailable");
const auth_fail = m.unavailable_status(st, now + 95, "auth_failed");

const cfg = { rpc_host: "127.0.0.1", rpc_port: 9091, rpc_path: "/transmission/rpc", rpc_username: "u", rpc_password: "p" };
const body = JSON.stringify(rpc.empty_queue);
responses = [
  "HTTP/1.0 409 Conflict\\r\\nX-Transmission-Session-Id: sid12345\\r\\n\\r\\n",
  "HTTP/1.0 200 OK\\r\\n\\r\\n" + body,
];
const ok_res = m.fetch_rpc(cfg, st);
const handshake_reqs = written.slice();

written = []; call = 0; responses = ["HTTP/1.0 401 Unauthorized\\r\\n\\r\\n<h1>401</h1>"];
const auth_res = m.fetch_rpc(cfg, m.default_state());
const auth_cycle_status = m.unavailable_status(st, now + 100, auth_res.err);

written = []; call = 0; responses = ["", ""];
const down_res = m.fetch_rpc(cfg, m.default_state());
console.log(JSON.stringify({ unavail, auth_fail, ok_res, sid: st.session_id, handshake_reqs, auth_res, auth_cycle_status, down_res }));
""",
        {"rpc": rpc_cases, "now": NOW},
    )
    unavail = res["unavail"]
    assert unavail["avail"] is False and unavail["err"] == "unavailable"
    for field in ("active", "queued", "down_bps", "up_bps", "progress", "failed"):
        assert unavail[field] is None
    assert unavail["last_event"] == "completed" and unavail["last_event_ts"] == NOW + 30
    assert _valid_tx_status(unavail, NOW + 90)

    auth_fail = res["auth_fail"]
    assert auth_fail["avail"] is False and auth_fail["err"] == "auth_failed"
    assert _valid_tx_status(auth_fail, NOW + 95)

    calls = []
    for raw_req in res["handshake_reqs"]:
        head, req_body = raw_req.split("\r\n\r\n", 1)
        req_json = json.loads(req_body)
        assert set(req_json["arguments"]["fields"]) == set(RPC_FIELDS)
        for banned in ("downloadDir", "files", "fileStats", "trackers", "trackerStats", "peers"):
            assert banned not in req_json["arguments"]["fields"]
        m_sid = re.search(r"X-Transmission-Session-Id:\s*(\S+)", head)
        calls.append(m_sid.group(1) if m_sid else None)
    assert res["sid"] == "sid12345" and calls == [None, "sid12345"]
    assert res["ok_res"]["ok"] is True and res["ok_res"]["data"]["result"] == "success"
    assert res["auth_res"] == {"ok": False, "err": "auth_failed"}
    assert res["auth_cycle_status"]["avail"] is False and res["auth_cycle_status"]["err"] == "auth_failed"
    assert res["down_res"] == {"ok": False, "err": "unavailable"}


def test_dashboard_backend_transmission_validation_and_staleness():
    now = [1796120100]
    overview = backend.Overview(lambda: now[0])
    overview.connected(True)
    valid = {
        "v": 1, "ts": now[0] - 10, "src": "transmission", "avail": True, "err": None,
        "active": 1, "queued": 2, "down_bps": 1250000, "up_bps": 45000,
        "progress": 64, "failed": 0, "last_event": "completed", "last_event_ts": now[0] - 60,
    }
    assert overview.ingest(STATUS_TOPIC, json.dumps(valid).encode("utf-8"), expiry=180)
    view = overview.read()["transmission"]
    assert view["state"] == "fresh" and view["data"]["progress"] == 64
    for bad in (
        b" " * 513, b'{"v":1,"v":1}',
        json.dumps(dict(valid, ts=now[0] + 5)).encode(),
        json.dumps(dict(valid, ts=now[0] - 180)).encode(),
        json.dumps(dict(valid, src="other")).encode(),
        json.dumps(dict(valid, err="unavailable")).encode(),
        json.dumps(dict(valid, avail=False, err="unavailable")).encode(),
        json.dumps(dict(valid, avail=False, err=None, active=None, queued=None, down_bps=None, up_bps=None, progress=None, failed=None)).encode(),
        json.dumps(dict(valid, avail=False, err="bogus", active=None, queued=None, down_bps=None, up_bps=None, progress=None, failed=None)).encode(),
        json.dumps(dict(valid, progress=101)).encode(),
        json.dumps(dict(valid, down_bps=-1)).encode(),
        json.dumps(dict(valid, active=0, queued=0, progress=10)).encode(),
        json.dumps(dict(valid, last_event="started")).encode(),
        json.dumps(dict(valid, last_event=None, last_event_ts=now[0] - 60)).encode(),
        json.dumps(dict(valid, last_event="completed", last_event_ts=now[0])).encode(),
        json.dumps(dict(valid, extra=1)).encode(),
    ):
        assert not overview.ingest(STATUS_TOPIC, bad)
    assert overview.read()["transmission"]["data"]["active"] == 1
    now[0] += 180
    stale_view = overview.read()["transmission"]
    assert stale_view["state"] == "stale" and stale_view["data"] is None
    assert overview.ingest(STATUS_TOPIC, b"")
    assert overview.read()["transmission"]["state"] == "missing"


def test_dashboard_mqtt_start_gates_infra_subscription(monkeypatch):
    overview = backend.Overview()
    subscribed = []

    class FixtureClient:
        def __init__(self, **_): pass
        def username_pw_set(self, *_): pass
        def reconnect_delay_set(self, **_): pass
        def connect_async(self, *_):
            self.on_connect(self, None, None, ReasonCodes(PacketTypes.CONNACK), None)
        def subscribe(self, topics):
            subscribed.clear()
            subscribed.extend(t for t, q in topics if q == 1)
        def loop_start(self): pass

    monkeypatch.setattr(mqtt, "Client", FixtureClient)
    backend.mqtt_start(overview, {"broker": "broker.invalid", "username": "u", "password": secrets.token_hex(8)})
    assert STATUS_TOPIC not in subscribed
    backend.mqtt_start(overview, {"broker": "broker.invalid", "username": "u", "password": secrets.token_hex(8), "infra": True})
    assert STATUS_TOPIC in subscribed


def test_v037_firmware_contracts_accept_transmission_notifications(tmp_path, rpc_cases):
    json_dirs = list((ROOT / ".esphome/build").glob("*/managed_components/bblanchon__arduinojson/src"))
    if not json_dirs:
        pytest.skip("build the opt-in profile to materialize pinned ArduinoJson headers")
    cxx = shutil.which("g++") or shutil.which("clang++")
    if not cxx:
        pytest.skip("no host C++ compiler")

    notes = _run_uc(
        """
const [shim, uc] = process.argv.slice(1);
const { rpc, now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const m = require(shim).load(uc);
const st = m.default_state();
m.process_rpc(st, rpc.active_downloads, now, 0);
const n1 = m.process_rpc(st, rpc.completed_download, now + 10, 0).notifications[0];
const n2 = m.process_rpc(st, rpc.failed_local, now + 20, 0).notifications[0];
console.log(JSON.stringify([n1, n2]));
""",
        {"rpc": rpc_cases, "now": NOW},
    )
    done_wire = json.dumps(notes[0], separators=(",", ":"))
    fail_wire = json.dumps(notes[1], separators=(",", ":"))
    cpp = tmp_path / "check_tx_notify.cpp"
    exe = tmp_path / "check_tx_notify.exe"
    cpp.write_text(f'''
#include <cassert>
#include "contracts.h"

using namespace cgdn1_mqtt;

int main() {{
  const uint32_t t_done = {NOW + 12};
  const uint32_t t_fail = {NOW + 22};
  const char *done_json = R"({done_wire})";
  const char *fail_json = R"({fail_wire})";

  JsonDocument d1, d2;
  Notification n1, n2;
  auto r1 = object(done_json, d1);
  assert(r1);
  assert(notification(r1, t_done, n1));
  assert(n1.title == "Download complete");
  assert(!n1.urgent);
  assert(recent_ids().admit(n1, t_done));
  assert(!recent_ids().admit(n1, t_done + 1));

  auto r2 = object(fail_json, d2);
  assert(r2);
  assert(notification(r2, t_fail, n2));
  assert(n2.title == "Download failed");
  assert(!n2.urgent);
  assert(recent_ids().admit(n2, t_fail));
  assert(!recent_ids().admit(n2, t_fail + 1));
  return 0;
}}
''', encoding="utf-8")
    subprocess.run([cxx, "-std=c++17", "-O2", "-o", str(exe), str(cpp), f"-I{ROOT / 'components/cgdn1_mqtt'}", f"-I{json_dirs[0]}"], check=True)
    subprocess.run([str(exe)], check=True)


def test_openwrt_scripts_privacy_and_dashboard_limits():
    uc = UC_PATH.read_text(encoding="utf-8")
    sh = (ROOT / "integrations/transmission/cgdn1-transmission.sh").read_text(encoding="utf-8")
    init = (ROOT / "integrations/transmission/cgdn1-transmission.init").read_text(encoding="utf-8")
    collect_uc = (ROOT / "integrations/dashboard/router/collect.uc").read_text(encoding="utf-8")
    for banned in ('"downloadDir"', '"files"', '"fileStats"', '"trackers"', '"trackerStats"', '"peers"'):
        assert banned not in uc
    assert "cfg.rpc_host != '127.0.0.1'" in uc
    assert "/mnt/media" not in uc and "/mnt/media" not in sh and "/mnt/media" not in init
    assert "/proc/mounts" in sh and "/proc/mounts" in init
    assert "'home/infra/transmission/status'" in collect_uc
    assert (ROOT / "integrations/dashboard/preview.js").stat().st_size < 65536


def test_g4_utf8_sanitization_worst_case_payload_and_acknowledgements(rpc_cases):
    res = _run_uc(
        r"""
const [shim, uc] = process.argv.slice(1);
const { rpc, now } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const m = require(shim).load(uc);
const s1 = m.sanitize_utf8("  \x01\x1fHello\t\n  World\x7f\u0085!  ", 48);
// Multi-byte UTF-8: 16 * 3-byte '€' = 48 B fits; 17 * 3-byte = 51 B truncates cleanly <= 48 B with '..'
const s3_fit = m.sanitize_utf8("\u20ac".repeat(16), 48);
const s3_cut = m.sanitize_utf8("\u20ac".repeat(17), 48);
// 4-byte emoji: 13 * 4 = 52 B -> truncates cleanly at 11 * 4 + 2 = 46 B <= 48 B
const s4_cut = m.sanitize_utf8("\u{1F600}".repeat(13), 48);
// 2-byte latin: 25 * 2 = 50 B -> 23 * 2 + 2 = 48 B
const s2_cut = m.sanitize_utf8("\u00e9".repeat(25), 48);

// Worst-case escaping (48 quotes + max fields) must serialize <= 512 B
const worst_rpc = {
  result: "success",
  arguments: {
    torrents: [
      { id: 1, hashString: "a".repeat(40), name: '"'.repeat(60), status: 4, percentDone: 0.5,
        rateDownload: 1000000000, rateUpload: 1000000000, error: 2, errorString: "Tracker timeout",
        leftUntilDone: 500, sizeWhenDone: 1000, doneDate: 0, activityDate: now - 10, isFinished: false },
      { id: 2, hashString: "b".repeat(40), name: "Acked-Task", status: 0, percentDone: 0.1,
        rateDownload: 0, rateUpload: 0, error: 3, errorString: "Disk full",
        leftUntilDone: 900, sizeWhenDone: 1000, doneDate: 0, activityDate: now - 20, isFinished: false },
    ],
  },
};
const st_w = m.default_state();
st_w.last_event = "completed"; st_w.last_event_ts = now - 5;
const ack_b = m.torrent_key(worst_rpc.arguments.torrents[1]) + ":3";
const worst_out = m.process_rpc(st_w, worst_rpc, now, 60, { [ack_b]: now - 1 }, 9091);
const worst_wire = JSON.stringify(worst_out.status).replace(/\//g, "\\/");

// Different failed torrent with same count=1 -> distinct fid, fname, ack_key
const rA = { result: "success", arguments: { torrents: [
  { id: 10, hashString: "1".repeat(40), name: "Alpha.iso", status: 0, percentDone: 0.2, rateDownload: 0, rateUpload: 0,
    error: 2, errorString: "HTTP 503", leftUntilDone: 80, sizeWhenDone: 100, doneDate: 0, activityDate: now - 15, isFinished: false }
]}};
const rB = { result: "success", arguments: { torrents: [
  { id: 11, hashString: "2".repeat(40), name: "Beta.iso", status: 0, percentDone: 0.3, rateDownload: 0, rateUpload: 0,
    error: 2, errorString: "HTTP 503", leftUntilDone: 70, sizeWhenDone: 100, doneDate: 0, activityDate: now - 12, isFinished: false }
]}};
const rA_esc = { result: "success", arguments: { torrents: [
  { ...rA.arguments.torrents[0], error: 3, errorString: "Permission denied" }
]}};
const outA = m.process_rpc(m.default_state(), rA, now, 60, {}, 9091);
const outB = m.process_rpc(m.default_state(), rB, now, 60, {}, 9091);
const outA_esc = m.process_rpc(m.default_state(), rA_esc, now, 60, {}, 9091);

// Reboot survival (initialized=false) vs observed runtime recovery + recurrence
const keyA = outA.failed_view.items[0].ack_key;
const acks = { [keyA]: now - 100 };
const reboot_out = m.process_rpc(m.default_state(), rA, now, 60, acks, 9091);
const st_run = m.default_state();
m.process_rpc(st_run, rA, now - 200, 60, acks, 9091);
m.process_rpc(st_run, { result: "success", arguments: { torrents: [{ ...rA.arguments.torrents[0], error: 0 }] } }, now - 50, 60, acks, 9091);
const recur_out = m.process_rpc(st_run, rA, now, 60, acks, 9091);

// 32-item cap + truncated flag
const many = { result: "success", arguments: { torrents: Array.from({ length: 35 }, (_, i) => ({
  id: i + 1, hashString: String(i).padStart(40, "0"), name: "Task-" + i, status: 0, percentDone: 0.1,
  rateDownload: 0, rateUpload: 0, error: 2, errorString: "Err " + i, leftUntilDone: 90, sizeWhenDone: 100,
  doneDate: 0, activityDate: now - i, isFinished: false
}))}};
const many_out = m.process_rpc(m.default_state(), many, now, 60, {}, 9091);

console.log(JSON.stringify({
  s1, s3_fit, s3_cut, s4_cut, s2_cut,
  worst_status: worst_out.status, worst_wire_len: Buffer.byteLength(worst_wire, "utf8"),
  outA: outA.status, outB: outB.status, outA_esc: outA_esc.status,
  reboot: { status: reboot_out.status, item: reboot_out.failed_view.items[0] },
  recur: { status: recur_out.status, item: recur_out.failed_view.items[0] },
  many: { total: many_out.failed_view.total_failed, shown: many_out.failed_view.items.length, truncated: many_out.failed_view.truncated },
}));
""",
        {"rpc": rpc_cases, "now": NOW},
    )
    assert res["s1"] == "Hello World !"
    assert len(res["s3_fit"].encode("utf-8")) == 48 and not res["s3_fit"].endswith("..")
    assert len(res["s3_cut"].encode("utf-8")) <= 48 and res["s3_cut"].endswith("..")
    assert len(res["s4_cut"].encode("utf-8")) <= 48 and res["s4_cut"].endswith("..")
    assert len(res["s2_cut"].encode("utf-8")) <= 48 and res["s2_cut"].endswith("..")
    assert res["worst_wire_len"] <= 512
    assert res["worst_status"]["failed"] == 1 and res["worst_status"]["fack"] == 1
    assert res["worst_status"]["ferr"] == "tracker"
    assert _valid_tx_status(res["worst_status"], NOW)
    assert res["outA"]["fid"] != res["outB"]["fid"] and res["outA"]["fid"] > 0 and res["outB"]["fid"] > 0
    assert res["outA"]["fname"] == "Alpha.iso" and res["outB"]["fname"] == "Beta.iso"
    assert res["outA_esc"]["fid"] != res["outA"]["fid"] and res["outA_esc"]["ferr"] == "local"
    assert res["reboot"]["status"]["failed"] == 0 and res["reboot"]["status"]["fack"] == 1
    assert res["reboot"]["item"]["acked"] is True and res["reboot"]["item"]["detected_ts"] is None
    assert res["recur"]["status"]["failed"] == 1 and res["recur"]["item"]["acked"] is False
    assert res["recur"]["item"]["detected_ts"] == NOW
    assert res["many"] == {"total": 35, "shown": 32, "truncated": True}


def test_g4_collect_uc_and_backend_accept_13_14_17_keys_and_reject_invalid(tmp_path):
    """Drive the shipped collector loop: a payload is accepted when it writes the cache file."""
    collect_uc = ROOT / "integrations" / "dashboard" / "router" / "collect.uc"
    if not NODE:
        pytest.skip("node is required for ucode shim tests")
    run = subprocess.run(
        [NODE, "-e", r"""
const [shim, collectPath, work] = process.argv.slice(1);
const fs = require("node:fs"), path = require("node:path");
const { now } = JSON.parse(fs.readFileSync(0, "utf8"));
const script = path.join(work, "collect.uc");
// ucode's `value in array` tests membership; translate a copy (as in v100-collector.cjs).
fs.writeFileSync(script, fs.readFileSync(collectPath, "utf8").replace(/\b([\w.]+) in (\[[^\]]*\]|wmo\b)/g,
  (all, value, list) => /\bfor \(let /.test(value) ? all : `${list}.includes(${value})`));
function accepted(payload) {
  const cache = fs.mkdtempSync(path.join(work, "cache-"));
  const lines = [JSON.stringify({ topic: "home/infra/transmission/status", payload: JSON.stringify(payload) })];
  let saved = false;
  const open = (file, mode) => mode === "w"
    ? { write: body => { if (path.basename(file) === "transmission.new") saved = true; }, close() {} }
    : { read: () => lines.shift() ?? null };
  require(shim).load(script, { ARGV: [cache], open, rename: () => true, time: () => now, CUTS_PATH: path.join(cache, "cuts"),
    display_text: () => true, retention_days: () => 7, recorder: () => () => {} });
  return saved;
}
const base = {
  v: 1, ts: now - 5, src: "transmission", avail: true, err: null,
  active: 0, queued: 0, down_bps: 0, up_bps: 0, progress: null,
  failed: 1, last_event: "failed", last_event_ts: now - 10,
};
const p13 = base;
const p14 = { ...base, fid: 123456 };
const p17 = { ...base, fid: 123456, fname: "Ubuntu-\u20ac-ISO.iso", ferr: "local", fack: 2 };
const p_acked_only = { ...base, failed: 0, fid: 0, fack: 3 };
const bad_ferr = { ...p17, ferr: "bogus" };
const bad_fname_len = { ...p17, fname: "a".repeat(49) };
const bad_fname_ctrl = { ...p17, fname: "bad\x07name" };
const bad_fname_zero = { ...p_acked_only, fname: "oops" };
const bad_unknown = { ...p17, extra: 1 };
console.log(JSON.stringify({
  ok: [p13, p14, p17, p_acked_only].map(accepted),
  bad: [bad_ferr, bad_fname_len, bad_fname_ctrl, bad_fname_zero, bad_unknown].map(accepted),
  payloads: { p13, p14, p17, p_acked_only, bad_ferr, bad_fname_len, bad_fname_ctrl, bad_fname_zero, bad_unknown },
}));
""", str(SHIM), str(collect_uc), str(tmp_path)],
        input=json.dumps({"now": NOW}), capture_output=True, text=True,
    )
    assert run.returncode == 0, run.stderr
    data = json.loads(run.stdout)
    assert all(data["ok"]) and not any(data["bad"])
    for key in ("p13", "p14", "p17", "p_acked_only"):
        assert _valid_tx_status(data["payloads"][key], NOW), key
    for key in ("bad_ferr", "bad_fname_len", "bad_fname_ctrl", "bad_fname_zero", "bad_unknown"):
        assert not _valid_tx_status(data["payloads"][key], NOW), key
