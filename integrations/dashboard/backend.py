"""Authenticated local dashboard with a bounded MQTT gateway."""
from __future__ import annotations

import argparse
import ipaddress
import base64
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import re
import secrets
import ssl
from threading import BoundedSemaphore, Condition, Lock
import time
from urllib.parse import urlsplit
import uuid


ROOT = Path(__file__).resolve().parent
CONTROL_SCHEMA = json.loads((ROOT / "control_schema.json").read_text(encoding="utf-8"))
SET_TOPIC = "cgdn1/control/set"
RESULT_TOPIC = "cgdn1/control/result"
NOTICE_TOPIC = "cgdn1/notify/response"
CONTROL_STATUS = {"applied", "blocked", "accepted", "replayed_or_busy"}
NOTICE_STATUS = {"displayed", "completed", "dismissed", "expired_before_display", "snoozed"}
COMMAND_TIMEOUT = 5.5
COMMAND_INTERVAL = 2.3
COMMAND_TTL = 15
RECEIPT_TTL = 180
TOPICS = {
    "cgdn1/status": ("status", None),
    "cgdn1/telemetry/summary": ("indoor", 180),
    "home/outdoor/weather": ("weather", 7200),
    "home/outdoor/aqi": ("aqi", 7200),
}
FORECAST_TOPIC = "home/outdoor/forecast"
TRANSMISSION_TOPIC = "home/infra/transmission/status"
NAS_TOPIC = "home/infra/nas/status"
BACKUP_TOPIC = "home/infra/backup/status"
NETWORK_TOPIC = "home/infra/network/status"
ROUTERS_TOPIC = "home/infra/routers/status"
FEEDS = {
    **TOPICS,
    FORECAST_TOPIC: ("forecast", 7200),
    TRANSMISSION_TOPIC: ("transmission", 180),
    NAS_TOPIC: ("nas", 180),
    BACKUP_TOPIC: ("backup", 7200),
    NETWORK_TOPIC: ("network", 600),
    ROUTERS_TOPIC: ("routers", 600),
}
TRANSMISSION_KEYS = frozenset((
    "v", "ts", "src", "avail", "err", "active", "queued",
    "down_bps", "up_bps", "progress", "failed", "last_event", "last_event_ts",
))
NAS_KEYS = frozenset((
    "v", "ts", "src", "mounted", "disk_ok", "power", "smart",
    "used_pct", "avail_gb", "total_gb", "last_smart_ts", "last_cap_ts",
    "last_event", "last_event_ts",
))
BACKUP_KEYS = frozenset((
    "v", "ts", "src", "state", "last_attempt_ts", "last_success_ts",
    "duration_s", "next_ts", "r_ok", "r_total", "routers", "last_event", "last_event_ts",
))
WMO_CODES = frozenset((0, 1, 2, 3, 45, 48, 51, 53, 55, 56, 57, 61, 63, 65, 66, 67,
                       71, 73, 75, 77, 80, 81, 82, 85, 86, 95, 96, 99))
SEVERITIES = frozenset(("WAIT", "OK", "MOD", "HIGH", "ALERT"))
SERIES = {
    "co2": ("indoor", "co2"), "pm25": ("indoor", "pm25"),
    "temp": ("indoor", "temp"), "rh": ("indoor", "rh"),
    "outdoor_temp": ("weather", "temp_c"), "outdoor_pm25": ("aqi", "pm25"), "outdoor_pm10": ("aqi", "pm10"),
}
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/preview.js": ("preview.js", "application/javascript; charset=utf-8"),
    "/oled-preview.js": ("oled-preview.js", "application/javascript; charset=utf-8"),
    "/dashboard-views.js": ("dashboard-views.js", "application/javascript; charset=utf-8"),
    "/dashboard-pages.js": ("dashboard-pages.js", "application/javascript; charset=utf-8"),
    "/weather-credits.html": ("weather-credits.html", "text/html; charset=utf-8"),
    "/icons.svg": ("icons.svg", "image/svg+xml"),
}


def json_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON member")
    return result


def number(value, low, high, *, integer=False):
    allowed = (int,) if integer else (int, float)
    return type(value) in allowed and low <= value <= high and math.isfinite(value)


def decode(kind, raw, now, max_age):
    value = json.loads(raw, object_pairs_hook=json_object)
    if not isinstance(value, dict) or type(value.get("v")) is not int or value["v"] != 1:
        return None
    if kind == "status":
        if (value.keys() == {"v", "ts", "fw", "state"} and value["ts"] is None
                and value["state"] in ("online", "offline")
                and isinstance(value["fw"], str)
                and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][a-zA-Z0-9.-]+)?", value["fw"])):
            return value
        return None
    ts = value.get("ts")
    if type(ts) is not int or ts < 1704067200 or not 0 <= now - ts < max_age:
        return None
    if kind == "forecast":
        keys = {"v", "ts", "src", "base", "until", "hi", "lo", "hourly"}
        if value.keys() != keys or value["src"] != "open-meteo" or not number(value["base"], ts + 1, ts + 10800, integer=True):
            return None
        until, high, low = value["until"], value["hi"], value["lo"]
        if any(part is not None for part in (until, high, low)):
            if (not number(until, ts + 1, ts + 90000, integer=True)
                    or not number(high, -40, 60, integer=True) or not number(low, -40, high, integer=True)):
                return None
        packed = value["hourly"]
        if not isinstance(packed, str) or len(packed) != 216 or packed == "-" * 216:
            return None
        for offset in range(0, 216, 9):
            slot = packed[offset:offset + 9]
            if slot == "---------":
                continue
            if (not re.fullmatch(r"[0-9]{5}[01](---|[0-9]{3})", slot)
                    or int(slot[:3]) > 100 or int(slot[3:5]) not in WMO_CODES
                    or (slot[6:] != "---" and int(slot[6:]) > 100)):
                return None
        return value
    if kind == "transmission":
        if (value.keys() != TRANSMISSION_KEYS or value["src"] != "transmission"
                or type(value["avail"]) is not bool):
            return None
        if value["avail"]:
            if value["err"] is not None:
                return None
            if (not number(value["active"], 0, 999, integer=True)
                    or not number(value["queued"], 0, 999, integer=True)
                    or not number(value["down_bps"], 0, 1_000_000_000, integer=True)
                    or not number(value["up_bps"], 0, 1_000_000_000, integer=True)
                    or not number(value["failed"], 0, 999, integer=True)):
                return None
            prog = value["progress"]
            if value["active"] + value["queued"] == 0:
                if prog is not None:
                    return None
            elif prog is not None and not number(prog, 0, 100, integer=True):
                return None
        elif (value["err"] not in ("unavailable", "auth_failed")
              or any(value[k] is not None for k in ("active", "queued", "down_bps", "up_bps", "progress", "failed"))):
            return None
        last_ev, last_ts = value["last_event"], value["last_event_ts"]
        if last_ev is None:
            if last_ts is not None:
                return None
        elif last_ev not in ("completed", "failed") or not number(last_ts, 1704067200, ts, integer=True):
            return None
        return value
    if kind == "nas":
        if (value.keys() != NAS_KEYS or value["src"] != "nas"
                or type(value["mounted"]) is not bool or type(value["disk_ok"]) is not bool
                or value["power"] not in ("active", "standby", "unknown", "unavailable")
                or value["smart"] not in ("passed", "failed", "unavailable", "unknown")):
            return None
        if not value["mounted"] and value["disk_ok"]:
            return None
        cap_fields = (value["used_pct"], value["avail_gb"], value["total_gb"])
        if not value["mounted"]:
            if any(x is not None for x in cap_fields) or value["last_cap_ts"] is not None:
                return None
        elif any(x is not None for x in cap_fields):
            if (not number(value["used_pct"], 0, 100, integer=True)
                    or not number(value["avail_gb"], 0, 1_000_000, integer=True)
                    or not number(value["total_gb"], 1, 1_000_000, integer=True)
                    or value["avail_gb"] > value["total_gb"]
                    or not number(value["last_cap_ts"], 1704067200, ts, integer=True)):
                return None
        elif value["last_cap_ts"] is not None:
            return None
        if value["last_smart_ts"] is not None and not number(value["last_smart_ts"], 1704067200, ts, integer=True):
            return None
        last_ev, last_ts = value["last_event"], value["last_event_ts"]
        if last_ev is None:
            if last_ts is not None:
                return None
        elif (last_ev not in ("unmounted", "disk_mismatch", "smart_failed", "capacity_warn", "capacity_crit", "recovered")
              or not number(last_ts, 1704067200, ts, integer=True)):
            return None
        return value
    if kind == "backup":
        if (value.keys() != BACKUP_KEYS or value["src"] != "backup"
                or value["state"] not in ("completed", "failed", "running", "overdue", "unknown")
                or not number(value["next_ts"], ts, ts + 700_000, integer=True)):
            return None
        att, suc, dur = value["last_attempt_ts"], value["last_success_ts"], value["duration_s"]
        if value["state"] == "unknown":
            if att is not None:
                return None
        elif not number(att, 1704067200, ts, integer=True):
            return None
        if suc is not None and not number(suc, 1704067200, ts, integer=True):
            return None
        if value["state"] in ("running", "unknown"):
            if dur is not None:
                return None
        elif dur is not None and not number(dur, 0, 86400, integer=True):
            return None
        r_ok, r_total, routers = value["r_ok"], value["r_total"], value["routers"]
        if r_ok is None and r_total is None and routers is None:
            pass
        elif (not number(r_ok, 0, 16, integer=True) or not number(r_total, 1, 16, integer=True)
              or r_ok > r_total or not isinstance(routers, str) or len(routers) > 96
              or not re.fullmatch(r"r[0-9]+:(ok|fail|skip|run)(?:,r[0-9]+:(ok|fail|skip|run))*", routers)):
            return None
        last_ev, last_ts = value["last_event"], value["last_event_ts"]
        if last_ev is None:
            if last_ts is not None:
                return None
        elif (last_ev not in ("completed", "failed", "overdue", "recovered")
              or not number(last_ts, 1704067200, ts, integer=True)):
            return None
        return value
    if kind in ("weather", "aqi"):
        source = value.get("src")
        if not isinstance(source, str) or not re.fullmatch(r"[a-z0-9_-]{1,24}", source):
            return None
        if kind == "weather":
            if (value.keys() == {"v", "ts", "src", "temp_c", "rh", "wmo"}
                    and number(value["temp_c"], -40, 60) and number(value["rh"], 0, 100)
                    and type(value["wmo"]) is int and value["wmo"] in WMO_CODES):
                return value
        elif (value.keys() == {"v", "ts", "src", "pm25", "pm10", "us_aqi"}
              and number(value["pm25"], 0, 1000) and number(value["pm10"], 0, 1000)
              and number(value["us_aqi"], 0, 500, integer=True)):
            return value
        return None
    if kind == "network":
        from tools import cgdn1_network_publish as net_pub
        ttl = value.get("ttl", 180)
        return net_pub.validate_network_status(value, now, ttl if type(ttl) is int else 180)
    if kind == "routers":
        from tools import cgdn1_network_publish as net_pub
        ttl = value.get("ttl", 180)
        return net_pub.validate_routers_status(value, now, ttl if type(ttl) is int else 180)
    limits = {"co2": (0, 40000), "pm25": (0, 1000), "temp": (-40, 85), "rh": (0, 100)}
    core_keys = {"v", "ts", "sev", "heap", *limits}
    ext_keys = core_keys | {"pm1", "pm10", "snoozed", "act", "rsn"}
    if (value.keys() in (core_keys, ext_keys)
            and isinstance(value["sev"], str) and value["sev"] in SEVERITIES
            and number(value["heap"], 0, 4194304, integer=True)
            and all(value[name] is None or number(value[name], *bounds) for name, bounds in limits.items())
            and all(value.get(k) is None or number(value.get(k), 0, 1000) for k in ("pm1", "pm10") if k in value)):
        return value
    return None


class Overview:
    def __init__(self, clock=time.time):
        self._clock = clock
        self._lock = Lock()
        self._records = {}
        self._history = {kind: deque(maxlen=1440) for kind in ("indoor", "weather", "aqi")}
        self._connected = False

    def connected(self, connected):
        with self._lock:
            self._connected = connected
            if not connected:
                self._records.pop("status", None)

    def ingest(self, topic, raw, expiry=None):
        if topic not in FEEDS or len(raw) > 512:
            return False
        kind, age_limit = FEEDS[topic]
        if not raw:
            with self._lock:
                self._records.pop(kind, None)
            return True
        now = int(self._clock())
        try:
            data = decode(kind, raw, now, age_limit)
        except (ValueError, RecursionError):
            return False
        if data is None or (expiry is not None and (type(expiry) is not int or expiry <= 0)):
            return False
        ttl_age = data["ttl"] if kind in ("network", "routers") and type(data.get("ttl")) is int else age_limit
        deadline = None if age_limit is None else data["ts"] + ttl_age
        if deadline is not None and expiry is not None:
            deadline = min(deadline, now + expiry)
        with self._lock:
            previous = self._records.get(kind)
            if previous and kind != "status" and data["ts"] < previous[0]["ts"]:
                return False
            self._records[kind] = (data, now, deadline)
            if kind in self._history:
                history = self._history[kind]
                minute = data["ts"] // 60 * 60
                if not history or history[-1][0] < minute:
                    history.append((minute, data))
        return True

    def history(self, metric):
        now = int(self._clock())
        result = {"metric": metric, "generated_at": now, "available": metric in SERIES, "points": []}
        if metric in SERIES:
            kind, field = SERIES[metric]
            with self._lock:
                result["points"] = [(timestamp, value[field]) for timestamp, value in self._history[kind]
                                    if now - 86400 <= timestamp <= now and value[field] is not None]
        return result

    def read(self):
        now = int(self._clock())
        result = {"generated_at": now, "broker_connected": False}
        with self._lock:
            result["broker_connected"] = self._connected
            for kind, _ in FEEDS.values():
                record = self._records.get(kind)
                if record:
                    value, received_at, deadline = record
                    stale = deadline is not None and (now >= deadline or value["ts"] > now)
                    result[kind] = {"state": "stale" if stale else "fresh",
                                    "sample_at": value["ts"], "received_at": received_at,
                                    "data": None if stale else {k: v for k, v in value.items() if k not in ("v", "ts")}}
                else:
                    result[kind] = {"state": "missing", "sample_at": None, "received_at": None, "data": None}
        # MQTT carries the advisory severity, while the detailed text stays on the device API.
        indoor = result["indoor"]["data"]
        status = result["status"]["data"]
        live = result["broker_connected"] and status is not None and status["state"] == "online"
        result["recommendation"] = {"severity": indoor["sev"]} if live and indoor else None
        return result


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def valid_field(value, rule):
    if rule == "bool":
        return type(value) is bool
    if rule == "order":
        return type(value) is str and (
            frozenset(value) == frozenset("0123456789abcd") and len(value) == 14 or
            frozenset(value) == frozenset("0123456789") and len(value) == 10
        )
    if rule in ("sensors", "rgb"):
        return type(value) is str and re.fullmatch(
            r"[0-9a-f]{80}" if rule == "sensors" else r"[0-9a-f]{6}", value
        ) is not None
    if len(rule) == 3:
        return (type(value) is str and rule[0] <= len(value.encode("utf-8")) <= rule[1]
                and not any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in value))
    return number(value, *rule, integer=True)


def validate_command(value):
    if type(value) is not dict or type(value.get("op")) is not str or value["op"] not in CONTROL_SCHEMA:
        raise ValueError("unsupported operation")
    op = value["op"]
    rules = CONTROL_SCHEMA[op]
    if op == "rotation" and "smart" in value:
        rules = dict(rules, smart="bool")
    if value.keys() != {"op", *rules} or not all(valid_field(value[name], rule) for name, rule in rules.items()):
        raise ValueError("invalid command fields")
    if op in ("pages", "smart_pages"):
        visible, rotate, home, order = (value[key] for key in ("visible", "rotate", "home", "order"))
        if (visible >= 1 << len(order) or home >= len(order) or not visible & (1 << home)
                or rotate & ~visible or not visible & (1 << 8) or order[-1] != "8"):
            raise ValueError("invalid page selection")
    if (op == "lighting" and value["brightness"] % 5) or (op == "notify" and not value["body"].strip(" ")):
        raise ValueError("invalid operation option")
    return value


def packet_for(command, now):
    packet = {"v": 1, "ts": now, "ttl": COMMAND_TTL, "id": uuid.uuid4().hex, **validate_command(command)}
    if len(encode(packet)) > 512:
        raise ValueError("control payload exceeds MQTT limit")
    return packet


class ControlGateway:
    """Serialize mutations and readback using a single bounded in-flight slot."""

    def __init__(self, clock=time.time, monotonic=time.monotonic):
        self._clock = clock
        self._monotonic = monotonic
        self._changed = Condition()
        self._send = None
        self._connected = False
        self._cancelled = False
        self._inflight = None
        self._reply = None
        self._page_state = None
        self._notices = {}
        self._next_send = float("-inf")

    def connect_transport(self, send):
        self._send = send

    def connected(self, ready):
        with self._changed:
            self._connected = ready
            if not ready:
                self._cancelled = True
                self._reply = self._page_state = None
            self._changed.notify_all()

    def execute(self, command):
        issued = int(self._clock())
        if issued < 1704067203:
            return 503, {"error": "clock unavailable"}
        packet = packet_for(command, issued - 3)
        with self._changed:
            if not self._connected or self._send is None:
                return 503, {"error": "broker unavailable"}
            now = self._monotonic()
            if self._inflight is not None or now < self._next_send:
                return 429, {"error": "control busy"}
            deadline = now + COMMAND_TIMEOUT
            self._cancelled = False
            self._inflight = (packet["id"], packet["op"], packet["ts"], deadline)
            self._next_send = now + COMMAND_INTERVAL
            try:
                try:
                    sent = self._send(encode(packet), issued - packet["ts"])
                except (OSError, RuntimeError):
                    sent = False
                if not sent:
                    return 503, {"error": "publish unconfirmed"}
                self._changed.wait_for(
                    lambda: self._reply is not None or self._cancelled,
                    timeout=COMMAND_TIMEOUT,
                )
                if self._reply is None:
                    return 504, {"error": "result unconfirmed", "id": packet["id"]}
                return 200, self._reply
            finally:
                self._inflight = self._reply = None

    def receive(self, topic, raw, retained=False):
        if retained or not 1 <= len(raw) <= 512 or topic not in (RESULT_TOPIC, NOTICE_TOPIC):
            return False
        try:
            record = json.loads(raw, object_pairs_hook=json_object)
            if (type(record) is not dict or type(record.get("v")) is not int or record["v"] != 1
                    or type(record.get("ts")) is not int or type(record.get("id")) is not str
                    or not re.fullmatch(r"[0-9a-f]{32}", record["id"])):
                return False
            encode(record)
        except (ValueError, RecursionError):
            return False
        now = int(self._clock())
        if not now - RECEIPT_TTL < record["ts"] <= now + 5:
            return False
        with self._changed:
            if topic == NOTICE_TOPIC:
                return self._record_notice(record, now)
            current = self._inflight
            if (not self._connected or self._cancelled or current is None or self._reply is not None
                    or record["id"] != current[0] or record.get("op") != current[1]
                    or record["ts"] < current[2] or self._monotonic() >= current[3]
                    or type(record.get("status")) is not str or record["status"] not in CONTROL_STATUS):
                return False
            self._reply = record
            if record["status"] == "applied" and valid_field(record.get("order"), "order"):
                self._page_state = record
            if record["op"] == "notify" and record["status"] == "accepted":
                self._prune_notices(now)
                if len(self._notices) >= 32:
                    del self._notices[next(iter(self._notices))]
                self._notices[record["id"]] = (record["ts"], None)
            self._changed.notify_all()
            return True

    def _prune_notices(self, now):
        for request_id, (accepted, _) in tuple(self._notices.items()):
            if now - accepted >= RECEIPT_TTL:
                del self._notices[request_id]

    def _record_notice(self, record, now):
        self._prune_notices(now)
        sent = self._notices.get(record["id"])
        response = record.get("response")
        if sent is None or type(response) is not str or response not in NOTICE_STATUS or record["ts"] < sent[0]:
            return False
        previous = sent[1]
        if previous is not None and (record["ts"] < previous["ts"] or previous["response"] != "displayed"):
            return False
        self._notices[record["id"]] = (sent[0], record)
        return True

    def state(self):
        with self._changed:
            value = self._page_state
            return value if value and int(self._clock()) - value["ts"] < RECEIPT_TTL else {}

    def notice(self, request_id):
        with self._changed:
            self._prune_notices(int(self._clock()))
            return self._notices.get(request_id, (None, None))[1] or {}


def topic_name(value):
    if not isinstance(value, str) or len(value) > 128 or not re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+){0,7}", value):
        raise ValueError("invalid exact MQTT topic")
    return value


def dashboard_config(config):
    auth = config["dashboard"]
    server = dict(config.get("server", {}))
    for field in ("bind", "port", "tls_cert", "tls_key"):
        if field in auth:
            server.setdefault(field, auth[field])
    if auth.get("base_url"):
        base = urlsplit(auth["base_url"])
        expected_scheme = "https" if server.get("tls_cert") else "http"
        if (base.scheme != expected_scheme or not base.hostname or base.username is not None
                or base.path not in ("", "/") or base.fragment or base.query
                or (base.port or (443 if expected_scheme == "https" else 80)) != server.get("port", 8768)):
            raise ValueError("invalid dashboard base URL")
        server["hostname"] = base.hostname
    modules = config.get("modules", {})
    naming = {"weather": "weather", "aqi": "aqi", "forecast": "forecast", "infrastructure": "infra"}
    if not isinstance(modules, dict) or any(k not in naming or type(v) is not bool for k,v in modules.items()):
        raise ValueError("invalid dashboard module")
    mqtt_config = dict(config.get("mqtt", {}))
    for key, enabled in modules.items():
        mqtt_config.setdefault(naming[key], enabled)
    return dict(config, server=server, mqtt=mqtt_config)


def mqtt_start(overview, config, controls=None):
    import paho.mqtt.client as mqtt
    from paho.mqtt.packettypes import PacketTypes
    from paho.mqtt.properties import Properties

    client = mqtt.Client(protocol=mqtt.MQTTv5)
    client.username_pw_set(config["username"], config["password"])
    if config.get("ca_file"):
        client.tls_set(ca_certs=config["ca_file"])
    client.reconnect_delay_set(min_delay=2, max_delay=30)
    namespace = topic_name(config.get("device_namespace", "cgdn1"))
    subscribed = dict(TOPICS)
    if config.get("weather") is False:
        subscribed.pop("home/outdoor/weather")
    if config.get("aqi", config.get("weather")) is False:
        subscribed.pop("home/outdoor/aqi")
    if controls is not None:
        subscribed.update({RESULT_TOPIC: None, NOTICE_TOPIC: None})

        def send_command(body, age):
            if not client.is_connected():
                return False
            expiry = Properties(PacketTypes.PUBLISH)
            expiry.MessageExpiryInterval = COMMAND_TTL - age
            # QoS 0 prevents Paho from resending control messages on reconnect.
            return client.publish(namespace + "/control/set", body, qos=0, retain=False, properties=expiry).rc == mqtt.MQTT_ERR_SUCCESS

        controls.connect_transport(send_command)
    if config.get("forecast") is True:
        subscribed[FORECAST_TOPIC] = FEEDS[FORECAST_TOPIC]
    if config.get("infra") is True:
        subscribed[TRANSMISSION_TOPIC] = FEEDS[TRANSMISSION_TOPIC]
        subscribed[NAS_TOPIC] = FEEDS[NAS_TOPIC]
        subscribed[BACKUP_TOPIC] = FEEDS[BACKUP_TOPIC]
        subscribed[NETWORK_TOPIC] = FEEDS[NETWORK_TOPIC]
        subscribed[ROUTERS_TOPIC] = FEEDS[ROUTERS_TOPIC]

    overrides = config.get("feed_topics", {})
    permitted = {"weather": "home/outdoor/weather", "aqi": "home/outdoor/aqi", "forecast": FORECAST_TOPIC}
    if not isinstance(overrides, dict) or overrides.keys() - permitted.keys():
        raise ValueError("invalid feed topics")
    mapped = {topic: topic_name(overrides.get(kind, topic)) for kind, topic in permitted.items()}
    topic_map = {}
    for topic in subscribed:
        wire = namespace + topic[len("cgdn1"):] if topic.startswith("cgdn1/") else mapped.get(topic, topic)
        if wire in topic_map or wire == namespace + "/control/set":
            raise ValueError("colliding MQTT topics")
        topic_map[wire] = topic

    def on_connect(client, userdata, flags, reason, properties):
        if reason == 0:
            client.subscribe([(topic, 1) for topic in topic_map])

    def set_connected(ready):
        overview.connected(ready)
        if controls is not None:
            controls.connected(ready)

    def on_subscribe(client, userdata, mid, granted, properties):
        set_connected(len(granted) == len(topic_map) and all(code.value in (0, 1, 2) for code in granted))

    def on_message(client, userdata, msg):
        topic = topic_map.get(msg.topic)
        if controls is not None and topic in (RESULT_TOPIC, NOTICE_TOPIC):
            controls.receive(topic, msg.payload, msg.retain)
        else:
            overview.ingest(topic, msg.payload, getattr(msg.properties, "MessageExpiryInterval", None))


    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_disconnect = lambda client, userdata, reason, properties: set_connected(False)
    client.on_message = on_message
    client.connect_async(config["broker"], config.get("port", 1883), 20)
    client.loop_start()
    return client


def notification_command(value, now):
    """Validate the browser draft and form the bounded, exact-topic V1 packet."""
    if not isinstance(value, dict) or value.keys() != CONTROL_SCHEMA["notify"].keys():
        raise ValueError("invalid notification fields")
    return packet_for(dict(value, op="notify"), now)


def handler_for(overview, username, password, *, fixture=False, controls=None, secure=False,
                hosts=("127.0.0.1", "localhost"), device_webui_url=None, router_labels=()):
    if (type(username) is not str or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", username)
            or type(password) is not str or not 16 <= len(password) <= 256):
        raise ValueError("dashboard credentials are required")
    token = base64.b64encode(f"{username}:{password}".encode("utf-8"))
    allowed = {route: ((ROOT / filename).read_bytes(), mime) for route, (filename, mime) in ASSETS.items()}
    csrf = secrets.token_urlsafe(32)
    scheme, standard_port = ("https", 443) if secure else ("http", 80)
    attempts = deque(maxlen=6)
    attempts_lock = Lock()

    class Handler(BaseHTTPRequestHandler):
        timeout = 3
        server_version = "SmartRoomDashboard"
        sys_version = ""

        def log_message(self, *_):
            pass

        def respond(self, status, body=b"", mime="text/plain; charset=utf-8", *, head=False):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            if status == 401:
                self.send_header("WWW-Authenticate", 'Basic realm="Smart Room Dashboard", charset="UTF-8"')
            if status == 405:
                self.send_header("Allow", "GET, HEAD, POST")
            self.end_headers()
            if not head:
                self.wfile.write(body)

        def authorized(self, head=False):
            port = self.server.server_port
            host_headers = self.headers.get_all("Host", [])
            allowed_hosts = {f"{host}:{port}" for host in hosts}
            if port == standard_port:
                allowed_hosts.update(hosts)
            if (len(host_headers) != 1 or host_headers[0] not in allowed_hosts
                    or self.headers.get("Sec-Fetch-Site") == "cross-site"):
                self.respond(403, head=head)
                return False
            credentials = self.headers.get_all("Authorization", [])
            auth = credentials[0].split(maxsplit=1) if len(credentials) == 1 else []
            if (len(auth) != 2 or auth[0].lower() != "basic"
                    or not secrets.compare_digest(auth[1].encode("utf-8"), token)):
                self.respond(401, head=head)
                return False
            return True

        def respond_json(self, status, value, *, head=False):
            self.respond(status, encode(value), "application/json; charset=utf-8", head=head)

        def read(self, head=False):
            if not self.authorized(head):
                return
            path = self.path
            if path == "/api/v1/overview":
                data = dict(overview.read(), fixture=fixture, control_available=controls is not None)
                if device_webui_url:
                    data["device_webui_url"] = device_webui_url
                if router_labels:
                    data["router_labels"] = router_labels
                self.respond_json(200, data, head=head)
            elif (fixture or controls is not None) and path == "/api/v1/control/session":
                self.respond_json(200, {"csrf": csrf}, head=head)
            elif controls is not None and path == "/api/v1/control/state":
                self.respond_json(200, controls.state(), head=head)
            elif controls is not None and re.fullmatch(r"/api/v1/control/notification/[0-9a-f]{32}", path):
                self.respond_json(200, controls.notice(path.rsplit("/", 1)[-1]), head=head)
            elif path.startswith("/api/v1/history/"):
                metric = path.removeprefix("/api/v1/history/")
                if metric in SERIES or metric == "pm10":
                    self.respond_json(200, overview.history(metric), head=head)
                else:
                    self.respond(404, head=head)
            elif path in allowed:
                self.respond(200, *allowed[path], head=head)
            else:
                self.respond(404, head=head)

        def do_GET(self):
            self.read()

        def do_HEAD(self):
            self.read(head=True)

        def do_POST(self):
            if not self.authorized():
                return
            live = controls is not None and self.path == "/api/v1/control/set"
            validate_fixture = fixture and self.path == "/api/v1/control/notification"
            if not live and not validate_fixture:
                self.respond(405)
                return
            if self.headers.get_all("Origin", []) != [f"{scheme}://{self.headers['Host']}"]:
                self.respond(403)
                return
            provided = self.headers.get_all("X-CGDN1-CSRF", [])
            if ((live and provided) or
                    (validate_fixture and (len(provided) != 1 or
                                           not secrets.compare_digest(provided[0].encode(), csrf.encode())))):
                self.respond(403)
                return
            length = self.headers.get_all("Content-Length", [])
            if (self.headers.get_all("Transfer-Encoding") or len(length) != 1
                    or not re.fullmatch(r"[0-9]{1,3}", length[0]) or not 1 <= int(length[0]) <= 512):
                self.respond(413)
                return
            if self.headers.get_all("Content-Type", []) != ["application/json"]:
                self.respond(415)
                return
            if validate_fixture:
                with attempts_lock:
                    received = time.monotonic()
                    while attempts and received - attempts[0] >= 60:
                        attempts.popleft()
                    allowed_attempt = len(attempts) < attempts.maxlen
                    if allowed_attempt:
                        attempts.append(received)
                if not allowed_attempt:
                    self.respond(429)
                    return
            try:
                raw = self.rfile.read(int(length[0]))
                if len(raw) != int(length[0]):
                    raise ValueError("incomplete body")
                value = json.loads(raw, object_pairs_hook=json_object)
                if live:
                    submitted_csrf = value.pop("csrf", None) if type(value) is dict else None
                    if type(submitted_csrf) is not str or not secrets.compare_digest(submitted_csrf.encode(), csrf.encode()):
                        self.respond(403)
                        return
                    status, reply = controls.execute(value)
                else:
                    command = notification_command(value, int(time.time()))
                    status, reply = 200, {"id": command["id"], "fixture": True, "status": "validated"}
            except (ValueError, RecursionError, TimeoutError):
                self.respond(400)
                return
            self.respond_json(status, reply)

        def unsupported(self):
            if self.authorized():
                self.respond(405)

        do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_CONNECT = do_TRACE = unsupported

    return Handler


class DashboardServer(ThreadingHTTPServer):
    """Bound the number of local HTTP requests that can hold a worker."""

    def __init__(self, endpoint, handler, tls=None):
        self._slots = BoundedSemaphore(8)
        super().__init__(endpoint, handler)
        if tls is not None:
            self.socket = tls.wrap_socket(self.socket, server_side=True, do_handshake_on_connect=False)

    def process_request(self, request, address):
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except Exception:
            self._slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self._slots.release()

    def handle_error(self, request, address):
        # A disconnected browser can close before a result is available.
        pass


def server_config(config, port_override=None):
    http = config.get("server", {})
    bind = ipaddress.IPv4Address(http.get("bind", "127.0.0.1"))
    port = port_override if port_override is not None else http.get("port", 8768)
    if not number(port, 1, 65535, integer=True):
        raise ValueError("invalid dashboard port")
    certificate, key = http.get("tls_cert"), http.get("tls_key")
    if bool(certificate) != bool(key) or (not bind.is_loopback and not certificate):
        raise ValueError("network binding requires TLS certificate and key")
    context = None
    if certificate:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(certificate, key)
    hostname = http.get("hostname")
    hosts = {str(bind)}
    if str(bind) == "127.0.0.1":
        hosts.add("localhost")
    if bind.is_unspecified:
        if not hostname:
            raise ValueError("wildcard binding requires a dashboard hostname")
        hosts.clear()
    if hostname:
        if not isinstance(hostname, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", hostname
        ):
            raise ValueError("invalid dashboard hostname")
        hosts.add(hostname.lower())
    return (str(bind), port), context, hosts


def local_web_url(value):
    if value is None or value == "":
        return None
    if type(value) is not str or len(value) > 256 or any(c.isspace() or ord(c) < 32 for c in value):
        raise ValueError("invalid device Web UI URL")
    target = urlsplit(value)
    if (target.scheme not in ("http", "https") or not target.hostname or target.username is not None
            or target.query or target.fragment or "\\" in value):
        raise ValueError("invalid device Web UI URL")
    # Accessing port also validates its numeric bounds.
    if target.port == 0:
        raise ValueError("invalid device Web UI port")
    return value

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--fixture", type=Path, help="Load synthetic MQTT records and skip the broker")
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    overview = Overview()
    try:
        config_path = args.config.resolve()
        if ROOT.parents[1] in config_path.parents or config_path.stat().st_size > 8192:
            raise ValueError("private config required")
        config = dashboard_config(json.loads(config_path.read_text(encoding="utf-8"), object_pairs_hook=json_object))
        auth = config["dashboard"]
        user, password = auth["username"], auth["password"]
        if not isinstance(user, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", user):
            raise ValueError("invalid dashboard user")
        if not isinstance(password, str) or not 16 <= len(password) <= 256:
            raise ValueError("invalid dashboard password")
        endpoint, tls, hosts = server_config(config, args.port)
        device_webui_url = local_web_url(config.get("device_webui_url"))
        router_labels = config.get("router_labels", [])
        if type(router_labels) is not list or len(router_labels) > 4 or any(
            type(label) is not str or not re.fullmatch(r"[A-Za-z0-9 _.-]{1,24}", label) for label in router_labels
        ):
            raise ValueError("invalid router labels")
        controls = None
        if args.fixture:
            fixture = json.loads(args.fixture.read_text(encoding="utf-8"))
            overview.connected(fixture["connected"])
            records = [(r["topic"], r) for r in fixture.get("previous", [])]
            records.extend(fixture["records"].items())
            for topic, record in records:
                payload = dict(record["payload"])
                if payload["ts"] is not None:
                    payload["ts"] = int(time.time()) - record["age_s"]
                if topic == FORECAST_TOPIC:
                    payload["base"] += payload["ts"]
                    if payload["until"] is not None:
                        payload["until"] += payload["ts"]
                if not overview.ingest(topic, json.dumps(payload).encode()):
                    raise ValueError("invalid fixture record")
        else:
            mqtt_config = config["mqtt"]
            if not all(isinstance(mqtt_config[k], str) and 0 < len(mqtt_config[k]) <= 256
                       for k in ("broker", "username", "password")):
                raise ValueError("invalid MQTT connection settings")
            if not number(mqtt_config.get("port", 1883), 1, 65535, integer=True):
                raise ValueError("invalid MQTT port")
            if password == mqtt_config["password"]:
                raise ValueError("use separate account secrets")
            for option in ("controls", "weather", "aqi", "forecast", "infra"):
                if option in mqtt_config and type(mqtt_config[option]) is not bool:
                    raise ValueError("invalid MQTT option")
            if mqtt_config.get("controls", True):
                controls = ControlGateway()
    except (KeyError, TypeError, ValueError, OSError, AttributeError):
        parser.error("Invalid or unavailable private configuration or fixture")
    handler = handler_for(overview, user, password, fixture=bool(args.fixture), controls=controls,
                          secure=tls is not None, hosts=hosts, device_webui_url=device_webui_url, router_labels=router_labels)
    with DashboardServer(endpoint, handler, tls) as server:
        client = None if args.fixture else mqtt_start(overview, config["mqtt"], controls)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            if client:
                client.disconnect()
                client.loop_stop()


if __name__ == "__main__":
    main()
