"""Authenticate backend dashboard paths and enforce OpenWrt router origin/allowlist boundaries."""

import http.client
from pathlib import Path

import pytest

from test_dashboard_backend import backend

ROOT = Path(__file__).resolve().parents[1]
USER = "dashboard-test"
PASSWORD = "synthetic-dashboard-fixture"
AUTH = "Basic " + backend.base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()


def _open_fixture_server():
    overview = backend.Overview(clock=lambda: 1795990000)
    handler = backend.handler_for(overview, USER, PASSWORD, fixture=True)
    server = http.server.HTTPServer(("127.0.0.1", 0), handler)
    return server


@pytest.mark.parametrize("path", [
    "/", "/preview.js", "/dashboard-views.js", "/dashboard-pages.js", "/oled-preview.js",
    "/icons.svg", "/weather-credits.html", "/api/v1/overview", "/api/v1/history/co2",
    "/api/v1/intel", "/api/v1/control/session", "/api/v1/transmission/failures",
])
def test_auth_required_on_static_api_and_session(path):
    from threading import Thread

    with _open_fixture_server() as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            for method in ("GET", "HEAD"):
                conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                try:
                    conn.request(method, path)
                    assert conn.getresponse().status == 401
                finally:
                    conn.close()
        finally:
            server.shutdown()
            thread.join()


def test_host_origin_and_csrf_enforced_on_fixture_routes():
    import json
    from threading import Thread

    with _open_fixture_server() as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            port = server.server_port

            def req(method, path, body=None, auth=AUTH, **headers):
                hdr = {"Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json"}
                if auth:
                    hdr["Authorization"] = auth
                hdr.update(headers)
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
                try:
                    conn.request(method, path, body=None if body is None else json.dumps(body), headers=hdr)
                    resp = conn.getresponse()
                    return resp.status, resp.read()
                finally:
                    conn.close()

            status, raw = req("GET", "/api/v1/control/session")
            assert status == 200
            token = json.loads(raw)["csrf"]
            msg = {"title": "Test", "body": "Body", "duration": 10, "wake": False, "urgent": False}
            assert req("POST", "/api/v1/control/notification", msg, auth=None, **{"X-CGDN1-CSRF": token})[0] == 401
            assert req("POST", "/api/v1/control/notification", msg, Host="outside.invalid", **{"X-CGDN1-CSRF": token})[0] == 403
            assert req("POST", "/api/v1/control/notification", msg, Origin="http://outside.invalid", **{"X-CGDN1-CSRF": token})[0] == 403
            assert req("POST", "/api/v1/control/notification", msg, **{"X-CGDN1-CSRF": "incorrect"})[0] == 403
            assert req("POST", "/api/v1/control/ota", msg, **{"X-CGDN1-CSRF": token})[0] == 405
            assert req("POST", "/api/v1/control/factory_reset", msg, **{"X-CGDN1-CSRF": token})[0] == 405
        finally:
            server.shutdown()
            thread.join()


def test_python_backend_binds_loopback_only_and_router_enforces_origin():
    backend_src = (ROOT / "integrations/dashboard/backend.py").read_text(encoding="utf-8")
    assert 'HTTPServer(("127.0.0.1", args.port)' in backend_src
    http_uc = (ROOT / "integrations/dashboard/router/http.uc").read_text(encoding="utf-8")
    assert "host != expected_host" in http_uc
    assert "origin != 'http://' + expected_host" in http_uc
    assert "HTTP_SEC_FETCH_SITE" in http_uc
    assert "ip[1] != prefix[1]" in http_uc
    control_uc = (ROOT / "integrations/dashboard/router/control.uc").read_text(encoding="utf-8")
    for forbidden in ("calibrate_co2", "factory_reset", "boot_other_slot", "reboot", "restart", "ota", "reset_pages"):
        assert f"    {forbidden}:" not in control_uc
