"""Evaluate configured target reachability and network health into bounded V1 MQTT payloads."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import ipaddress
import json
import ipaddress
import socket
from pathlib import Path
import re
import threading
import time

if __package__:
    from .cgdn1_infra_config import collector_config
else:
    from cgdn1_infra_config import collector_config

import paho.mqtt.client as mqtt
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties


NETWORK_TOPIC = "home/infra/network/status"
ROUTERS_TOPIC = "home/infra/routers/status"
EVENT_TOPIC = "home/infra/network/event"
NOTIFY_TOPIC = "cgdn1/notify/push"

STATUS_TTL = 180
EVENT_TTL = 300
DEDUP_TTL = 86400
MAX_PAYLOAD = 512
MIN_EPOCH = 1704067200
MAX_SEEN_IDS = 64

LINK_STATES = frozenset(("ok", "down", "maint", "unknown"))
TS_STATES = frozenset(("running", "stopped", "needs_login", "unavailable", "unknown"))
MQTT_STATES = frozenset(("ok", "degraded", "unknown"))
ERR_STATES = frozenset(("partial", "unavailable"))
EVENT_CATEGORIES = frozenset(("routers", "internet", "dns", "tailscale", "restart", "services"))
EVENT_KINDS = frozenset(("down", "recovered", "restarted", "degraded"))

ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
IFACE_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,16}$")

NETWORK_KEYS = frozenset((
    "v", "ts", "ttl", "src", "gw", "inet", "dns", "ts_state", "ts_online", "mqtt",
    "up_s", "load", "ram_pct", "ram_mb", "temp_c", "rx_kbs", "tx_kbs", "iface",
    "maint", "restarted", "svc_down", "err",
))
ROUTERS_KEYS = frozenset((
    "v", "ts", "ttl", "src", "online", "total",
    "r1", "r2", "r3", "r4",
    "r1_ms", "r2_ms", "r3_ms", "r4_ms",
    "r1_f", "r2_f", "r3_f", "r4_f",
    "maint", "err",
))
EVENT_KEYS = frozenset(("v", "ts", "id", "src", "cat", "event", "target", "reason"))
NOTIFY_KEYS = frozenset(("v", "ts", "id", "title", "text", "ttl", "urgent"))


def _json_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _is_int(value, low, high):
    return type(value) is int and low <= value <= high


def _is_num(value, low, high):
    return type(value) in (int, float) and low <= value <= high


def in_maintenance_window(
    epoch_s: int,
    *,
    tz_offset_s: int = 0,
    start_min: int = 0,
    end_min: int = 0,
) -> bool:
    """Return True if local wall-clock time falls inside the daily reboot maintenance window."""
    local_sec = (int(epoch_s) + int(tz_offset_s)) % 86400
    minute_of_day = local_sec // 60
    if start_min <= end_min:
        return start_min <= minute_of_day < end_min
    return minute_of_day >= start_min or minute_of_day < end_min


def parse_meminfo(raw: str) -> tuple[int | None, int | None]:
    """Return (avail_mb, used_pct) from /proc/meminfo."""
    total_kb = None
    avail_kb = None
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        if parts[0] == "MemTotal:":
            total_kb = int(parts[1])
        elif parts[0] == "MemAvailable:":
            avail_kb = int(parts[1])
    if not total_kb or avail_kb is None or total_kb <= 0:
        return None, None
    avail_kb = max(0, min(avail_kb, total_kb))
    used_pct = int(round((total_kb - avail_kb) * 100.0 / total_kb))
    return avail_kb // 1024, max(0, min(100, used_pct))


def parse_loadavg(raw: str) -> float | None:
    """Return 1-minute load average from /proc/loadavg."""
    parts = raw.strip().split()
    if not parts:
        return None
    try:
        val = float(parts[0])
    except ValueError:
        return None
    if val < 0 or val > 256:
        return None
    return round(val, 2)


def parse_uptime(raw: str) -> int | None:
    """Return integer system uptime seconds from /proc/uptime."""
    parts = raw.strip().split()
    if not parts:
        return None
    try:
        val = int(float(parts[0]))
    except ValueError:
        return None
    return val if val >= 0 else None


def parse_net_dev(raw: str, iface: str) -> tuple[int, int] | None:
    """Return (rx_bytes, tx_bytes) for iface from /proc/net/dev."""
    for line in raw.splitlines():
        if ":" not in line:
            continue
        name, rest = line.split(":", 1)
        if name.strip() == iface:
            cols = rest.split()
            if len(cols) >= 9:
                try:
                    return int(cols[0]), int(cols[8])
                except ValueError:
                    return None
    return None


def validate_network_status(payload, now: int, max_age: int = STATUS_TTL):
    if isinstance(payload, (bytes, bytearray, str)):
        if len(payload) > MAX_PAYLOAD:
            return None
        try:
            obj = json.loads(payload, object_pairs_hook=_json_object)
        except (ValueError, UnicodeDecodeError, RecursionError):
            return None
    else:
        obj = payload
    if not isinstance(obj, dict) or obj.keys() != NETWORK_KEYS:
        return None
    if obj["v"] != 1 or obj["src"] != "net" or not _is_int(obj["ttl"], 60, 600):
        return None
    ts = obj["ts"]
    if not _is_int(ts, MIN_EPOCH, now) or now - ts >= max_age:
        return None
    if obj["gw"] not in LINK_STATES or obj["inet"] not in LINK_STATES or obj["dns"] not in LINK_STATES:
        return None
    if obj["ts_state"] not in TS_STATES or type(obj["ts_online"]) is not bool or obj["mqtt"] not in MQTT_STATES:
        return None
    if obj["up_s"] is not None and not _is_int(obj["up_s"], 0, 500_000_000):
        return None
    if obj["load"] is not None and not _is_num(obj["load"], 0.0, 256.0):
        return None
    if obj["ram_pct"] is not None and not _is_int(obj["ram_pct"], 0, 100):
        return None
    if obj["ram_mb"] is not None and not _is_int(obj["ram_mb"], 0, 65535):
        return None
    if obj["temp_c"] is not None and not _is_int(obj["temp_c"], 0, 150):
        return None
    if obj["rx_kbs"] is not None and not _is_num(obj["rx_kbs"], 0.0, 10_000_000.0):
        return None
    if obj["tx_kbs"] is not None and not _is_num(obj["tx_kbs"], 0.0, 10_000_000.0):
        return None
    if not isinstance(obj["iface"], str) or not IFACE_PATTERN.fullmatch(obj["iface"]):
        return None
    if type(obj["maint"]) is not bool or type(obj["restarted"]) is not bool:
        return None
    if not _is_int(obj["svc_down"], 0, 32):
        return None
    if obj["err"] is not None and obj["err"] not in ERR_STATES:
        return None
    encoded = json.dumps(obj, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(encoded) > MAX_PAYLOAD:
        return None
    return obj


def validate_routers_status(payload, now: int, max_age: int = STATUS_TTL):
    if isinstance(payload, (bytes, bytearray, str)):
        if len(payload) > MAX_PAYLOAD:
            return None
        try:
            obj = json.loads(payload, object_pairs_hook=_json_object)
        except (ValueError, UnicodeDecodeError, RecursionError):
            return None
    else:
        obj = payload
    if not isinstance(obj, dict) or obj.keys() != ROUTERS_KEYS:
        return None
    if obj["v"] != 1 or obj["src"] != "routers" or not _is_int(obj["ttl"], 60, 600):
        return None
    ts = obj["ts"]
    if not _is_int(ts, MIN_EPOCH, now) or now - ts >= max_age:
        return None
    if not _is_int(obj["total"], 1, 4) or not _is_int(obj["online"], 0, obj["total"]):
        return None
    for idx in range(1, 5):
        st = obj[f"r{idx}"]
        ms = obj[f"r{idx}_ms"]
        fails = obj[f"r{idx}_f"]
        if st not in LINK_STATES or not _is_int(fails, 0, 10000):
            return None
        if ms is not None and not _is_int(ms, 0, 10000):
            return None
    if type(obj["maint"]) is not bool:
        return None
    if obj["err"] is not None and obj["err"] not in ERR_STATES:
        return None
    encoded = json.dumps(obj, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(encoded) > MAX_PAYLOAD:
        return None
    return obj


def validate_event(payload, now: int, max_age: int = EVENT_TTL):
    if isinstance(payload, (bytes, bytearray, str)):
        if len(payload) > MAX_PAYLOAD:
            return None
        try:
            obj = json.loads(payload, object_pairs_hook=_json_object)
        except (ValueError, UnicodeDecodeError, RecursionError):
            return None
    else:
        obj = payload
    if not isinstance(obj, dict) or obj.keys() != EVENT_KEYS:
        return None
    if obj["v"] != 1 or obj["src"] != "net":
        return None
    if not _is_int(obj["ts"], MIN_EPOCH, now) or now - obj["ts"] >= max_age:
        return None
    if not isinstance(obj["id"], str) or not ID_PATTERN.fullmatch(obj["id"]):
        return None
    if (obj["cat"] not in EVENT_CATEGORIES or obj["event"] not in EVENT_KINDS
            or not isinstance(obj["target"], str) or not re.fullmatch(r"[a-z0-9_.-]{1,24}", obj["target"])
            or not isinstance(obj["reason"], str) or not re.fullmatch(r"[a-z0-9_.-]{1,32}", obj["reason"])):
        return None
    encoded = json.dumps(obj, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(encoded) > MAX_PAYLOAD:
        return None
    return obj


def validate_notification(payload, now: int):
    if isinstance(payload, (bytes, bytearray, str)):
        if len(payload) > MAX_PAYLOAD:
            return None
        try:
            obj = json.loads(payload, object_pairs_hook=_json_object)
        except (ValueError, UnicodeDecodeError, RecursionError):
            return None
    else:
        obj = payload
    if not isinstance(obj, dict) or obj.keys() != NOTIFY_KEYS:
        return None
    if obj["v"] != 1 or type(obj["urgent"]) is not bool:
        return None
    ttl = obj["ttl"]
    if not _is_int(ttl, 5, 120) or not _is_int(obj["ts"], MIN_EPOCH, now) or now - obj["ts"] >= ttl:
        return None
    if not isinstance(obj["id"], str) or not ID_PATTERN.fullmatch(obj["id"]):
        return None
    for key, limit, empty_ok in (("title", 48, True), ("text", 180, False)):
        text = obj[key]
        if (not isinstance(text, str)
                or len(text.encode("utf-8")) > limit
                or (not empty_ok and not text.strip(" "))
                or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in text)):
            return None
    encoded = json.dumps(obj, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(encoded) > MAX_PAYLOAD:
        return None
    return obj


@dataclass(frozen=True)
class NetworkProbe:
    now: int
    gw_ok: bool | None
    inet_ok: bool | None
    dns_ok: bool | None
    ts_state: str
    ts_online: bool
    mqtt_ok: bool
    up_s: int | None
    load: float | None
    ram_pct: int | None
    ram_mb: int | None
    temp_c: int | None
    rx_bytes: int | None
    tx_bytes: int | None
    iface: str = "br-lan"
    svc_down: int = 0
    # Each router: (ok: bool | None, ms: int | None)
    routers: tuple[tuple[bool | None, int | None], ...] = ()


def _event_id(cat: str, target: str, kind: str, now: int) -> str:
    digest = hashlib.sha256(f"{cat}:{target}:{kind}:{now}".encode("utf-8")).hexdigest()[:14]
    return f"net-{cat[:3]}-{digest}"


class NetworkTracker:
    """Consecutive-failure, maintenance-window, and cooldown tracker."""

    def __init__(
        self,
        *,
        fail_threshold: int = 3,
        notify_cooldown_seconds: int = 900,
        tz_offset_s: int = 0,
        maint_start_min: int = 0,
        maint_end_min: int = 0,
        restart_hold_s: int = 1800,
        notify_categories: frozenset[str] | None = None,
    ):
        self.fail_threshold = max(1, int(fail_threshold))
        self.notify_cooldown_seconds = max(0, int(notify_cooldown_seconds))
        self.tz_offset_s = int(tz_offset_s)
        self.maint_start_min = int(maint_start_min)
        self.maint_end_min = int(maint_end_min)
        self.restart_hold_s = max(60, int(restart_hold_s))
        self.notify_categories = notify_categories if notify_categories is not None else EVENT_CATEGORIES

        self.initialized: bool = False
        self.fail_counts: dict[str, int] = {}
        self.link_states: dict[str, str] = {}
        self.prev_up_s: int | None = None
        self.restarted_until: int = 0
        self.prev_net_ts: int | None = None
        self.prev_rx_bytes: int | None = None
        self.prev_tx_bytes: int | None = None
        self.seen_ids: dict[str, int] = {}
        self.last_notify_ts: dict[str, int] = {}

    def _prune_seen(self, now: int):
        for eid in [k for k, exp in self.seen_ids.items() if exp <= now]:
            del self.seen_ids[eid]

    def _admit_id(self, ev_id: str, now: int) -> bool:
        self._prune_seen(now)
        if ev_id in self.seen_ids:
            return False
        while len(self.seen_ids) >= MAX_SEEN_IDS:
            oldest = min(self.seen_ids.items(), key=lambda kv: kv[1])[0]
            del self.seen_ids[oldest]
        self.seen_ids[ev_id] = now + DEDUP_TTL
        return True

    def _emit(
        self,
        events: list[dict],
        notifications: list[dict],
        now: int,
        cat: str,
        target: str,
        kind: str,
        reason: str,
        title: str,
        text: str,
        ttl: int = 25,
    ):
        ev_id = _event_id(cat, target, kind, now)
        if not self._admit_id(ev_id, now):
            return
        events.append({
            "v": 1, "ts": now, "id": ev_id, "src": "net",
            "cat": cat, "event": kind, "target": target, "reason": reason,
        })
        if cat not in self.notify_categories:
            return
        cd_key = f"{cat}:{target}"
        prev_ts = self.last_notify_ts.get(cd_key)
        if prev_ts is not None and now - prev_ts < self.notify_cooldown_seconds:
            return
        self.last_notify_ts[cd_key] = now
        notifications.append({
            "v": 1, "ts": now, "id": ev_id,
            "title": title[:48], "text": text[:180], "ttl": ttl,
            "urgent": False,
        })

    def _eval_link(
        self,
        key: str,
        ok: bool | None,
        maint: bool,
        now: int,
        cat: str,
        label: str,
        events: list[dict],
        notifications: list[dict],
    ) -> tuple[str, int]:
        prev = self.link_states.get(key, "unknown")
        if ok is None:
            self.link_states[key] = "unknown"
            return "unknown", self.fail_counts.get(key, 0)
        if ok:
            self.fail_counts[key] = 0
            if self.initialized and prev == "down":
                self._emit(events, notifications, now, cat, key, "recovered", "probe_ok",
                           f"{label} recovered", f"{label} is reachable again.")
            self.link_states[key] = "ok"
            return "ok", 0
        if maint:
            self.link_states[key] = "maint"
            return "maint", self.fail_counts.get(key, 0)
        fails = self.fail_counts.get(key, 0) + 1
        self.fail_counts[key] = fails
        if fails >= self.fail_threshold:
            if self.initialized and prev != "down":
                self._emit(events, notifications, now, cat, key, "down", "consecutive_failures",
                           f"{label} unreachable", f"{label} failed {fails} consecutive checks.")
            self.link_states[key] = "down"
            return "down", fails
        # Keep prior state (or "ok") until consecutive threshold is reached
        next_state = prev if prev in ("ok", "down") else "ok"
        self.link_states[key] = next_state
        return next_state, fails

    def evaluate(self, probe: NetworkProbe) -> tuple[dict, dict | None, list[dict], list[dict]]:
        now = int(probe.now)
        maint = in_maintenance_window(
            now,
            tz_offset_s=self.tz_offset_s,
            start_min=self.maint_start_min,
            end_min=self.maint_end_min,
        )
        events: list[dict] = []
        notifications: list[dict] = []

        # Restart detection (both mid-run uptime drop & fresh boot outside maintenance)
        if probe.up_s is not None:
            boot_ts = now - probe.up_s
            boot_in_maint = in_maintenance_window(
                boot_ts,
                tz_offset_s=self.tz_offset_s,
                start_min=self.maint_start_min,
                end_min=self.maint_end_min,
            )
            mid_run_drop = self.initialized and self.prev_up_s is not None and probe.up_s < self.prev_up_s
            fresh_unexpected_boot = (not self.initialized) and probe.up_s < 300 and not boot_in_maint
            if (mid_run_drop and not maint and not boot_in_maint) or fresh_unexpected_boot:
                self.restarted_until = now + self.restart_hold_s
                self._emit(
                    events, notifications, now, "restart", "host", "restarted", "uptime_reset",
                    "Collector host restarted", "Unexpected collector host restart outside maintenance.",
                )
            self.prev_up_s = probe.up_s
        restarted = now < self.restarted_until

        # Throughput delta calculation
        rx_kbs = None
        tx_kbs = None
        if (probe.rx_bytes is not None and probe.tx_bytes is not None
                and self.prev_net_ts is not None and now > self.prev_net_ts
                and self.prev_rx_bytes is not None and self.prev_tx_bytes is not None
                and probe.rx_bytes >= self.prev_rx_bytes and probe.tx_bytes >= self.prev_tx_bytes):
            dt = float(now - self.prev_net_ts)
            rx_kbs = round((probe.rx_bytes - self.prev_rx_bytes) / 1024.0 / dt, 1)
            tx_kbs = round((probe.tx_bytes - self.prev_tx_bytes) / 1024.0 / dt, 1)
        if probe.rx_bytes is not None and probe.tx_bytes is not None:
            self.prev_net_ts = now
            self.prev_rx_bytes = probe.rx_bytes
            self.prev_tx_bytes = probe.tx_bytes

        # Links
        gw_st, _ = self._eval_link("gw", probe.gw_ok, maint, now, "internet", "Gateway", events, notifications)
        inet_st, _ = self._eval_link("inet", probe.inet_ok, maint, now, "internet", "Internet", events, notifications)
        dns_st, _ = self._eval_link("dns", probe.dns_ok, maint, now, "dns", "DNS", events, notifications)

        # Tailscale state transition (ignoring startup baseline)
        prev_ts_on = self.link_states.get("ts_on")
        cur_ts_on = "ok" if probe.ts_online else ("down" if probe.ts_state in ("stopped", "needs_login") else "unknown")
        if self.initialized and prev_ts_on == "ok" and cur_ts_on == "down":
            self._emit(events, notifications, now, "tailscale", "tailscale", "down", probe.ts_state,
                       "Tailscale offline", f"Collector Tailscale is {probe.ts_state}.")
        elif self.initialized and prev_ts_on == "down" and cur_ts_on == "ok":
            self._emit(events, notifications, now, "tailscale", "tailscale", "recovered", "running",
                       "Tailscale online", "Collector Tailscale connection restored.")
        self.link_states["ts_on"] = cur_ts_on

        # Services degradation transition
        prev_svc_down = int(self.link_states.get("svc_down", "0"))
        if self.initialized and probe.svc_down > 0 and prev_svc_down == 0:
            self._emit(events, notifications, now, "services", "host", "degraded", "service_missing",
                       "Router service down", f"{probe.svc_down} collector service(s) inactive.")
        elif self.initialized and probe.svc_down == 0 and prev_svc_down > 0:
            self._emit(events, notifications, now, "services", "host", "recovered", "all_running",
                       "Router services ok", "All monitored collector services are active.")
        self.link_states["svc_down"] = str(probe.svc_down)

        # Routers R1..R4
        r_count = min(4, len(probe.routers))
        r_states: list[str] = ["unknown"] * 4
        r_ms: list[int | None] = [None] * 4
        r_fails: list[int] = [0] * 4
        online = 0
        any_down = False
        any_unknown = False
        for idx in range(r_count):
            ok, ms = probe.routers[idx]
            st, fl = self._eval_link(
                f"r{idx + 1}", ok, maint, now, "routers", f"Router {idx + 1}", events, notifications,
            )
            r_states[idx] = st
            r_ms[idx] = ms if st == "ok" else None
            r_fails[idx] = fl
            if st == "ok":
                online += 1
            elif st == "down":
                any_down = True
            elif st == "unknown":
                any_unknown = True

        self.initialized = True

        net_err = None
        if any(s == "down" for s in (gw_st, inet_st, dns_st)) or probe.svc_down > 0:
            net_err = "partial"
        elif all(s == "unknown" for s in (gw_st, inet_st, dns_st)):
            net_err = "unavailable"

        routers_err = "partial" if any_down else ("unavailable" if any_unknown and online == 0 else None)

        network_msg = {
            "v": 1,
            "ts": now,
            "ttl": STATUS_TTL,
            "src": "net",
            "gw": gw_st,
            "inet": inet_st,
            "dns": dns_st,
            "ts_state": probe.ts_state if probe.ts_state in TS_STATES else "unknown",
            "ts_online": bool(probe.ts_online),
            "mqtt": "ok" if probe.mqtt_ok else "degraded",
            "up_s": probe.up_s,
            "load": round(probe.load, 2) if probe.load is not None else None,
            "ram_pct": probe.ram_pct,
            "ram_mb": probe.ram_mb,
            "temp_c": probe.temp_c,
            "rx_kbs": rx_kbs,
            "tx_kbs": tx_kbs,
            "iface": probe.iface,
            "maint": maint,
            "restarted": restarted,
            "svc_down": int(probe.svc_down),
            "err": net_err,
        }
        routers_msg = {
            "v": 1,
            "ts": now,
            "ttl": STATUS_TTL,
            "src": "routers",
            "online": online,
            "total": r_count,
            "r1": r_states[0], "r2": r_states[1], "r3": r_states[2], "r4": r_states[3],
            "r1_ms": r_ms[0], "r2_ms": r_ms[1], "r3_ms": r_ms[2], "r4_ms": r_ms[3],
            "r1_f": r_fails[0], "r2_f": r_fails[1], "r3_f": r_fails[2], "r4_f": r_fails[3],
            "maint": maint,
            "err": routers_err,
        }
        return network_msg, routers_msg if r_count else None, events, notifications


def publish_messages(broker: str, username: str, password: str,
                     network_msg: dict, routers_msg: dict,
                     events: list[dict], notifications: list[dict], *, clock=time.time, port=1883,
                     topics=(NETWORK_TOPIC, ROUTERS_TOPIC, EVENT_TOPIC, NOTIFY_TOPIC)):
    now = int(clock())
    packets: list[tuple[str, str, bool, int]] = []
    if validate_network_status(network_msg, now) is None:
        raise ValueError("invalid network status payload")
    packets.append((topics[0], json.dumps(network_msg, separators=(",", ":"), allow_nan=False), True, STATUS_TTL))
    if routers_msg is not None:
        if validate_routers_status(routers_msg, now) is None:
            raise ValueError("invalid routers status payload")
        packets.append((topics[1], json.dumps(routers_msg, separators=(",", ":"), allow_nan=False), True, STATUS_TTL))
    for ev in events:
        if validate_event(ev, now) is None:
            raise ValueError("invalid network event payload")
        packets.append((topics[2], json.dumps(ev, separators=(",", ":"), allow_nan=False), False, EVENT_TTL))
    for note in notifications:
        if validate_notification(note, now) is None:
            raise ValueError("invalid network notification payload")
        packets.append((topics[3], json.dumps(note, separators=(",", ":"), allow_nan=False), False, int(note["ttl"])))

    client = mqtt.Client(protocol=mqtt.MQTTv5, reconnect_on_failure=False)
    client.username_pw_set(username, password)
    ready = threading.Event()
    accepted = False

    def on_connect(_client, _userdata, _flags, reason, _properties):
        nonlocal accepted
        accepted = getattr(reason, "value", reason) == 0
        ready.set()

    client.on_connect = on_connect
    client.connect(broker, port, 15)
    client.loop_start()
    published = 0
    try:
        if not ready.wait(6) or not accepted:
            raise OSError("broker authentication unavailable")
        for topic, body, retain, expiry in packets:
            if len(body.encode("utf-8")) > MAX_PAYLOAD:
                raise ValueError("MQTT payload exceeds broker limit")
            props = Properties(PacketTypes.PUBLISH)
            props.MessageExpiryInterval = expiry
            sent = client.publish(topic, body, qos=1, retain=retain, properties=props)
            if sent.rc != mqtt.MQTT_ERR_SUCCESS:
                raise OSError("broker publish failed")
            sent.wait_for_publish(5)
            if not sent.is_published():
                raise OSError("broker acknowledgement timed out")
            published += 1
    finally:
        client.disconnect()
        client.loop_stop()
    return published


@dataclass(frozen=True)
class Target:
    label: str
    address: str
    port: int

    @classmethod
    def parse(cls, value):
        target = cls(**value)
        if type(target.label) is not str or not re.fullmatch(r"[A-Za-z0-9 _.-]{1,24}", target.label):
            raise ValueError("invalid target label")
        address = ipaddress.IPv4Address(target.address)
        if address.is_unspecified or address.is_multicast or not _is_int(target.port, 1, 65535):
            raise ValueError("invalid target endpoint")
        return target


def read_config(path):
    local = path.resolve()
    if Path(__file__).resolve().parents[1] in local.parents:
        raise ValueError("configuration must be outside the repository")
    with local.open("rb") as file:
        payload = file.read(8193)
    if len(payload) > 8192:
        raise ValueError("configuration exceeds limit")
    config = collector_config(json.loads(payload), "network")
    if type(config) is not dict or type(config.get("enabled", False)) is not bool:
        raise ValueError("invalid network configuration")
    if not config.get("enabled", False):
        return None
    inventory = config.get("targets", [])
    if type(inventory) is not list or len(inventory) > 4:
        raise ValueError("router inventory supports one to four configured targets")
    targets = tuple(Target.parse(item) for item in inventory)
    if len({target.label.casefold() for target in targets}) != len(targets):
        raise ValueError("target labels must be distinct")
    probes = {name: Target.parse(value) for name, value in config.get("probes", {}).items()}
    if not probes.keys() <= {"gw", "inet", "dns"}:
        raise ValueError("unknown optional network probe")
    if not all(type(config.get(key)) is str and 0 < len(config[key]) <= 256
               for key in ("broker", "mqtt_username", "mqtt_password")):
        raise ValueError("invalid broker credentials")
    port = config.get("broker_port", 1883)
    poll = config.get("poll_seconds", 60)
    if not _is_int(port, 1, 65535) or not _is_int(poll, 20, 300):
        raise ValueError("invalid broker port or poll interval")
    keys = ("network_topic", "routers_topic", "event_topic", "notify_topic")
    defaults = (NETWORK_TOPIC, ROUTERS_TOPIC, EVENT_TOPIC, NOTIFY_TOPIC)
    topics = tuple(config.get(key, default) for key, default in zip(keys, defaults))
    if any(type(topic) is not str or not re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+){1,6}", topic)
           or len(topic) > 128 for topic in topics) or len(set(topics)) != 4:
        raise ValueError("invalid exact MQTT topics")
    return config, targets, probes, port, poll, topics


def poll_targets(targets, probes, now, *, connect=socket.create_connection, monotonic=time.monotonic):
    def sample(target):
        if target is None:
            return None, None
        before = monotonic()
        try:
            with connect((target.address, target.port), timeout=1):
                return True, max(0, min(10000, round((monotonic() - before) * 1000)))
        except OSError:
            return False, None

    links = [sample(probes.get(name))[0] for name in ("gw", "inet", "dns")]
    return NetworkProbe(now, *links, "unknown", False, True, None, None, None, None, None,
                        None, None, iface="local", routers=tuple(sample(target) for target in targets))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--config", type=Path)
    mode.add_argument("--fixture", type=Path)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if args.fixture:
        data = json.loads(args.fixture.read_text(encoding="utf-8"))
        now = int(data["now"])
        return 0 if (validate_network_status(data["network_status"], now) and
                     validate_routers_status(data["routers_status"], now)) else 1
    try:
        local = read_config(args.config)
    except (OSError, ValueError, TypeError, AttributeError):
        parser.error("invalid or unavailable private configuration")
    if local is None:
        return 0
    config, targets, probes, port, poll, topics = local
    tracker = NetworkTracker()
    try:
        while True:
            now = int(time.time())
            messages = tracker.evaluate(poll_targets(targets, probes, now))
            try:
                publish_messages(config["broker"], config["mqtt_username"], config["mqtt_password"],
                                 *messages, clock=lambda: now, port=port, topics=topics)
                ok = True
            except (OSError, ValueError, RuntimeError):
                ok = False
            if args.once:
                return 0 if ok else 1
            time.sleep(poll)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
