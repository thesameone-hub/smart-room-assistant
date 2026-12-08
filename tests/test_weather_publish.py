import json
from pathlib import Path
import runpy
import shutil
import subprocess

import pytest

from conftest import require

mod = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tools/cgdn1_weather_publish.py"))
WEATHER, AIR = (f[0] for f in mod["FEEDS"])
NOW = 1795990000
CONFIG = mod["Config"](0.0, 0.0, "192.0.2.3", "synthetic", "fixture")


def test_maps_modeled_timestamps_and_distinct_units():
    normalize = mod["normalize"]
    weather = normalize(WEATHER, {"current": {"time": NOW-60, "temperature_2m": 18.5,
                        "relative_humidity_2m": 60, "weather_code": 2}}, NOW)
    aqi = normalize(AIR, {"current": {"time": NOW-900, "pm2_5": 5.6, "pm10": 12,
                    "us_aqi": 24.0}}, NOW)
    assert weather == {"v": 1, "ts": NOW-60, "src": "open-meteo", "temp_c": 18.5, "rh": 60, "wmo": 2}
    assert aqi == {"v": 1, "ts": NOW-900, "src": "open-meteo", "pm25": 5.6, "pm10": 12, "us_aqi": 24}


@pytest.mark.parametrize("field,value", [
    ("time", NOW + 1), ("time", NOW - 7200), ("time", True),
    ("temperature_2m", float("nan")), ("temperature_2m", 60.1),
    ("relative_humidity_2m", None), ("relative_humidity_2m", False), ("weather_code", 4),
])
def test_rejects_stale_malformed_or_implausible_context(field, value):
    current = {"time": NOW-60, "temperature_2m": 20, "relative_humidity_2m": 50, "weather_code": 0}
    current[field] = value
    with pytest.raises(ValueError):
        mod["normalize"](WEATHER, {"current": current}, NOW)


def test_one_feed_network_failure_leaves_other_usable():
    requests = []
    delays = []
    def get(url):
        requests.append(url)
        if "air-quality-api" not in url:
            raise TimeoutError
        return {"current": {"time": NOW, "pm2_5": 9, "pm10": 12, "us_aqi": 40}}

    data = list(mod["collect"](CONFIG, get=get, clock=lambda: NOW, pause=delays.append, report=lambda _: None))
    assert len(requests) == 3 and delays == [2]
    assert [topic for topic, _, _ in data] == [AIR]
    assert data[0][2] == NOW


def test_no_public_broker_or_repo_config(tmp_path):
    file = tmp_path / "config.json"
    file.write_text(json.dumps(dict(latitude=0, longitude=0, broker="192.0.2.3", username="x", password="y")))
    with pytest.raises(ValueError):
        mod["Config"].read(file)


def test_publish_uses_remaining_provider_age_and_ignores_expired(monkeypatch):
    output = []
    calls = []
    class Sent:
        rc = 0
        def wait_for_publish(self, timeout):
            assert timeout == 5
        def is_published(self):
            return True

    class Broker:
        def __init__(self, **kwargs):
            calls.append(kwargs)
        def username_pw_set(self, username, password):
            assert (username, password) == ("synthetic", "fixture")
        def connect(self, broker, port, keepalive):
            assert port == 1883 and keepalive == 15
        def loop_start(self):
            self.on_connect(self, None, {}, 0, None)
        def publish(self, topic, body, *, qos, retain, properties):
            output.append((topic, json.loads(body), qos, retain, properties.MessageExpiryInterval))
            return Sent()
        def disconnect(self):
            pass
        def loop_stop(self):
            pass

    monkeypatch.setattr(mod["mqtt"], "Client", Broker)
    valid = {"v": 1, "ts": NOW - 900, "temp_c": 15, "rh": 62, "wmo": 2, "src": "open-meteo"}
    expired = {**valid, "ts": NOW - 7200}
    assert mod["publish"](CONFIG, [(WEATHER, expired, NOW), (WEATHER, valid, NOW)],
                          clock=lambda: NOW, report=lambda _: None) == 1
    assert calls == [{"protocol": mod["mqtt"].MQTTv5, "reconnect_on_failure": False}]
    assert output == [(WEATHER, valid, 1, True, 6300)]



def forecast_response():
    start = NOW // 3600 * 3600
    return {"current": {"time": NOW - 10, "temperature_2m": 16, "weather_code": 0, "relative_humidity_2m": 48},
            "hourly": {"time": [start + i * 3600 for i in range(25)], "temperature_2m": [16] * 25,
                       "weather_code": [0] * 25, "is_day": [1] * 25, "precipitation_probability": [20] * 25}}


def test_models_24_hours_in_existing_forecast_contract():
    response = forecast_response()
    response["hourly"]["temperature_2m"][1] = -40
    response["hourly"]["temperature_2m"][2] = 60
    response["hourly"]["weather_code"][2] = 99
    response["hourly"]["precipitation_probability"][2] = None
    response["hourly"]["is_day"][3] = None
    topic = mod["FORECAST_TOPIC"]
    message = mod["normalize"](topic, response, NOW)
    assert message["hourly"][:27] == "000001020100991------------"
    assert len(message["hourly"]) == 216
    assert message["base"] == (NOW // 3600 + 1) * 3600
    assert (message["until"], message["hi"], message["lo"]) == (None, None, None)
    assert len(json.dumps(message).encode()) <= mod["MAX_PAYLOAD"]


def test_rejects_oversized_and_inconsistent_forecast_columns():
    topic = mod["FORECAST_TOPIC"]
    response = forecast_response()
    response["hourly"]["time"] *= 2
    with pytest.raises(ValueError):
        mod["normalize"](topic, response, NOW)


def test_forecast_can_run_without_other_feeds_and_disabled_makes_no_requests():
    from dataclasses import replace
    from urllib.parse import parse_qs, urlsplit

    requests = []
    def get(url):
        requests.append(parse_qs(urlsplit(url).query))
        return forecast_response()

    cfg = replace(CONFIG, weather=False, aqi=False)
    feeds = list(mod["collect"](cfg, get=get, clock=lambda: NOW))
    assert [item[0] for item in feeds] == [mod["FORECAST_TOPIC"]]
    assert len(requests) == 1 and requests[0]["forecast_hours"] == ["25"]
    assert list(mod["collect"](replace(cfg, forecast=False), get=get, clock=lambda: NOW)) == []
    assert len(requests) == 1


def test_forecast_failure_preserves_current_and_reports_no_coordinates():
    from dataclasses import replace

    cfg = replace(CONFIG, latitude=51.23456, longitude=-0.54321, aqi=False)
    data = forecast_response()
    del data["hourly"]
    report = []
    feeds = list(mod["collect"](cfg, get=lambda _: data, clock=lambda: NOW, report=report.append))
    assert [item[0] for item in feeds] == [WEATHER]
    assert report == ["home/outdoor/forecast: unusable model values"]


def test_global_cams_feed_and_quota_are_bounded():
    from dataclasses import replace
    from urllib.error import HTTPError
    from urllib.parse import parse_qs, urlsplit

    calls, delays, log = [], [], []
    def denied(url):
        calls.append(parse_qs(urlsplit(url).query))
        raise HTTPError(url, 429, "quota", {}, None)

    cfg = replace(CONFIG, weather=False, forecast=False)
    list(mod["collect"](cfg, get=denied, pause=delays.append, report=log.append))
    assert len(calls) == 1 and calls[0]["domains"] == ["cams_global"]
    assert delays == [] and log == ["home/outdoor/aqi: provider quota reached"]


def test_ucode_forecast_script_matches_contract():
    node = shutil.which("node")
    require(node is not None, "node is required for ucode-shim.cjs")
    root = Path(__file__).resolve().parents[1]
    forecast_uc = root / "integrations/weather/cgdn1-forecast.uc"
    shim = root / "tests/fixtures/ucode-shim.cjs"
    assert forecast_uc.is_file()

    valid = forecast_response()
    valid["hourly"]["temperature_2m"][1] = -40
    valid["hourly"]["temperature_2m"][2] = 60
    valid["hourly"]["weather_code"][2] = 99
    valid["hourly"]["precipitation_probability"][2] = None
    valid["hourly"]["is_day"][3] = None
    day0 = NOW - (NOW % 86400)
    valid["daily"] = {"time": [day0, day0 + 86400], "temperature_2m_max": [18.4, 17], "temperature_2m_min": [-2.6, 0]}

    stale = forecast_response()
    stale["current"]["time"] = NOW - 7200
    bad_daily = forecast_response()
    bad_daily["daily"] = {"time": [day0], "temperature_2m_max": [5], "temperature_2m_min": [10]}
    all_missing = forecast_response()
    all_missing["hourly"]["temperature_2m"] = [None] * 25

    script = r"""
const { load } = require(process.argv[1]);
const f = load(process.argv[2]);
const now = Number(process.argv[3]);
const cases = JSON.parse(process.argv[4]);
console.log(JSON.stringify({
  ok: f.normalize_forecast(cases.valid, now),
  stale: f.normalize_forecast(cases.stale, now),
  bad_daily: f.normalize_forecast(cases.bad_daily, now),
  all_missing: f.normalize_forecast(cases.all_missing, now),
}));
"""
    payload = json.dumps({"valid": valid, "stale": stale, "bad_daily": bad_daily, "all_missing": all_missing})
    proc = subprocess.run([node, "-e", script, str(shim), str(forecast_uc), str(NOW), payload],
                          capture_output=True, text=True, check=True)
    res = json.loads(proc.stdout)
    msg = res["ok"]
    assert msg is not None
    assert len(json.dumps(msg, separators=(",", ":")).encode("utf-8")) <= mod["MAX_PAYLOAD"]
    assert msg["hourly"][:27] == "000001020100991------------"
    assert (msg["until"], msg["hi"], msg["lo"]) == (day0 + 86400, 18, -3)
    assert res["stale"] is None
    assert res["bad_daily"] is None
    assert res["all_missing"] is None
