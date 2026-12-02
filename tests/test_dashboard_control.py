"""Exercise the real HTTP-to-MQTT gateway using a synthetic transport."""

from concurrent.futures import ThreadPoolExecutor
import http.client
import json
from threading import Event, Thread
from types import SimpleNamespace

import pytest

from test_dashboard_backend import backend

NOW = 1795990000
USER = "dashboard-test"
PASSWORD = "synthetic-dashboard-fixture"
AUTH = "Basic " + backend.base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()


class Transport:
    def __init__(self, **kwargs):
        self.calls = []
        self.replies = True
        self.ready = False
        self.sent = Event()
        self.options = kwargs

    def username_pw_set(self, user, password):
        assert user == "gateway-fixture" and password == "synthetic-mqtt-fixture"

    def reconnect_delay_set(self, **kwargs):
        pass

    def subscribe(self, topics):
        self.topics = topics

    def connect_async(self, host, port, timeout):
        assert host == "fixture.invalid" and port == 1883

    def loop_start(self):
        self.open()

    def open(self):
        self.ready = True
        self.on_connect(self, None, {}, 0, None)
        assert (backend.RESULT_TOPIC, 1) in self.topics and (backend.NOTICE_TOPIC, 1) in self.topics
        self.on_subscribe(self, None, 1, [SimpleNamespace(value=1)] * len(self.topics), None)

    def close(self):
        self.ready = False
        self.on_disconnect(self, None, 1, None)

    def is_connected(self):
        return self.ready

    def incoming(self, topic, record, retain=False):
        self.on_message(self, None, SimpleNamespace(topic=topic, payload=json.dumps(record).encode(),
                                                   retain=retain, properties=None))

    def publish(self, topic, body, *, qos, retain, properties):
        assert topic == backend.SET_TOPIC and qos == 0 and not retain
        assert properties.MessageExpiryInterval == backend.COMMAND_TTL - 3
        command = json.loads(body)
        assert command["ts"] == NOW - 3
        self.calls.append(command)
        self.sent.set()
        if self.replies:
            receipt = {k: command[k] for k in ("v", "id", "op")}
            receipt.update(ts=NOW, status="accepted" if command["op"] == "notify" else "applied")
            if command["op"] == "read_pages":
                receipt["order"] = "901234567abcd8"
            wrong = dict(receipt, id="e" * 32)
            self.incoming(backend.RESULT_TOPIC, wrong)
            self.incoming(backend.RESULT_TOPIC, receipt, retain=True)
            self.incoming(backend.RESULT_TOPIC, receipt)
        return SimpleNamespace(rc=0)


@pytest.fixture
def gateway(monkeypatch):
    import paho.mqtt.client as mqtt

    monkeypatch.setattr(mqtt, "Client", Transport)
    elapsed = [0.0]
    controls = backend.ControlGateway(clock=lambda: NOW, monotonic=lambda: elapsed[0])
    overview = backend.Overview(clock=lambda: NOW)
    broker = backend.mqtt_start(
        overview, {"broker": "fixture.invalid", "username": "gateway-fixture", "password": "synthetic-mqtt-fixture"},
        controls,
    )
    handler = backend.handler_for(overview, USER, PASSWORD, controls=controls)
    with backend.DashboardServer(("127.0.0.1", 0), handler) as server:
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
                return response.status, json.loads(raw) if raw and response.headers.get_content_type() == "application/json" else raw
            finally:
                conn.close()
        try:
            status, session = request("GET", "/api/v1/control/session")
            assert status == 200
            yield broker, elapsed, request, session["csrf"]
        finally:
            server.shutdown()
            thread.join()


def test_all_supported_operations_cross_http_and_mqtt(gateway):
    broker, elapsed, request, token = gateway
    settings = {"protect_mode": 2, "dim_after": 5, "sleep_after": 20, "touch_wake": True,
                "night_start": 22, "night_end": 6, "pm25_thresh": 25, "co2_thresh": 850, "notify_on": True,
                "notify_adv": True, "notify_wake": False, "notify_quiet": True, "notify_led": False, "notify_ttl": 30}
    pages = {"order": "901234567abcd8", "visible": 16383, "rotate": 511, "home": 0, "return_minutes": 3}
    fixtures = {
        "display": {"on": True}, "brightness": {"value": 4}, "show_page": {"value": 13},
        "rotation": {"on": True, "seconds": 40, "smart": True}, "protection": {"shift": 20, "dim": 30},
        "clock": {"style": 2, "fields": 22, "row": 1, "battery": 2, "format24": True},
        "pages": pages, "smart_pages": dict(pages, sensors="0" * 80),
        "read_pages": {}, "read_lighting": {}, "read_settings": {}, "settings": settings,
        "lighting": {"mode": 1, "scale": 1, "brightness": 35, "manual_brightness": 50, "color": "aabbcc"},
        "night": {"on": False}, "snooze": {},
        "notify": {"title": "Test", "body": "A fixture", "duration": 10, "wake": True, "urgent": False},
    }
    assert fixtures.keys() == backend.CONTROL_SCHEMA.keys()
    for op, fields in fixtures.items():
        elapsed[0] += 3
        code, result = request("POST", "/api/v1/control/set", {"csrf": token, "op": op, **fields})
        publish = broker.calls[-1]
        assert code == 200 and publish["id"] == result["id"] and result["op"] == op
        assert not {"csrf", "topic"} & publish.keys()
    assert len(broker.calls) == len(fixtures)
    assert request("GET", "/api/v1/control/state")[1]["op"] == "read_pages"
    notice = broker.calls[-1]["id"]
    broker.incoming(backend.NOTICE_TOPIC, {"v": 1, "id": notice, "ts": NOW, "response": "displayed"})
    assert request("GET", f"/api/v1/control/notification/{notice}")[1]["response"] == "displayed"


def test_pacing_queue_and_disconnect_never_replay(gateway):
    broker, elapsed, request, token = gateway
    route = "/api/v1/control/set"
    command = {"op": "read_pages", "csrf": token}
    assert request("POST", route, command)[0] == 200
    assert request("POST", route, command)[0] == 429
    elapsed[0] += 3
    broker.sent.clear()
    broker.replies = False
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(request, "POST", route, command)
        assert broker.sent.wait(2)
        assert request("POST", route, command)[0] == 429
        broker.close()
        broker.open()
        assert pending.result(timeout=4)[0] == 504
    assert len(broker.calls) == 2
    assert request("GET", "/api/v1/control/state") == (200, {})
    elapsed[0] += 3
    broker.replies = True
    assert request("POST", route, command)[0] == 200
    assert len(broker.calls) == 3
