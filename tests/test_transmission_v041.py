"""Host tests for V0.4.1 Transmission integration, MQTT contracts, dashboard backend, and V0.3.7 compatibility."""
from __future__ import annotations

from http.client import HTTPException
import json
from pathlib import Path
import secrets
import shutil
import subprocess

import paho.mqtt.client as mqtt
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.reasoncodes import ReasonCodes
import pytest

from integrations.dashboard import backend
from tools import cgdn1_transmission_publish as tx


ROOT = Path(__file__).resolve().parents[1]
RPC_FIXTURE = ROOT / "tests" / "fixtures" / "transmission-rpc.json"
STATUS_TOPIC = backend.TRANSMISSION_TOPIC
NOW = 1796120060


@pytest.fixture
def rpc_cases():
    return json.loads(RPC_FIXTURE.read_text(encoding="utf-8"))


def _make_config():
    return tx.Config(
        rpc_host="127.0.0.1",
        rpc_port=9091,
        rpc_path="/transmission/rpc",
        rpc_username="rpcuser",
        rpc_password="rpc-secret-value-1234",
        broker="127.0.0.1",
        mqtt_username="transmission-publisher",
        mqtt_password="mqtt-secret-value-5678",
        poll_seconds=30,
        notify_cooldown_seconds=60,
    )


def test_empty_queue_and_payload_budget(rpc_cases):
    tracker = tx.TransmissionTracker()
    status, events, notes = tracker.process_rpc(rpc_cases["empty_queue"], NOW)
    assert events == [] and notes == []
    assert status["avail"] is True and status["err"] is None
    assert status["active"] == 0 and status["queued"] == 0
    assert status["down_bps"] == 0 and status["up_bps"] == 0
    assert status["progress"] is None
    assert status["failed"] == 0
    assert status["last_event"] is None and status["last_event_ts"] is None
    wire = json.dumps(status, separators=(",", ":")).encode("utf-8")
    assert len(wire) <= tx.MAX_PAYLOAD
    assert tx.validate_status(wire, NOW) == status


def test_active_downloads_and_no_progress_notification_spam(rpc_cases):
    tracker = tx.TransmissionTracker()
    status1, events1, notes1 = tracker.process_rpc(rpc_cases["active_downloads"], NOW)
    assert events1 == [] and notes1 == []
    assert status1["avail"] is True
    assert status1["active"] == 1 and status1["queued"] == 1
    assert status1["down_bps"] == 1250000 and status1["up_bps"] == 57000
    # 60MB done out of 150MB active+queued = 40%
    assert status1["progress"] == 40
    assert status1["failed"] == 0
    assert tx.validate_status(status1, NOW) == status1

    status2, events2, notes2 = tracker.process_rpc(rpc_cases["active_downloads_progress_75"], NOW + 30)
    assert status2["progress"] == 50  # 75MB / 150MB
    assert events2 == [] and notes2 == []


def test_completed_download_emits_single_event_and_notification(rpc_cases):
    tracker = tx.TransmissionTracker()
    tracker.process_rpc(rpc_cases["active_downloads"], NOW)
    status, events, notes = tracker.process_rpc(rpc_cases["completed_download"], NOW + 30)

    assert len(events) == 1 and len(notes) == 1
    ev, note = events[0], notes[0]
    assert ev["event"] == "completed" and ev["count"] == 1 and ev["reason"] == "ok"
    assert ev["id"].startswith("tx-done-")
    assert note["id"] == ev["id"] and note["title"] == "Download complete"
    assert note["urgent"] is False and note["ttl"] == 20
    assert status["last_event"] == "completed" and status["last_event_ts"] == NOW + 30
    assert tx.validate_status(status, NOW + 30) == status
    assert tx.validate_event(ev, NOW + 30) == ev
    assert tx.validate_notification(note, NOW + 30) == note

    # Duplicate / unchanged re-poll must emit nothing.
    status_dup, events_dup, notes_dup = tracker.process_rpc(rpc_cases["completed_download"], NOW + 60)
    assert events_dup == [] and notes_dup == []
    assert status_dup["last_event"] == "completed" and status_dup["last_event_ts"] == NOW + 30


def test_failure_transitions_and_warning_ignored(rpc_cases):
    tracker = tx.TransmissionTracker()
    tracker.process_rpc(rpc_cases["active_downloads"], NOW)

    # error == 1 (tracker warning) should NOT fire a failure event
    status_warn, events_warn, notes_warn = tracker.process_rpc(rpc_cases["warning_only"], NOW + 15)
    assert status_warn["failed"] == 0
    assert events_warn == [] and notes_warn == []

    # error == 3 (local error) should fire failure event & notification
    status_local, events_local, notes_local = tracker.process_rpc(rpc_cases["failed_local"], NOW + 30)
    assert status_local["failed"] == 1
    assert len(events_local) == 1 and len(notes_local) == 1
    assert events_local[0]["event"] == "failed" and events_local[0]["reason"] == "local_error"
    assert "local error" in notes_local[0]["text"]
    assert tx.validate_event(events_local[0], NOW + 30)
    assert tx.validate_notification(notes_local[0], NOW + 30)

    # Cooldown suppresses rapid OLED spam on a distinct failure code within 60s, while recording event
    status_trk, events_trk, notes_trk = tracker.process_rpc(rpc_cases["failed_tracker"], NOW + 45)
    assert len(events_trk) == 1
    assert events_trk[0]["reason"] == "tracker_error"
    assert notes_trk == []
    assert status_trk["last_event"] == "failed" and status_trk["last_event_ts"] == NOW + 45


def test_duplicate_event_id_blocked_even_across_reappearance(rpc_cases):
    tracker = tx.TransmissionTracker(notify_cooldown_seconds=0)
    tracker.process_rpc(rpc_cases["active_downloads"], NOW)
    _, events1, notes1 = tracker.process_rpc(rpc_cases["failed_local"], NOW + 30)
    assert len(events1) == 1 and len(notes1) == 1
    # Temporarily drop torrent, then re-observe exact same error marker within DEDUP_TTL
    tracker.process_rpc(rpc_cases["empty_queue"], NOW + 60)
    _, events2, notes2 = tracker.process_rpc(rpc_cases["failed_local"], NOW + 90)
    assert events2 == [] and notes2 == []


def test_unavailable_service_and_rpc_session_handshake(rpc_cases):
    tracker = tx.TransmissionTracker()
    tracker.process_rpc(rpc_cases["active_downloads"], NOW)
    tracker.process_rpc(rpc_cases["completed_download"], NOW + 30)

    unavail = tracker.unavailable_status(NOW + 90)
    assert unavail["avail"] is False and unavail["err"] == "unavailable"
    for field in ("active", "queued", "down_bps", "up_bps", "progress", "failed"):
        assert unavail[field] is None
    assert unavail["last_event"] == "completed" and unavail["last_event_ts"] == NOW + 30
    assert tx.validate_status(unavail, NOW + 90) == unavail

    auth_fail = tracker.unavailable_status(NOW + 95, err="auth_failed")
    assert auth_fail["avail"] is False and auth_fail["err"] == "auth_failed"
    assert tx.validate_status(auth_fail, NOW + 95) == auth_fail

    cfg = _make_config()
    calls = []

    class FakeResp:
        def __init__(self, status, sid, payload):
            self.status = status
            self._sid = sid
            self._payload = payload

        def getheader(self, name):
            return self._sid if name.lower() == "x-transmission-session-id" else None

        def read(self, limit):
            return self._payload[:limit]

    class FakeConn:
        def __init__(self, host, port, timeout=None):
            pass

        def request(self, method, path, body=None, headers=None):
            req_json = json.loads(body.decode("utf-8"))
            assert set(req_json["arguments"]["fields"]) == set(tx.RPC_FIELDS)
            assert "name" not in req_json["arguments"]["fields"]
            calls.append(headers.get("X-Transmission-Session-Id"))

        def getresponse(self):
            if len(calls) == 1:
                return FakeResp(409, "sid12345", b"")
            return FakeResp(200, "sid12345", json.dumps(rpc_cases["empty_queue"]).encode("utf-8"))

        def close(self):
            pass

    data, sid = tx.fetch_rpc(cfg, connection_cls=FakeConn, pause=lambda _: None)
    assert sid == "sid12345" and calls == [None, "sid12345"]
    assert data["result"] == "success"

    class FailConn(FakeConn):
        def request(self, *args, **kwargs):
            raise HTTPException("down")

    with pytest.raises(HTTPException):
        tx.fetch_rpc(cfg, connection_cls=FailConn, pause=lambda _: None)

    class AuthFailConn(FakeConn):
        def getresponse(self):
            return FakeResp(401, None, b"<h1>401</h1>")

    with pytest.raises(tx.AuthError):
        tx.fetch_rpc(cfg, connection_cls=AuthFailConn, pause=lambda _: None)

    def _run_auth_cycle():
        return tx.run_cycle(cfg, tracker, None, clock=lambda: NOW + 100)

    import unittest.mock as mock
    with mock.patch.object(tx, "fetch_rpc", side_effect=tx.AuthError("401")), \
         mock.patch.object(tx, "publish_messages") as pub_mock:
        st, evs, nts, _ = _run_auth_cycle()
    assert st["avail"] is False and st["err"] == "auth_failed"
    assert evs == [] and nts == []
    assert pub_mock.call_count == 1


def test_dashboard_backend_transmission_validation_and_staleness():
    now = [1796120100]
    overview = backend.Overview(lambda: now[0])
    overview.connected(True)

    valid = {
        "v": 1, "ts": now[0] - 10, "src": "transmission", "avail": True, "err": None,
        "active": 1, "queued": 2, "down_bps": 1250000, "up_bps": 45000,
        "progress": 64, "failed": 0, "last_event": "completed", "last_event_ts": now[0] - 60,
    }
    raw = json.dumps(valid).encode("utf-8")
    assert overview.ingest(STATUS_TOPIC, raw, expiry=180)
    view = overview.read()["transmission"]
    assert view["state"] == "fresh" and view["data"]["progress"] == 64

    # Invalid payloads must all be rejected without overwriting valid data
    bad_payloads = [
        b" " * 513,
        b'{"v":1,"v":1}',
        json.dumps(dict(valid, ts=now[0] + 5)).encode(),
        json.dumps(dict(valid, ts=now[0] - 180)).encode(),
        json.dumps(dict(valid, src="other")).encode(),
        json.dumps(dict(valid, err="unavailable")).encode(),  # err must be None when avail=True
        json.dumps(dict(valid, avail=False, err="unavailable")).encode(),  # non-null metrics when avail=False
        json.dumps(dict(valid, avail=False, err=None, active=None, queued=None, down_bps=None, up_bps=None, progress=None, failed=None)).encode(),
        json.dumps(dict(valid, avail=False, err="bogus", active=None, queued=None, down_bps=None, up_bps=None, progress=None, failed=None)).encode(),
        json.dumps(dict(valid, progress=101)).encode(),
        json.dumps(dict(valid, down_bps=-1)).encode(),
        json.dumps(dict(valid, active=0, queued=0, progress=10)).encode(),
        json.dumps(dict(valid, last_event="started")).encode(),
        json.dumps(dict(valid, last_event=None, last_event_ts=now[0] - 60)).encode(),
        json.dumps(dict(valid, last_event="completed", last_event_ts=now[0])).encode(),  # last_event_ts > ts
        json.dumps(dict(valid, extra=1)).encode(),
    ]
    for bad in bad_payloads:
        assert not overview.ingest(STATUS_TOPIC, bad)
    assert overview.read()["transmission"]["data"]["active"] == 1

    # Expiry -> stale
    now[0] += 180
    stale_view = overview.read()["transmission"]
    assert stale_view["state"] == "stale" and stale_view["data"] is None

    # Clear on empty retained payload
    assert overview.ingest(STATUS_TOPIC, b"")
    assert overview.read()["transmission"]["state"] == "missing"


def test_dashboard_mqtt_start_gates_infra_subscription(monkeypatch):
    overview = backend.Overview()
    subscribed = []

    class FixtureClient:
        def __init__(self, **_):
            pass

        def username_pw_set(self, *_):
            pass

        def reconnect_delay_set(self, **_):
            pass

        def connect_async(self, *_):
            self.on_connect(self, None, None, ReasonCodes(PacketTypes.CONNACK), None)

        def subscribe(self, topics):
            subscribed.clear()
            subscribed.extend(topic for topic, qos in topics if qos == 1)

        def loop_start(self):
            pass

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

    tracker = tx.TransmissionTracker(notify_cooldown_seconds=0)
    tracker.process_rpc(rpc_cases["active_downloads"], NOW)
    _, _, done_notes = tracker.process_rpc(rpc_cases["completed_download"], NOW + 10)
    _, _, fail_notes = tracker.process_rpc(rpc_cases["failed_local"], NOW + 20)
    done_wire = json.dumps(done_notes[0], separators=(",", ":"))
    fail_wire = json.dumps(fail_notes[0], separators=(",", ":"))

    cpp = tmp_path / "check_notify.cpp"
    exe = tmp_path / "check_notify.exe"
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
  assert(!recent_ids().admit(n1, t_done + 1));  // Duplicate rejected

  auto r2 = object(fail_json, d2);
  assert(r2);
  assert(notification(r2, t_fail, n2));
  assert(n2.title == "Download failed");
  assert(!n2.urgent);
  assert(recent_ids().admit(n2, t_fail));
  assert(!recent_ids().admit(n2, t_fail + 1));  // Duplicate rejected
  return 0;
}}
''', encoding="utf-8")
    subprocess.run(
        [cxx, "-std=c++17", "-O2", "-o", str(exe), str(cpp),
         f"-I{ROOT / 'components/cgdn1_mqtt'}", f"-I{json_dirs[0]}"],
        check=True,
    )
    subprocess.run([str(exe)], check=True)


def test_openwrt_scripts_privacy_and_dashboard_limits():
    uc = (ROOT / "integrations" / "transmission" / "cgdn1-transmission.uc").read_text(encoding="utf-8")
    sh = (ROOT / "integrations" / "transmission" / "cgdn1-transmission.sh").read_text(encoding="utf-8")
    init = (ROOT / "integrations" / "transmission" / "cgdn1-transmission.init").read_text(encoding="utf-8")
    collect_uc = (ROOT / "integrations" / "dashboard" / "router" / "collect.uc").read_text(encoding="utf-8")

    for banned in ('"downloadDir"', '"files"', '"fileStats"', '"trackers"', '"trackerStats"', '"peers"'):
        assert banned not in uc
    assert "cfg.rpc_host != '127.0.0.1'" in uc
    assert "/mnt/fixture-nas" not in uc and "/mnt/fixture-nas" not in sh and "/mnt/fixture-nas" not in init
    assert "/proc/mounts" in sh and "/proc/mounts" in init
    assert "'home/infra/transmission/status'" in collect_uc
    assert "collect_msg_fields" not in uc  # status payload omits torrent names/errors
    assert (ROOT / "integrations" / "dashboard" / "preview.js").stat().st_size < 65536
