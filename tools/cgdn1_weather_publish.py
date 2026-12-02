"""Fetch modeled Open-Meteo context and publish existing CGDN1 v1 topics."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import ipaddress
import re
from urllib.error import HTTPError
import json
import math
from pathlib import Path
import threading
import time
from urllib.parse import urlencode
from urllib.request import urlopen

import paho.mqtt.client as mqtt
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties

MAX_AGE = 7200
MAX_PAYLOAD = 512
HTTP_TIMEOUT = 7
RESPONSE_LIMIT = 32_768
MIN_EPOCH = 1704067200
FORECAST_TOPIC = "home/outdoor/forecast"
FORECAST_HOURS = 24
HOURLY_FIELDS = ("temperature_2m", "weather_code", "is_day", "precipitation_probability")
WMO_CODES = frozenset((0, 1, 2, 3, 45, 48, 51, 53, 55, 56, 57, 61, 63, 65, 66, 67,
                       71, 73, 75, 77, 80, 81, 82, 85, 86, 95, 96, 99))

FEEDS = (
    ("home/outdoor/weather", "https://api.open-meteo.com/v1/forecast",
     "temperature_2m,relative_humidity_2m,weather_code"),
    ("home/outdoor/aqi", "https://air-quality-api.open-meteo.com/v1/air-quality",
     "pm2_5,pm10,us_aqi"),
)


def number(value, low, high):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError("provider number outside contract")
    return value


@dataclass(frozen=True)
class Config:
    latitude: float | None
    longitude: float | None
    broker: str
    username: str
    password: str
    interval_seconds: int = 1200
    weather: bool = True
    aqi: bool = True
    forecast: bool = True
    port: int = 1883
    feed_topics: dict | None = None

    @property
    def expected_feeds(self):
        return sum((self.weather, self.aqi, self.forecast))

    @classmethod
    def read(cls, path: Path) -> Config:
        local = path.resolve()
        repo = Path(__file__).resolve().parents[1]
        if repo in local.parents:
            raise ValueError("configuration must be outside the repository")
        with local.open("rb") as config_file:
            raw = config_file.read(8193)
        if len(raw) > 8192:
            raise ValueError("configuration is too large")
        data = json.loads(raw)
        if "enabled" in data or "provider" in data or "modules" in data:
            enabled = data.pop("enabled", False)
            provider = data.pop("provider", "open-meteo")
            modules = data.pop("modules", {})
            if type(enabled) is not bool or provider != "open-meteo" or not isinstance(modules, dict) or any(
                key not in ("weather", "aqi", "forecast") or type(value) is not bool for key, value in modules.items()
            ):
                raise ValueError("invalid provider configuration")
            data.update({key: enabled and modules.get(key, True) for key in ("weather", "aqi", "forecast")})
        cfg = cls(**data)
        if not all(type(flag) is bool for flag in (cfg.weather, cfg.aqi, cfg.forecast)):
            raise ValueError("weather, aqi and forecast settings must be boolean")
        if cfg.expected_feeds:
            number(cfg.latitude, -90, 90)
            number(cfg.longitude, -180, 180)
        if not cfg.expected_feeds:
            return cfg
        if type(cfg.port) is not int or not 1 <= cfg.port <= 65535:
            raise ValueError("invalid broker port")
        topics = cfg.feed_topics if cfg.feed_topics is not None else {}
        if not isinstance(topics, dict) or any(
            key not in ("weather", "aqi", "forecast") or not isinstance(value, str)
            or len(value) > 128 or not re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+){1,7}", value)
            for key, value in topics.items()
        ) or len({topics.get(key, "home/outdoor/" + key) for key in ("weather", "aqi", "forecast")}) != 3:
            raise ValueError("invalid exact MQTT topics")
        ip = ipaddress.IPv4Address(cfg.broker)
        if not ip.is_loopback and not any(ip in ipaddress.IPv4Network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
            raise ValueError("broker must be a trusted private LAN IPv4 address")
        if not all(isinstance(x, str) and 0 < len(x) <= 256 for x in (cfg.username, cfg.password)):
            raise ValueError("missing MQTT credentials")
        if type(cfg.interval_seconds) is not int or not 900 <= cfg.interval_seconds <= 1800:
            raise ValueError("interval must be 15 to 30 minutes")
        return cfg


def fetch(url):
    with urlopen(url, timeout=HTTP_TIMEOUT) as response:
        body = response.read(RESPONSE_LIMIT + 1)
    if len(body) > RESPONSE_LIMIT:
        raise ValueError("provider response exceeded size limit")
    return json.loads(body)


def ts_is_fresh(ts, now):
    return type(ts) is int and ts >= MIN_EPOCH and 0 <= now - ts < MAX_AGE


def normalize(topic, document, now):
    if not isinstance(document, dict) or document.get("error") or not isinstance(document.get("current"), dict):
        raise ValueError("missing provider current data")
    current = document["current"]
    ts = current.get("time")
    if not ts_is_fresh(ts, now):
        raise ValueError("provider time is missing, future or expired")
    message = {"v": 1, "ts": ts, "src": "open-meteo"}
    if topic == FORECAST_TOPIC:
        return normalize_forecast(document, message)
    if topic == FEEDS[0][0]:
        wmo = current.get("weather_code")
        if type(wmo) is not int or wmo not in WMO_CODES:
            raise ValueError("unsupported provider weather code")
        message.update(temp_c=number(current.get("temperature_2m"), -40, 60),
                       rh=number(current.get("relative_humidity_2m"), 0, 100), wmo=wmo)
    elif topic == FEEDS[1][0]:
        aqi = number(current.get("us_aqi"), 0, 500)
        if aqi != int(aqi):
            raise ValueError("US AQI must be whole-number")
        message.update(pm25=number(current.get("pm2_5"), 0, 1000),
                       pm10=number(current.get("pm10"), 0, 1000), us_aqi=int(aqi))
    else:
        raise ValueError("unknown context topic")
    return message


def normalize_forecast(document, message):
    timestamp = message["ts"]
    base = (timestamp // 3600 + 1) * 3600
    hourly = document.get("hourly")
    if not isinstance(hourly, dict) or base > (2**32 - 1) - 86400:
        raise ValueError("missing hourly forecast")

    times = hourly.get("time")
    fields = [hourly.get(field) for field in HOURLY_FIELDS]
    if (not isinstance(times, list) or not 0 < len(times) <= FORECAST_HOURS + 1
            or any(type(t) is not int or t % 3600 for t in times)
            or times != sorted(set(times))
            or any(not isinstance(values, list) or len(values) != len(times) for values in fields)):
        raise ValueError("invalid hourly forecast columns")
    by_time = dict(zip(times, zip(*fields)))
    missing = "---------"
    slots = [missing] * FORECAST_HOURS
    for offset in range(FORECAST_HOURS):
        values = by_time.get(base + 3600 * offset)
        if values is None:
            continue
        temp, wmo, daylight, rain = values
        if type(wmo) is not int or wmo not in WMO_CODES or type(daylight) is not int or daylight not in (0, 1):
            continue
        try:
            degrees = round(number(temp, -40, 60))
        except ValueError:
            continue
        chance = f"{rain:03d}" if type(rain) is int and 0 <= rain <= 100 else "---"
        slots[offset] = f"{degrees + 40:03d}{wmo:02d}{daylight}{chance}"
    if all(slot == missing for slot in slots):
        raise ValueError("no usable hours in forecast horizon")
    return {**message, "base": base, "until": None, "hi": None, "lo": None, "hourly": "".join(slots)}


def collect(config, *, get=fetch, clock=time.time, pause=time.sleep, report=print):
    for topic, endpoint, fields in FEEDS:
        weather = topic == FEEDS[0][0]
        enabled = config.weather if weather else config.aqi
        forecast = weather and config.forecast
        if not enabled and not forecast:
            continue
        params = {"latitude": config.latitude, "longitude": config.longitude,
                  "current": fields, "timezone": "GMT", "timeformat": "unixtime"}
        if weather:
            params["temperature_unit"] = "celsius"
        if not weather:
            params["domains"] = "cams_global"
        if forecast:
            params.update(hourly=",".join(HOURLY_FIELDS), forecast_hours=FORECAST_HOURS + 1)
        url = endpoint + "?" + urlencode(params)
        for attempt in range(2):
            try:
                data = get(url)
            except HTTPError as error:
                if error.code == 429:
                    report(f"{topic}: provider quota reached")
                    break
                if error.code >= 500 and attempt == 0:
                    pause(2)
                    continue
                report(f"{topic}: provider unavailable")
                break
            except OSError:
                if attempt == 0:
                    pause(2)
                    continue
                report(f"{topic}: network unavailable")
                break
            except ValueError:
                report(f"{topic}: unusable response")
                break
            received_at = int(clock())
            topics = ([topic] if enabled else []) + ([FORECAST_TOPIC] if forecast else [])
            for output in topics:
                try:
                    yield output, normalize(output, data, received_at), received_at
                except ValueError:
                    report(f"{output}: unusable model values")
            break


def publish(config, messages, *, clock=time.time, report=print):
    pending = list(messages)
    if not pending:
        return 0
    client = mqtt.Client(protocol=mqtt.MQTTv5, reconnect_on_failure=False)
    client.username_pw_set(config.username, config.password)
    ready = threading.Event()
    accepted = False

    def on_connect(_client, _userdata, _flags, reason, _properties):
        nonlocal accepted
        accepted = getattr(reason, "value", reason) == 0
        ready.set()

    client.on_connect = on_connect
    client.connect(config.broker, config.port, 15)
    client.loop_start()
    completed = 0
    try:
        if not ready.wait(6) or not accepted:
            raise OSError("broker authentication unavailable")
        for topic, message, received_at in pending:
            now = int(clock())
            if not ts_is_fresh(message["ts"], now):
                continue
            body = json.dumps(message, separators=(",", ":"), allow_nan=False)
            if len(body.encode()) > MAX_PAYLOAD:
                raise ValueError("context payload exceeds broker limit")
            properties = Properties(PacketTypes.PUBLISH)
            properties.MessageExpiryInterval = MAX_AGE - (now - message["ts"])
            wire_topic = (config.feed_topics or {}).get(topic.rsplit("/", 1)[-1], topic)
            sent = client.publish(wire_topic, body, qos=1, retain=True, properties=properties)
            if sent.rc != mqtt.MQTT_ERR_SUCCESS:
                raise OSError("broker publish failed")
            sent.wait_for_publish(5)
            if not sent.is_published():
                raise OSError("broker acknowledgement timed out")
            report(f"{topic}: modeled valid time {message['ts']}; fetched {received_at}")
            completed += 1
    finally:
        client.disconnect()
        client.loop_stop()
    return completed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True, help="Private JSON path outside Git")
    parser.add_argument("--once", action="store_true", help="Run one fetch and publish cycle")
    args = parser.parse_args()
    try:
        cfg = Config.read(args.config)
    except (OSError, ValueError, TypeError):
        parser.error("invalid or unavailable private configuration")
    try:
        if not cfg.expected_feeds:
            return 0
        while True:
            try:
                delivered = publish(cfg, collect(cfg))
            except (OSError, ValueError, RuntimeError):
                print("MQTT cycle incomplete; previously retained values expire without refresh")
                delivered = 0
            if args.once:
                return 0 if delivered == cfg.expected_feeds else 1
            time.sleep(cfg.interval_seconds)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
