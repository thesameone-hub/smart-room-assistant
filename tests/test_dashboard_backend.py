import base64
from http.client import HTTPConnection
from http.server import HTTPServer
import json
from pathlib import Path
import secrets
from threading import Thread

import paho.mqtt.client as mqtt
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.reasoncodes import ReasonCodes
import pytest

from integrations.dashboard import backend


INDOOR = "cgdn1/telemetry/summary"
WEATHER = "home/outdoor/weather"
AQI = "home/outdoor/aqi"
STATUS = "cgdn1/status"


@pytest.fixture
def samples():
    fixture = json.loads((Path(__file__).parent / "fixtures/dashboard-overview.json").read_text())
    start = [1796016600]

    def raw(topic, **updates):
        record = fixture["records"][topic]
        payload = record["payload"].copy()
        if payload["ts"] is not None:
            payload["ts"] = start[0] - record["age_s"]
        if topic == backend.FORECAST_TOPIC:
            payload["base"] += payload["ts"]
            payload["until"] += payload["ts"]
        return json.dumps(dict(payload, **updates)).encode()

    return backend.Overview(lambda: start[0]), start, raw


def test_snapshot_freshness_and_broker_disconnect(samples):
    overview, now, raw = samples
    overview.connected(True)
    for topic in backend.TOPICS:
        assert overview.ingest(topic, raw(topic), expiry=30 if topic == WEATHER else None)
    view = overview.read()
    assert view["status"]["sample_at"] is None
    assert view["status"]["received_at"] == now[0]
    assert view["recommendation"] == {"severity": "HIGH"}
    assert view["indoor"]["data"]["heap"] == 119000
    assert view["aqi"]["data"]["us_aqi"] == 47
    now[0] += 30
    view = overview.read()
    assert view["weather"]["state"] == "stale" and view["weather"]["data"] is None
    assert view["aqi"]["state"] == "fresh"
    now[0] += 150
    view = overview.read()
    assert view["indoor"]["state"] == "stale" and view["recommendation"] is None
    overview.connected(False)
    assert overview.read()["status"]["state"] == "missing"
    assert not overview.read()["broker_connected"]


def test_contract_validation_and_clear(samples):
    overview, now, raw = samples
    assert overview.ingest(AQI, raw(AQI))
    for rejected in (
        b" " * 513,
        b'{"v":1,"v":1}',
        raw(AQI, ts=now[0] + 1),
        raw(AQI, ts=now[0] - 7200),
        raw(AQI, ts=now[0] - 1501),
        raw(AQI, pm25=float("nan")),
        raw(AQI, us_aqi=True),
        raw(AQI, src="unexpected/location"),
        raw(AQI, coordinates=[0, 0]),
    ):
        assert not overview.ingest(AQI, rejected)
    assert overview.read()["aqi"]["data"]["pm25"] == 9
    assert not overview.ingest("arbitrary/topic", raw(AQI))
    assert not overview.ingest(WEATHER, raw(WEATHER, wmo=97))
    assert not overview.ingest(WEATHER, raw(WEATHER), expiry=0)
    assert overview.ingest(INDOOR, raw(INDOOR, co2=None))
    assert overview.read()["indoor"]["data"]["co2"] is None
    assert overview.ingest(AQI, b"")
    assert overview.read()["aqi"]["state"] == "missing"


def test_history_one_sample_per_minute_and_rolling_limit(samples):
    overview, now, raw = samples
    now[0] = now[0] // 60 * 60
    assert overview.ingest(INDOOR, raw(INDOOR, ts=now[0], co2=800))
    now[0] += 20
    assert overview.ingest(INDOOR, raw(INDOOR, ts=now[0], co2=810))
    assert [value for _, value in overview.history("co2")["points"]] == [800]
    for _ in range(1450):
        now[0] += 60
        assert overview.ingest(INDOOR, raw(INDOOR, ts=now[0]))
    assert len(overview.history("co2")["points"]) == 1440
    indoor = overview.history("indoor")
    assert indoor["available"] and len(indoor["points"]) == 1440
    assert all(len(row) == 5 and row[0] % 60 == 0 for row in indoor["points"])
    assert [row[:2] for row in indoor["points"]] == [list(row) for row in overview.history("co2")["points"]]
    assert overview.history("pm10")["available"]
    assert not overview.history("unknown")["available"]
    assert overview.history("outdoor_pm25")["points"] == []


def test_hourly_forecast_validation_and_expiry(samples):
    overview, now, raw = samples
    topic = backend.FORECAST_TOPIC
    assert overview.ingest(topic, raw(topic), expiry=15)
    view = overview.read()["forecast"]
    assert view["data"]["base"] > now[0] and view["data"]["hourly"][18:27] == "---------"
    assert not overview.ingest(topic, raw(topic, hourly="-" * 216))
    hourly = view["data"]["hourly"]
    assert not overview.ingest(topic, raw(topic, hourly="060001255" + hourly[9:]))
    assert not overview.ingest(topic, raw(topic, hi=-20, lo=36))
    assert not overview.ingest(topic, raw(topic, src="fixture"))
    now[0] += 15
    assert overview.read()["forecast"]["data"] is None
    assert overview.read()["forecast"]["state"] == "stale"


def test_paho_callbacks_subscribe_only_to_fixed_topics(samples, monkeypatch):
    overview, _, raw = samples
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
            subscribed.extend(topic for topic, qos in topics if qos == 1)

        def loop_start(self):
            pass

    monkeypatch.setattr(mqtt, "Client", FixtureClient)
    client = backend.mqtt_start(overview, {"broker": "broker.invalid", "username": "fixture", "password": secrets.token_hex(16)})
    assert set(subscribed) == set(backend.TOPICS)
    denied = ReasonCodes(PacketTypes.SUBACK, identifier=135)
    granted = ReasonCodes(PacketTypes.SUBACK, identifier=1)
    client.on_subscribe(client, None, 1, [granted, granted, denied, granted], None)
    assert not overview.read()["broker_connected"]
    client.on_subscribe(client, None, 2, [granted] * 4, None)
    assert overview.read()["broker_connected"]
    client.on_message(client, None, type("Message", (), {"topic": STATUS, "payload": raw(STATUS), "properties": None}))
    assert overview.read()["status"]["data"]["state"] == "online"
    client.on_disconnect(client, None, 0, None)
    assert overview.read()["status"]["data"] is None


def test_http_authentication_and_fixed_routes(samples):
    overview, _, raw = samples
    overview.connected(True)
    overview.ingest(STATUS, raw(STATUS))
    password = secrets.token_hex(16)
    auth = "Basic " + base64.b64encode(f"observer:{password}".encode()).decode()
    handler = backend.handler_for(overview, "observer", password, fixture=True)
    with HTTPServer(("127.0.0.1", 0), handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()

        def request(method, route, headers):
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
            try:
                connection.request(method, route, headers=headers)
                response = connection.getresponse()
                return response.status, dict(response.getheaders()), response.read()
            finally:
                connection.close()

        try:
            assert request("GET", "/", {})[0] == 401
            assert request("GET", "/api/v1/overview", {})[0] == 401
            assert request("GET", "/preview.js", {"Authorization": "Basic broken"})[0] == 401
            assert request("GET", "/oled-preview.js", {"Authorization": "Basic broken"})[0] == 401
            assert request("GET", "/dashboard-views.js", {"Authorization": "Basic broken"})[0] == 401
            assert request("GET", "/dashboard-pages.js", {"Authorization": "Basic broken"})[0] == 401
            headers = {"Authorization": auth}
            status, response_headers, body = request("GET", "/api/v1/overview", headers)
            assert status == 200 and response_headers["Cache-Control"] == "no-store"
            assert "Access-Control-Allow-Origin" not in response_headers
            assert json.loads(body)["status"]["data"]["state"] == "online"
            assert password.encode() not in body
            assert request("GET", "/", headers)[0] == 200
            assert request("GET", "/oled-preview.js", headers)[0] == 200
            assert request("GET", "/dashboard-views.js", headers)[0] == 200
            assert request("GET", "/dashboard-pages.js", headers)[0] == 200
            assert request("HEAD", "/style.css", headers)[2] == b""
            assert request("GET", "/../backend.py", headers)[0] == 404
            assert request("GET", "/api/v1/overview", dict(headers, Host="other.invalid"))[0] == 403
            assert request("GET", "/api/v1/overview", dict(headers, **{"Sec-Fetch-Site": "cross-site"}))[0] == 403
            for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
                assert request(method, "/api/v1/overview", headers)[0] == 405
        finally:
            server.shutdown()
            worker.join(timeout=3)


def test_notification_fixture_is_bounded_and_same_origin(samples):
    overview, _, _ = samples
    password = secrets.token_hex(16)
    authorization = "Basic " + base64.b64encode(f"observer:{password}".encode()).decode()
    handler = backend.handler_for(overview, "observer", password, fixture=True)
    with HTTPServer(("127.0.0.1", 0), handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        origin = f"http://127.0.0.1:{server.server_port}"

        def request(method, path, headers, body=None):
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
            try:
                connection.request(method, path, body=body, headers=headers)
                response = connection.getresponse()
                return response.status, response.read()
            finally:
                connection.close()

        try:
            session = "/api/v1/control/session"
            route = "/api/v1/control/notification"
            assert request("GET", session, {})[0] == 401
            status, session_data = request("GET", session, {"Authorization": authorization})
            assert status == 200
            token = json.loads(session_data)["csrf"]
            headers = {"Authorization": authorization, "Origin": origin, "Content-Type": "application/json",
                       "X-CGDN1-CSRF": token}
            message = {"title": "Check", "body": "Fresh air", "duration": 15, "wake": False, "urgent": False}
            body = json.dumps(message)
            assert request("POST", route, dict(headers, Origin="http://other.invalid"), body)[0] == 403
            assert request("POST", route, dict(headers, **{"X-CGDN1-CSRF": "bad"}), body)[0] == 403
            assert request("POST", route, dict(headers, **{"Content-Length": "513"}))[0] == 413
            too_long = json.dumps(dict(message, body="é" * 91), ensure_ascii=False).encode("utf-8")
            assert request("POST", route, headers, too_long)[0] == 400
            assert request("POST", route, headers, json.dumps(dict(message, duration=4)))[0] == 400
            escaped_over = json.dumps(dict(message, title='"' * 48, body='"' * 180))
            assert len(escaped_over.encode("utf-8")) > 512
            assert request("POST", route, headers, escaped_over)[0] == 413
            # Within HTTP 512 B cap, but MQTT wire size with quotes/slashes exceeds 512 B -> 413, never truncated.
            mqtt_over = json.dumps(dict(message, title='"' * 40, body='/' * 145))
            assert len(mqtt_over.encode("utf-8")) <= 512
            assert request("POST", route, headers, mqtt_over)[0] == 413
            pers_ok = json.dumps(dict(message, duration=0, persistent=True, led=False))
            assert request("POST", route, headers, pers_ok)[0] == 200
            status, outcome = request("POST", route, headers, body)
            result = json.loads(outcome)
            assert status == 200 and result["fixture"] and result["status"] == "validated"
            # The persistent request above used one of the rate-limit slots.
            assert request("POST", route, headers, body)[0] == 200
            assert request("POST", route, headers, body)[0] == 429
            assert request("POST", "/api/v1/control/ota", headers, body)[0] == 405
            # Large rejected bodies on POST and unsupported methods must drain cleanly without ConnectionAbortedError.
            assert request("PUT", "/api/v1/overview", {"Authorization": authorization, "Content-Type": "application/json"}, escaped_over)[0] == 405
            assert request("PATCH", route, headers, escaped_over)[0] == 405
        finally:
            server.shutdown()
            worker.join(timeout=3)


def test_backend_basic_auth_rate_limits_repeated_failures_and_clears_on_success(samples):
    overview, _, _ = samples
    password = secrets.token_hex(16)
    good = "Basic " + base64.b64encode(f"observer:{password}".encode()).decode()
    bad = "Basic " + base64.b64encode(b"observer:wrong").decode()
    handler = backend.handler_for(overview, "observer", password, fixture=False)
    with HTTPServer(("127.0.0.1", 0), handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()

        def call(headers):
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
            try:
                connection.request("GET", "/api/v1/overview", headers=headers)
                response = connection.getresponse()
                return response.status, response.getheader("Retry-After"), response.read()
            finally:
                connection.close()

        try:
            # Missing Authorization header stays 401 without exhausting password failure attempts.
            for _ in range(3):
                assert call({})[0] == 401
            for _ in range(5):
                assert call({"Authorization": bad})[0] == 401
            status, retry_after, _ = call({"Authorization": bad})
            assert status == 429 and retry_after is not None and int(retry_after) >= 1
            # Even valid Authorization stays locked out until the window clears.
            assert call({"Authorization": good})[0] == 429
        finally:
            server.shutdown()
            worker.join(timeout=3)
