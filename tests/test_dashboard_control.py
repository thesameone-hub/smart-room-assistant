"""Exercise the rc3 fixture HTTP gateway and OpenWrt ucode control allowlist."""

from concurrent.futures import ThreadPoolExecutor
import http.client
import json
from pathlib import Path
import shutil
import subprocess
from threading import Thread

import pytest

from test_dashboard_backend import backend

NOW = 1795990000
ROOT = Path(__file__).resolve().parents[1]
USER = "dashboard-test"
PASSWORD = "synthetic-dashboard-fixture"
AUTH = "Basic " + backend.base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()


@pytest.fixture
def gateway():
    overview = backend.Overview(clock=lambda: NOW)
    overview.connected(True)
    overview.ingest("cgdn1/telemetry/summary", json.dumps({
        "v": 1, "ts": NOW, "temp": 24.5, "rh": 48.0, "co2": 820, "pm25": 12,
        "pm1": 8, "pm10": 15, "heap": 110000, "sev": "OK", "snoozed": False,
        "act": "Comfortable", "rsn": "Stable", "oled": "active", "lvl": 4,
    }).encode("utf-8"))
    overview.set_tx_failures({
        "avail": True, "err": None, "web_port": 9091, "truncated": False,
        "items": [{"tid": "0123456789abcdef", "ack_key": "0123456789abcdef:3",
                   "name": "fixture.iso", "error_code": 3, "error_kind": "local_error",
                   "error_msg": "no space", "status": 0, "progress": 10,
                   "detected_ts": NOW, "activity_ts": NOW}],
    })
    handler = backend.handler_for(overview, USER, PASSWORD, fixture=True)
    with http.server.HTTPServer(("127.0.0.1", 0), handler) as server:  # type: ignore[attr-defined]
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()

        def request(method, path, body=None, *, authorized=True, **extra):
            port = server.server_port
            headers = {"Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json"}
            if authorized:
                headers["Authorization"] = AUTH
            headers.update(extra)
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=7)
            try:
                conn.request(method, path, body=None if body is None else json.dumps(body), headers=headers)
                response = conn.getresponse()
                raw = response.read()
                ctype = response.headers.get_content_type()
                return response.status, json.loads(raw) if raw and ctype == "application/json" else raw
            finally:
                conn.close()

        try:
            status, session = request("GET", "/api/v1/control/session")
            assert status == 200
            yield overview, request, session["csrf"]
        finally:
            server.shutdown()
            thread.join()


def test_fixture_post_endpoints_and_rate_limit(gateway):
    _, request, token = gateway
    headers = {"X-CGDN1-CSRF": token}
    code, started = request("POST", "/api/v1/intel/action", {"cmd": "start", "type": "vent_start", "csrf": token})
    assert code == 200 and started["ok"] and started["action"]["active"] is True
    code, ack = request("POST", "/api/v1/transmission/ack", {"csrf": token, "op": "ack", "key": "0123456789abcdef:3"})
    assert code == 200 and ack["state"] == "fresh" and ack["acked_failed"] == 1

    note = {"title": "Test", "body": "A fixture", "duration": 10, "wake": True, "urgent": False}
    for _ in range(6):
        assert request("POST", "/api/v1/control/notification", note, **headers)[0] == 200
    assert request("POST", "/api/v1/control/notification", note, **headers)[0] == 429
    # Full MQTT control gateway lives in router/control.uc on OpenWrt; fixture backend rejects /control/set.
    assert request("POST", "/api/v1/control/set", {"op": "read_pages", "csrf": token})[0] == 405


def test_concurrent_fixture_requests_preserve_state(gateway):
    _, request, token = gateway

    def ping(i):
        return request("GET", "/api/v1/overview")[0]

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(ping, range(8))) == [200] * 8
    code, res = request("POST", "/api/v1/intel/action", {"cmd": "start", "type": "purifier_start", "csrf": token})
    assert code == 200 and res["action"]["type"] == "purifier_start"


def test_router_control_uc_allowlist_covers_rc3_operations():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required")
    script = r'''
const fs = require("node:fs");
const [shim, schedUc, ctlUc, fxUc] = process.argv.slice(1);
const { load } = require(shim);
const sched = load(schedUc);
const ctl = load(ctlUc, { display_text: sched.display_text });
const src = fs.readFileSync(fxUc, "utf8").replace(/^import .*$/gm, "")
  .replace(/for \(let (\w+) in (\w+)\)/g, "for (let $1 of $2)");
const fn = new Function("parse_settings", "exit", "print", src);
fn(ctl.parse_settings, code => process.exit(code), s => process.stdout.write(s));
'''
    subprocess.run(
        [
            node, "-e", script,
            str(ROOT / "tests/fixtures/ucode-shim.cjs"),
            str(ROOT / "integrations/dashboard/router/productivity_schedule.uc"),
            str(ROOT / "integrations/dashboard/router/control.uc"),
            str(ROOT / "tests/fixtures/dashboard_control.uc"),
        ],
        check=True,
    )


def test_router_control_enforces_expected_https_origin():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required")
    script = r'''
const [shim, schedUc, ctlUc] = process.argv.slice(1);
const { load } = require(shim);
const sched = load(schedUc);
const ctl = load(ctlUc, {
  display_text: sched.display_text,
  getenv: k => ({ HTTP_ORIGIN: "http://192.0.2.1:8089", CONTENT_LENGTH: "20", CONTENT_TYPE: "application/json" }[k] ?? null),
  readfile: p => p.endsWith("/enabled") ? "1\n" : "0123456789abcdef0123456789abcdef",
});
const [st] = ctl.control_response("POST", "/api/v1/control/set", "https://192.0.2.1:8089");
if (st !== "403 Forbidden") throw new Error("expected 403 for http origin against https target, got " + st);
'''
    subprocess.run(
        [
            node, "-e", script,
            str(ROOT / "tests/fixtures/ucode-shim.cjs"),
            str(ROOT / "integrations/dashboard/router/productivity_schedule.uc"),
            str(ROOT / "integrations/dashboard/router/control.uc"),
        ],
        check=True,
    )
