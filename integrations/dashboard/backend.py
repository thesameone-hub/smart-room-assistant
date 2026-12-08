"""Loopback dashboard serving a bounded, authenticated read model."""
from __future__ import annotations

import argparse
import base64
from collections import deque
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import math
from pathlib import Path
import re
import secrets
from threading import Lock
import time
import uuid


ROOT = Path(__file__).resolve().parent
TOPICS = {
    "cgdn1/status": ("status", None),
    "cgdn1/telemetry/summary": ("indoor", 180),
    "home/outdoor/weather": ("weather", 7200),
    "home/outdoor/aqi": ("aqi", 7200),
}
FORECAST_TOPIC = "home/outdoor/forecast"
AQI_FORECAST_TOPIC = "home/outdoor/aqi_forecast"
INTEL_TOPIC = "cgdn1/telemetry/intel"
TRANSMISSION_TOPIC = "home/infra/transmission/status"
NAS_TOPIC = "home/infra/nas/status"
BACKUP_TOPIC = "home/infra/backup/status"
NETWORK_TOPIC = "home/infra/network/status"
ROUTERS_TOPIC = "home/infra/routers/status"
FEEDS = {
    **TOPICS,
    FORECAST_TOPIC: ("forecast", 7200),
    AQI_FORECAST_TOPIC: ("aqi_forecast", 7200),
    INTEL_TOPIC: ("intel", 180),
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
TRANSMISSION_OPT_KEYS = frozenset(("fid", "fname", "ferr", "fack"))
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
    "co2": ("indoor", "co2"), "pm25": ("indoor", "pm25"), "pm10": ("indoor", "pm10"), "pm1": ("indoor", "pm1"),
    "temp": ("indoor", "temp"), "rh": ("indoor", "rh"),
    "outdoor_temp": ("weather", "temp_c"), "outdoor_pm25": ("aqi", "pm25"), "outdoor_pm10": ("aqi", "pm10"),
}
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/login.html": ("login.html", "text/html; charset=utf-8"),
    "/login.js": ("login.js", "application/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/preview.js": ("preview.js", "application/javascript; charset=utf-8"),
    "/oled-fonts.js": ("oled-fonts.js", "application/javascript; charset=utf-8"),
    "/oled-preview.js": ("oled-preview.js", "application/javascript; charset=utf-8"),
    "/dashboard-appearance.js": ("dashboard-appearance.js", "application/javascript; charset=utf-8"),
    "/dashboard-settings.js": ("dashboard-settings.js", "application/javascript; charset=utf-8"),
    "/dashboard-views.js": ("dashboard-views.js", "application/javascript; charset=utf-8"),
    "/dashboard-pages.js": ("dashboard-pages.js", "application/javascript; charset=utf-8"),
    "/dashboard-insights.js": ("dashboard-insights.js", "application/javascript; charset=utf-8"),
    "/dashboard-productivity.js": ("dashboard-productivity.js", "application/javascript; charset=utf-8"),
    "/dashboard-notifications.js": ("dashboard-notifications.js", "application/javascript; charset=utf-8"),
    "/dashboard-history.js": ("dashboard-history.js", "application/javascript; charset=utf-8"),
    "/dashboard-shell.js": ("dashboard-shell.js", "application/javascript; charset=utf-8"),
    "/weather-credits.html": ("weather-credits.html", "text/html; charset=utf-8"),
    "/icons.svg": ("icons.svg", "image/svg+xml"),
}


def _intel_mod():
    try:
        from integrations.dashboard import intel as iq
        return iq
    except ImportError:
        import intel as iq
        return iq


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
        fields = {"v", "ts", "fw", "state"}
        if "custom_schema" in value:
            if type(value["custom_schema"]) is not int or value["custom_schema"] != 1:
                return None
            fields.add("custom_schema")
            if "custom_types" in value:
                if type(value["custom_types"]) is not int or value["custom_types"] not in (1, 3, 7, 15, 31, 63, 127):
                    return None
                fields.add("custom_types")
        if (value.keys() == fields and value["ts"] is None
                and value["state"] in ("online", "offline")
                and isinstance(value["fw"], str)
                and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][a-zA-Z0-9.-]+)?", value["fw"])):
            return value
        return None
    ts = value.get("ts")
    if type(ts) is not int or ts < 1704067200 or not 0 <= now - ts < max_age:
        return None
    if kind == "aqi_forecast":
        if (value.keys() != {"v", "ts", "src", "base", "hourly"} or value["src"] != "open-meteo"
                or not number(value["base"], ts - 3600, ts + 10800, integer=True)
                or not isinstance(value.get("hourly"), str) or len(value["hourly"]) != 216):
            return None
        for off in range(0, 216, 9):
            if not re.fullmatch(r"(?:---|\d{3}){3}", value["hourly"][off:off + 9]):
                return None
        return value
    if kind == "intel":
        if (isinstance(value.get("sev"), str) and value["sev"] in SEVERITIES
                and number(value.get("tier"), 1, 6, integer=True)
                and value.get("conf") in ("none", "low", "medium", "high")
                and value.get("pred") in ("none", "insufficient", "unstable", "exceeded", "approaching")):
            return value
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
        if (not (TRANSMISSION_KEYS <= value.keys() <= (TRANSMISSION_KEYS | TRANSMISSION_OPT_KEYS))
                or value["src"] != "transmission" or type(value["avail"]) is not bool):
            return None
        opt_present = value.keys() - TRANSMISSION_KEYS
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
            if "fid" in value:
                if not number(value["fid"], 0, 4_294_967_295, integer=True) or (value["failed"] == 0 and value["fid"] != 0):
                    return None
            if "fname" in value:
                fn = value["fname"]
                if (value["failed"] == 0 or type(fn) is not str or not 1 <= len(fn.encode("utf-8")) <= 48
                        or not fn.strip(" ") or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in fn)):
                    return None
            if "ferr" in value:
                if value["failed"] == 0 or value["ferr"] not in ("local", "tracker"):
                    return None
            if "fack" in value:
                if not number(value["fack"], 0, 999, integer=True):
                    return None
        elif (opt_present or value["err"] not in ("unavailable", "auth_failed")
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
    v5_keys = ext_keys | {"oled", "lvl"}
    if (value.keys() in (core_keys, ext_keys, v5_keys)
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
        self._action = None
        self._tx_failures = None
        self._tx_acks = {}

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
        result = {"metric": metric, "generated_at": now, "available": metric in SERIES or metric == "indoor", "points": []}
        if metric == "indoor":
            with self._lock:
                result["points"] = [[ts, *(value.get(k) for k in ("co2", "pm25", "temp", "rh"))]
                                    for ts, value in self._history["indoor"] if now - 86400 <= ts <= now]
        elif metric in SERIES:
            kind, field = SERIES[metric]
            with self._lock:
                result["points"] = [(timestamp, value[field]) for timestamp, value in self._history[kind]
                                    if now - 86400 <= timestamp <= now and value.get(field) is not None]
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

    def set_tx_failures(self, doc):
        with self._lock:
            self._tx_failures = doc

    def transmission_failures(self):
        now = int(self._clock())
        with self._lock:
            if not self._tx_failures:
                return {
                    "state": "missing", "avail": False, "err": None, "web_port": 9091,
                    "total_failed": 0, "unacked_failed": 0, "acked_failed": 0,
                    "truncated": False, "ack_enabled": True, "items": [],
                }
            doc = self._tx_failures
            items = []
            unacked = acked = 0
            for it in doc.get("items", []):
                key = it["ack_key"]
                ack_ts = self._tx_acks.get(key)
                det = it.get("detected_ts")
                is_acked = ack_ts is not None and (det is None or det <= ack_ts)
                if is_acked:
                    acked += 1
                else:
                    unacked += 1
                items.append({**it, "acked": is_acked, "acked_ts": ack_ts if is_acked else None})
            items.sort(key=lambda x: (1 if x["acked"] else 0, -x["error_code"], -(x.get("detected_ts") or x.get("activity_ts") or 0), x["tid"]))
            return {
                "state": "fresh", "ts": now, "avail": bool(doc.get("avail", True)), "err": doc.get("err"),
                "web_port": int(doc.get("web_port", 9091)), "total_failed": unacked + acked,
                "unacked_failed": unacked, "acked_failed": acked,
                "truncated": bool(doc.get("truncated", False)), "ack_enabled": True, "items": items,
            }

    def ack_transmission(self, op, key):
        if op not in ("ack", "unack") or not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{16}:[23]", key):
            raise ValueError("invalid ack request")
        now = int(self._clock())
        with self._lock:
            if op == "ack":
                self._tx_acks[key] = now
            else:
                self._tx_acks.pop(key, None)
        return self.transmission_failures()

    def handle_action(self, payload):
        iq = _intel_mod()
        cmd = iq.validate_action_command(payload)
        now = int(self._clock())
        with self._lock:
            rec_ind = self._records.get("indoor")
            ind = rec_ind[0] if (rec_ind and now < rec_ind[2] and rec_ind[0]["ts"] <= now) else None
            pts_by_m = {
                m: [(ts, val.get(m)) for ts, val in self._history["indoor"] if val.get(m) is not None]
                for m in ("co2", "pm25", "pm10", "temp", "rh")
            }
            if cmd["cmd"] == "start":
                base = iq.robust_baseline(pts_by_m, now)
                if ind and all(v is None for v in base.values()):
                    base = {k: ind.get(k) for k in ("co2", "pm25", "pm10", "temp", "rh")}
                self._action = {
                    "id": uuid.uuid4().hex, "type": cmd["type"], "origin": "manual",
                    "active": True, "start_ts": now, "ended_ts": None, "baseline": base, "outcome": "Tracking",
                }
            else:
                if not self._action or not self._action.get("active"):
                    raise ValueError("no active action")
                self._action = {
                    **self._action, "active": False, "ended_ts": now,
                    "end_readings": dict(ind) if ind else {},
                    "outcome": "Cancelled" if cmd["cmd"] == "cancel" else "Finished",
                }
            return dict(self._action)

    def intel(self, horizon_min=15):
        iq = _intel_mod()
        ov = self.read()
        now = ov["generated_at"]
        indoor = ov["indoor"]["data"]
        weather = ov["weather"]["data"]
        aqi = ov["aqi"]["data"]
        with self._lock:
            pts = {
                m: [(ts, val.get(m)) for ts, val in self._history["indoor"] if val.get(m) is not None]
                for m in iq.METRIC_BOUNDS
            }
            dev_intel = ov["intel"]["data"] if ov.get("intel", {}).get("state") == "fresh" else None
            fc_air = ov["aqi_forecast"]["data"] if ov.get("aqi_forecast", {}).get("state") == "fresh" else None
            act = dict(self._action) if self._action else None
        trends = {m: iq.analyze_series(m, pts[m], now) for m in iq.METRIC_BOUNDS}
        co2_p = iq.predict_threshold(trends["co2"], "CO2", 1000.0, 4.0, horizon_min)
        pm_p = iq.predict_threshold(trends["pm25"], "PM2.5", 25.0, 0.8, horizon_min)
        prediction = co2_p if co2_p["state"] == "approaching" else (pm_p if pm_p["state"] == "approaching" else co2_p)
        aqi_hours = iq.parse_aqi_forecast(fc_air, now)
        vent = iq.evaluate_ventilation(indoor, weather, aqi, aqi_hours, 1000.0, 25.0, co2_p["state"] == "approaching")
        act_st = iq.compute_action_status(act, indoor, now, recent_sample_count=len(pts["co2"]))
        fw = (ov["status"]["data"] or {}).get("fw") or ""
        v05 = bool(re.match(r"^0\.([5-9]|[1-9]\d+)\.", fw))
        online = (ov["status"]["data"] or {}).get("state") == "online"
        sev = indoor["sev"] if (online and indoor) else "WAIT"
        source = "router3_offline"
        tier, conf, pred_flag = 6, trends["co2"]["confidence"], False
        hl = (indoor.get("act") or sev) if (online and indoor) else "Device offline"
        rsn = (indoor.get("rsn") or "") if (online and indoor) else "Waiting for telemetry"
        if dev_intel:
            source, tier, conf = "device_v05", dev_intel["tier"], dev_intel["conf"]
            pred_flag = dev_intel["pred"] == "approaching" and tier == 4
        elif online and indoor:
            source = "router3_v04_compat"
            if sev == "OK" and prediction["state"] == "approaching":
                pred_flag, hl, rsn = True, "CO2 approaching high", prediction["summary"]
            elif sev == "OK" and act_st.get("active"):
                hl, rsn = iq.ACTION_LABELS.get(act_st["type"], "Action tracked"), act_st["summary"]
        return {
            "generated_at": now, "source": source,
            "firmware": {"version": fw or None, "v05_capable": v05,
                         "oled_state": indoor.get("oled") if indoor else None,
                         "display_level": indoor.get("lvl") if indoor else None},
            "summary": {"severity": sev, "tier": tier, "predictive": pred_flag, "confidence": conf,
                        "headline": hl, "reason": rsn, "snoozed": bool(indoor and indoor.get("snoozed"))},
            "trends": trends, "prediction": prediction, "ventilation": vent, "action": act_st,
            "aqi_forecast": {"available": bool(aqi_hours), "hours": aqi_hours},
        }


def mqtt_start(overview, config):
    import paho.mqtt.client as mqtt

    client = mqtt.Client(protocol=mqtt.MQTTv5)
    client.username_pw_set(config["username"], config["password"])
    client.reconnect_delay_set(min_delay=2, max_delay=30)
    topics = dict(TOPICS)
    if config.get("forecast") is True:
        topics[FORECAST_TOPIC] = FEEDS[FORECAST_TOPIC]
        topics[AQI_FORECAST_TOPIC] = FEEDS[AQI_FORECAST_TOPIC]
    if config.get("intel") is True:
        topics[INTEL_TOPIC] = FEEDS[INTEL_TOPIC]
    if config.get("infra") is True:
        topics[TRANSMISSION_TOPIC] = FEEDS[TRANSMISSION_TOPIC]
        topics[NAS_TOPIC] = FEEDS[NAS_TOPIC]
        topics[BACKUP_TOPIC] = FEEDS[BACKUP_TOPIC]
        topics[NETWORK_TOPIC] = FEEDS[NETWORK_TOPIC]
        topics[ROUTERS_TOPIC] = FEEDS[ROUTERS_TOPIC]

    def on_connect(client, userdata, flags, reason, properties):
        if reason == 0:
            client.subscribe([(topic, 1) for topic in topics])

    def on_subscribe(client, userdata, mid, granted, properties):
        overview.connected(len(granted) == len(topics) and all(code.value in (0, 1, 2) for code in granted))

    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_disconnect = lambda client, userdata, reason, properties: overview.connected(False)
    client.on_message = lambda client, userdata, msg: overview.ingest(
        msg.topic, msg.payload, getattr(msg.properties, "MessageExpiryInterval", None))
    client.connect_async(config["broker"], config.get("port", 1883), 20)
    client.loop_start()
    return client


def notification_command(value, now):
    """Validate the browser draft and form the bounded, exact-topic V1 packet."""
    required = {"title", "body", "duration", "wake", "urgent"}
    optional = {"persistent", "led"}
    if not isinstance(value, dict) or not required <= value.keys() <= (required | optional):
        raise ValueError("invalid notification fields")
    for name, limit in (("title", 48), ("body", 180)):
        text = value[name]
        if (type(text) is not str or len(text.encode("utf-8")) > limit
                or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in text)):
            raise ValueError("invalid notification text")
    persistent = value.get("persistent", False)
    led = value.get("led", True)
    if type(persistent) is not bool or type(led) is not bool:
        raise ValueError("invalid notification options")
    dur_ok = number(value["duration"], 0, 0, integer=True) if persistent else number(value["duration"], 5, 120, integer=True)
    if (not value["body"].strip(" ") or not dur_ok
            or type(value["wake"]) is not bool or type(value["urgent"]) is not bool):
        raise ValueError("invalid notification options")
    packet = {"v": 1, "ts": now, "ttl": 15, "id": uuid.uuid4().hex, "op": "notify", **value}
    worst = {**packet, "ts": 4294967295}
    wire = json.dumps(worst, ensure_ascii=False, separators=(",", ":")).replace("/", "\\/")
    if len(wire.encode("utf-8")) > 512:
        raise ValueError("notification exceeds the MQTT payload limit")
    return packet


def handler_for(overview, username, password, *, fixture=False):
    token = base64.b64encode(f"{username}:{password}".encode("utf-8"))
    allowed = {route: ((ROOT / filename).read_bytes(), mime) for route, (filename, mime) in ASSETS.items()}
    csrf = secrets.token_urlsafe(32) if fixture else ""
    attempts = deque(maxlen=6)
    auth_lock = Lock()
    auth_failures = {}
    auth_window = 300.0
    auth_max_failures = 5
    auth_max_ips = 64

    class Handler(BaseHTTPRequestHandler):
        timeout = 3
        server_version = "SmartRoomDashboard"
        sys_version = ""

        def log_message(self, *_):
            pass

        def respond(self, status, body=b"", mime="text/plain; charset=utf-8", *, head=False, retry_after=None):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            if status == 401:
                self.send_header("WWW-Authenticate", 'Basic realm="Smart Room Dashboard", charset="UTF-8"')
            if status == 429 and retry_after is not None:
                self.send_header("Retry-After", str(retry_after))
            if status == 405:
                self.send_header("Allow", "GET, HEAD")
            self.end_headers()
            if not head:
                self.wfile.write(body)

        def _drain_body(self, limit=8192):
            declared = self.headers.get("Content-Length", "")
            if not declared.isdigit() or self.headers.get("Transfer-Encoding"):
                return b""
            size = min(int(declared), limit)
            if size <= 0:
                return b""
            # A short wait: a client may declare a length and send nothing.
            self.connection.settimeout(0.5)
            try:
                return self.rfile.read(size)
            except TimeoutError:
                return b""
            finally:
                self.connection.settimeout(self.timeout)

        def authorized(self, head=False):
            port = self.server.server_port
            if (len(self.headers.get_all("Host", [])) != 1
                    or self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}")
                    or self.headers.get("Sec-Fetch-Site") == "cross-site"):
                self.respond(403, head=head)
                return False
            peer = self.client_address[0] if self.client_address else "unknown"
            now = time.monotonic()
            with auth_lock:
                recent = auth_failures.get(peer)
                if recent is not None:
                    while recent and now - recent[0] >= auth_window:
                        recent.popleft()
                    if not recent:
                        del auth_failures[peer]
                    elif len(recent) >= auth_max_failures:
                        wait_s = max(1, int(math.ceil(auth_window - (now - recent[0]))))
                        self.respond(429, head=head, retry_after=wait_s)
                        return False
            raw_auth = self.headers.get("Authorization", "")
            auth = raw_auth.split(maxsplit=1)
            if (len(auth) != 2 or auth[0].lower() != "basic"
                    or not secrets.compare_digest(auth[1].encode("utf-8"), token)):
                if raw_auth:
                    with auth_lock:
                        if peer not in auth_failures and len(auth_failures) >= auth_max_ips:
                            oldest = min(auth_failures, key=lambda ip: auth_failures[ip][-1] if auth_failures[ip] else 0.0)
                            del auth_failures[oldest]
                        bucket = auth_failures.setdefault(peer, deque(maxlen=auth_max_failures))
                        bucket.append(now)
                self.respond(401, head=head)
                return False
            with auth_lock:
                auth_failures.pop(peer, None)
            return True

        def read(self, head=False):
            if not self.authorized(head):
                return
            if self.path == "/api/v1/overview":
                body = json.dumps(dict(overview.read(), fixture=fixture), allow_nan=False).encode("utf-8")
                self.respond(200, body, "application/json; charset=utf-8", head=head)
            elif self.path == "/api/v1/intel":
                body = json.dumps(overview.intel(), allow_nan=False).encode("utf-8")
                self.respond(200, body, "application/json; charset=utf-8", head=head)
            elif fixture and self.path == "/api/v1/control/session":
                self.respond(200, json.dumps({"csrf": csrf}).encode(), "application/json; charset=utf-8", head=head)
            elif fixture and self.path == "/api/v1/transmission/failures":
                body = json.dumps(overview.transmission_failures(), allow_nan=False).encode("utf-8")
                self.respond(200, body, "application/json; charset=utf-8", head=head)
            elif self.path.startswith("/api/v1/history/"):
                metric = self.path.removeprefix("/api/v1/history/")
                if metric in SERIES or metric == "indoor":
                    body = json.dumps(overview.history(metric), allow_nan=False).encode("utf-8")
                    self.respond(200, body, "application/json; charset=utf-8", head=head)
                else:
                    self.respond(404, head=head)
            elif self.path in allowed:
                self.respond(200, *allowed[self.path], head=head)
            else:
                self.respond(404, head=head)

        def do_GET(self):
            self.read()

        def do_HEAD(self):
            self.read(head=True)

        def do_POST(self):
            # Drain declared bodies up to 8 KiB before any rejection; closing with unread
            # data makes Windows sockets send RST (ConnectionAbortedError) instead of returning the status.
            payload = self._drain_body()
            if not fixture or self.path not in ("/api/v1/control/notification", "/api/v1/intel/action", "/api/v1/transmission/ack"):
                self.respond(405)
                return
            if not self.authorized():
                return
            provided = self.headers.get_all("X-CGDN1-CSRF", [])
            if self.headers.get_all("Origin", []) != ["http://" + self.headers["Host"]]:
                self.respond(403)
                return
            length = self.headers.get_all("Content-Length", [])
            if (self.headers.get_all("Transfer-Encoding")
                    or len(length) != 1 or not length[0].isdigit() or not 2 <= int(length[0]) <= 512):
                self.respond(413)
                return
            if self.headers.get_all("Content-Type", []) != ["application/json"]:
                self.respond(415)
                return
            if self.path == "/api/v1/transmission/ack":
                try:
                    raw = payload
                    if len(raw) != int(length[0]):
                        raise ValueError("incomplete body")
                    body = json.loads(raw, object_pairs_hook=json_object)
                    if not isinstance(body, dict) or body.keys() != {"csrf", "op", "key"}:
                        raise ValueError("invalid body")
                    tok = body.get("csrf")
                    if type(tok) is not str or not secrets.compare_digest(tok.encode(), csrf.encode()):
                        self.respond(403)
                        return
                    result = overview.ack_transmission(body["op"], body["key"])
                except (ValueError, RecursionError, TimeoutError):
                    self.respond(400)
                    return
                self.respond(200, json.dumps(result, allow_nan=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if self.path == "/api/v1/intel/action":
                try:
                    raw = payload
                    if len(raw) != int(length[0]):
                        raise ValueError("incomplete body")
                    body = json.loads(raw, object_pairs_hook=json_object)
                    if not isinstance(body, dict):
                        raise ValueError("object required")
                    tok = body.get("csrf") or (provided[0] if len(provided) == 1 else "")
                    if type(tok) is not str or not secrets.compare_digest(tok.encode(), csrf.encode()):
                        self.respond(403)
                        return
                    action = overview.handle_action(body)
                except (ValueError, RecursionError, TimeoutError):
                    self.respond(400)
                    return
                self.respond(200, json.dumps({"ok": True, "action": action}).encode(), "application/json; charset=utf-8")
                return
            if len(provided) != 1 or not secrets.compare_digest(provided[0].encode(), csrf.encode()):
                self.respond(403)
                return
            received = time.monotonic()
            while attempts and received - attempts[0] >= 60:
                attempts.popleft()
            if len(attempts) >= attempts.maxlen:
                self.respond(429)
                return
            attempts.append(received)
            try:
                raw = payload
                if len(raw) != int(length[0]):
                    raise ValueError("incomplete body")
                command = notification_command(json.loads(raw, object_pairs_hook=json_object), int(time.time()))
            except (ValueError, RecursionError, TimeoutError) as exc:
                if "MQTT payload limit" in str(exc):
                    self.respond(413, json.dumps({"error": "wire size", "limit": 512}).encode(), "application/json; charset=utf-8")
                else:
                    self.respond(400)
                return
            result = {"id": command["id"], "fixture": True, "status": "validated"}
            self.respond(200, json.dumps(result).encode(), "application/json; charset=utf-8")

        def unsupported(self):
            self._drain_body()
            self.respond(405)

        do_PUT = do_PATCH = do_DELETE = do_OPTIONS = unsupported

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--fixture", type=Path, help="Load synthetic MQTT records and skip the broker")
    parser.add_argument("--port", type=int, default=8768)
    args = parser.parse_args()
    clk = [time.time()]
    overview = Overview(clock=(lambda: clk[0]) if args.fixture else time.time)
    try:
        config_path = args.config.resolve()
        if ROOT.parents[1] in config_path.parents or config_path.stat().st_size > 8192:
            raise ValueError("private config required")
        config = json.loads(config_path.read_text(encoding="utf-8"))
        auth = config["dashboard"]
        user, password = auth["username"], auth["password"]
        if not isinstance(user, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", user):
            raise ValueError("invalid dashboard user")
        if not isinstance(password, str) or not 16 <= len(password) <= 256:
            raise ValueError("invalid dashboard password")
        if args.fixture:
            now_base = int(time.time())
            fixture = json.loads(args.fixture.read_text(encoding="utf-8"))
            overview.connected(fixture["connected"])
            records = [(r["topic"], r) for r in fixture.get("previous", [])]
            records.extend(fixture["records"].items())
            for topic, record in records:
                payload = dict(record["payload"])
                clk[0] = now_base - int(record.get("age_s", 0))
                if payload["ts"] is not None:
                    payload["ts"] = int(clk[0])
                if topic in (FORECAST_TOPIC, AQI_FORECAST_TOPIC):
                    payload["base"] += payload["ts"]
                    if payload.get("until") is not None:
                        payload["until"] += payload["ts"]
                if not overview.ingest(topic, json.dumps(payload).encode()):
                    raise ValueError(f"invalid fixture record: {topic}")
            if isinstance(fixture.get("transmission_failures"), dict):
                overview.set_tx_failures(fixture["transmission_failures"])
            overview._clock = time.time
        else:
            mqtt_config = config["mqtt"]
            if not all(isinstance(mqtt_config[k], str) and 0 < len(mqtt_config[k]) <= 256
                       for k in ("broker", "username", "password")):
                raise ValueError("invalid MQTT connection settings")
            if not number(mqtt_config.get("port", 1883), 1, 65535, integer=True):
                raise ValueError("invalid MQTT port")
            if password == mqtt_config["password"]:
                raise ValueError("use separate account secrets")
    except (KeyError, TypeError, ValueError, OSError):
        parser.error("Invalid or unavailable private configuration or fixture")
    with HTTPServer(("127.0.0.1", args.port), handler_for(overview, user, password, fixture=bool(args.fixture))) as server:
        client = None if args.fixture else mqtt_start(overview, config["mqtt"])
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
