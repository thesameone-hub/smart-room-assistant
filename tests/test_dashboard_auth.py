"""Authenticate all dashboard paths and reject untrusted HTTP mutations."""

import pytest

from test_dashboard_control import gateway, backend


@pytest.mark.parametrize("path", [
    "/", "/preview.js", "/dashboard-views.js", "/dashboard-pages.js", "/oled-preview.js", "/icons.svg",
    "/weather-credits.html", "/api/v1/overview", "/api/v1/history/co2", "/api/v1/control/state",
    "/api/v1/control/session", "/api/v1/control/notification/" + "0" * 32,
])
def test_auth_required_on_static_api_and_session(path, gateway):
    broker, _, request, _ = gateway
    for method in ("GET", "HEAD"):
        assert request(method, path, authorized=False)[0] == 401
    assert broker.calls == []


@pytest.mark.parametrize("op", [
    "calibrate_co2", "reboot", "restart", "safe_mode", "boot_other_slot", "slot", "ota", "factory_reset",
    "raw_publish", "publish", "shell", "exec", "reset_pages",
])
def test_forbidden_operations_never_reach_broker(op, gateway):
    broker, _, request, token = gateway
    assert request("POST", "/api/v1/control/set", {"op": op, "csrf": token})[0] == 400
    assert broker.calls == []


def test_control_requires_authorization_origin_host_and_csrf(gateway):
    broker, _, request, token = gateway
    data = {"op": "read_settings", "csrf": token}
    route = "/api/v1/control/set"
    assert request("POST", route, data, authorized=False)[0] == 401
    assert request("POST", route, data, Host="outside.invalid")[0] == 403
    assert request("POST", route, data, Origin="http://outside.invalid")[0] == 403
    assert request("POST", route, dict(data, csrf="incorrect"))[0] == 403
    assert request("POST", route, dict(data, topic="arbitrary"))[0] == 400
    assert request("POST", "/api/v1/control/factory_reset", data)[0] == 405
    assert broker.calls == []


@pytest.mark.parametrize("bind", ["0.0.0.0", "192.0.2.11"])
def test_network_binding_requires_tls(bind):
    assert backend.server_config({})[0] == ("127.0.0.1", 8768)
    with pytest.raises(ValueError, match="requires TLS"):
        backend.server_config({"server": {"bind": bind}})
    with pytest.raises(ValueError, match="requires TLS"):
        backend.server_config({"server": {"bind": bind, "tls_cert": "missing.pem"}})
