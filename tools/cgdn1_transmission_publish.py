"""Poll Transmission RPC safely and publish bounded V1 MQTT infrastructure topics."""
from __future__ import annotations

import argparse
import base64
from dataclasses import dataclass
import hashlib
from http.client import HTTPConnection, HTTPException
import ipaddress
import json
import math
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


STATUS_TOPIC = "home/infra/transmission/status"
EVENT_TOPIC = "home/infra/transmission/event"
NOTIFY_TOPIC = "cgdn1/notify/push"

STATUS_TTL = 180
EVENT_TTL = 300
DEDUP_TTL = 86400
MAX_PAYLOAD = 512
MIN_EPOCH = 1704067200
RPC_TIMEOUT = 5
RPC_RESPONSE_LIMIT = 262_144
MAX_TRACKED_TORRENTS = 256
MAX_SEEN_IDS = 64

RPC_FIELDS = (
    "id",
    "hashString",
    "status",
    "percentDone",
    "rateDownload",
    "rateUpload",
    "error",
    "leftUntilDone",
    "sizeWhenDone",
    "doneDate",
    "isFinished",
)
EVENT_KINDS = frozenset(("completed", "failed"))
FAIL_REASONS = frozenset(("local_error", "tracker_error"))
EVENT_REASONS = frozenset(("ok", *FAIL_REASONS))
STATUS_ERRORS = frozenset(("unavailable", "auth_failed"))
ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
STATUS_KEYS = frozenset((
    "v", "ts", "src", "avail", "err", "active", "queued",
    "down_bps", "up_bps", "progress", "failed", "last_event", "last_event_ts",
))


class AuthError(OSError):
    """Raised when Transmission RPC rejects credentials (401/403)."""
EVENT_KEYS = frozenset(("v", "ts", "id", "src", "event", "count", "reason"))
NOTIFY_KEYS = frozenset(("v", "ts", "id", "title", "text", "ttl", "urgent"))


def _json_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _is_int(value, low, high):
    return type(value) is int and low <= value <= high


def _is_number(value, low, high):
    return type(value) in (int, float) and math.isfinite(value) and low <= value <= high


def _clamp_int(value, low, high):
    if type(value) not in (int, float) or not math.isfinite(value):
        return low
    ival = int(value)
    if ival < low:
        return low
    if ival > high:
        return high
    return ival


def validate_status(payload, now, max_age=STATUS_TTL):
    """Validate a home/infra/transmission/status payload against the V1 contract."""
    if isinstance(payload, (bytes, bytearray, str)):
        if len(payload) > MAX_PAYLOAD:
            return None
        try:
            obj = json.loads(payload, object_pairs_hook=_json_object)
        except (ValueError, UnicodeDecodeError, RecursionError):
            return None
    else:
        obj = payload
    if not isinstance(obj, dict) or obj.keys() != STATUS_KEYS:
        return None
    if type(obj["v"]) is not int or obj["v"] != 1 or obj["src"] != "transmission":
        return None
    ts = obj["ts"]
    if not _is_int(ts, MIN_EPOCH, now) or now - ts >= max_age:
        return None
    avail = obj["avail"]
    if type(avail) is not bool:
        return None
    if avail:
        if obj["err"] is not None:
            return None
        if (not _is_int(obj["active"], 0, 999)
                or not _is_int(obj["queued"], 0, 999)
                or not _is_int(obj["down_bps"], 0, 1_000_000_000)
                or not _is_int(obj["up_bps"], 0, 1_000_000_000)
                or not _is_int(obj["failed"], 0, 999)):
            return None
        prog = obj["progress"]
        if obj["active"] + obj["queued"] == 0:
            if prog is not None:
                return None
        elif prog is not None and not _is_int(prog, 0, 100):
            return None
    else:
        if obj["err"] not in STATUS_ERRORS:
            return None
        if any(obj[k] is not None for k in ("active", "queued", "down_bps", "up_bps", "progress", "failed")):
            return None
    last_ev = obj["last_event"]
    last_ts = obj["last_event_ts"]
    if last_ev is None:
        if last_ts is not None:
            return None
    elif last_ev not in EVENT_KINDS or not _is_int(last_ts, MIN_EPOCH, ts):
        return None
    encoded = json.dumps(obj, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(encoded) > MAX_PAYLOAD:
        return None
    return obj


def validate_event(payload, now, max_age=EVENT_TTL):
    """Validate a home/infra/transmission/event payload against the V1 contract."""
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
    if type(obj["v"]) is not int or obj["v"] != 1 or obj["src"] != "transmission":
        return None
    if not _is_int(obj["ts"], MIN_EPOCH, now) or now - obj["ts"] >= max_age:
        return None
    if not isinstance(obj["id"], str) or not ID_PATTERN.fullmatch(obj["id"]):
        return None
    ev = obj["event"]
    reason = obj["reason"]
    if ev not in EVENT_KINDS or not _is_int(obj["count"], 1, 999):
        return None
    if ev == "completed" and reason != "ok":
        return None
    if ev == "failed" and reason not in FAIL_REASONS:
        return None
    encoded = json.dumps(obj, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(encoded) > MAX_PAYLOAD:
        return None
    return obj


def validate_notification(payload, now):
    """Validate a cgdn1/notify/push payload against the existing CGDN1 V1 contract."""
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
    if type(obj["v"]) is not int or obj["v"] != 1 or type(obj["urgent"]) is not bool:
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
class Config:
    rpc_host: str
    rpc_port: int
    rpc_path: str
    rpc_username: str
    rpc_password: str
    broker: str
    mqtt_username: str
    mqtt_password: str
    poll_seconds: int = 60
    notify_cooldown_seconds: int = 60
    enabled: bool = False
    broker_port: int = 1883
    status_topic: str = STATUS_TOPIC
    event_topic: str = EVENT_TOPIC
    notify_topic: str = NOTIFY_TOPIC

    @classmethod
    def read(cls, path: Path) -> Config:
        local = path.resolve()
        repo = Path(__file__).resolve().parents[1]
        if repo in local.parents:
            raise ValueError("configuration must be outside the repository")
        with local.open("rb") as file:
            raw = file.read(8193)
        if len(raw) > 8192:
            raise ValueError("private configuration is too large")
        cfg = cls(**collector_config(json.loads(raw), "transmission"))
        if type(cfg.enabled) is not bool:
            raise ValueError("enabled must be boolean")
        if not cfg.enabled:
            return cfg
        if not _is_int(cfg.broker_port, 1, 65535):
            raise ValueError("invalid broker port")
        topics = (cfg.status_topic, cfg.event_topic, cfg.notify_topic)
        if any(type(topic) is not str or not re.fullmatch(
                r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+){1,6}", topic) or len(topic) > 128 for topic in topics):
            raise ValueError("invalid exact topics")
        if len(set(topics)) != 3:
            raise ValueError("topics must be distinct")
        rpc_ip = ipaddress.IPv4Address(cfg.rpc_host)
        if not (rpc_ip.is_loopback or rpc_ip.is_private):
            raise ValueError("rpc_host must be loopback or private LAN IPv4")
        broker_ip = ipaddress.IPv4Address(cfg.broker)
        if not (broker_ip.is_loopback or broker_ip.is_private):
            raise ValueError("broker must be loopback or private LAN IPv4")
        if not _is_int(cfg.rpc_port, 1, 65535):
            raise ValueError("invalid rpc_port")
        if not isinstance(cfg.rpc_path, str) or not cfg.rpc_path.startswith("/") or len(cfg.rpc_path) > 64:
            raise ValueError("invalid rpc_path")
        if not all(isinstance(x, str) and x for x in (
                cfg.rpc_username, cfg.rpc_password, cfg.mqtt_username, cfg.mqtt_password)):
            raise ValueError("missing credentials")
        if cfg.rpc_password == cfg.mqtt_password:
            raise ValueError("use separate RPC and MQTT passwords")
        if not _is_int(cfg.poll_seconds, 15, 300):
            raise ValueError("poll_seconds must be 15 to 300")
        if not _is_int(cfg.notify_cooldown_seconds, 0, 3600):
            raise ValueError("notify_cooldown_seconds must be 0 to 3600")
        return cfg


def _torrent_key(item):
    raw_hash = item.get("hashString")
    if isinstance(raw_hash, str) and raw_hash:
        basis = raw_hash
    else:
        basis = f"id:{item.get('id', '')}"
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]


def _make_event_id(prefix, markers):
    digest = hashlib.sha256(",".join(sorted(markers)).encode("utf-8")).hexdigest()[:16]
    return f"{prefix}-{digest}"


class TransmissionTracker:
    """Bounded RAM state machine tracking Transmission status and completion/failure transitions."""

    def __init__(self, *, notify_cooldown_seconds: int = 60):
        self.notify_cooldown_seconds = notify_cooldown_seconds
        self.initialized = False
        self.torrents: dict[str, dict] = {}
        self.seen_ids: dict[str, int] = {}
        self.last_notify_ts: dict[str, int] = {}
        self.last_event: str | None = None
        self.last_event_ts: int | None = None

    def _prune_seen(self, now):
        expired = [eid for eid, exp in self.seen_ids.items() if exp <= now]
        for eid in expired:
            del self.seen_ids[eid]

    def _admit_event_id(self, event_id, now):
        self._prune_seen(now)
        if event_id in self.seen_ids:
            return False
        while len(self.seen_ids) >= MAX_SEEN_IDS:
            oldest = min(self.seen_ids.items(), key=lambda kv: kv[1])[0]
            del self.seen_ids[oldest]
        self.seen_ids[event_id] = now + DEDUP_TTL
        return True

    def _can_notify(self, kind, now):
        prev_ts = self.last_notify_ts.get(kind)
        if prev_ts is not None and now - prev_ts < self.notify_cooldown_seconds:
            return False
        self.last_notify_ts[kind] = now
        return True

    def unavailable_status(self, now, err="unavailable"):
        if err not in STATUS_ERRORS:
            raise ValueError("invalid unavailable error tag")
        now = int(now)
        msg = {
            "v": 1,
            "ts": now,
            "src": "transmission",
            "avail": False,
            "err": err,
            "active": None,
            "queued": None,
            "down_bps": None,
            "up_bps": None,
            "progress": None,
            "failed": None,
            "last_event": self.last_event,
            "last_event_ts": self.last_event_ts if self.last_event is not None else None,
        }
        return msg

    def process_rpc(self, response, now):
        """Process one Transmission torrent-get RPC response.

        Returns (status_msg, events_list, notifications_list).
        """
        now = int(now)
        if not isinstance(response, dict) or response.get("result") != "success":
            raise ValueError("Transmission RPC result was not success")
        args = response.get("arguments")
        if not isinstance(args, dict) or not isinstance(args.get("torrents"), list):
            raise ValueError("Transmission RPC missing torrents list")

        raw_torrents = args["torrents"]
        active = 0
        queued = 0
        failed = 0
        down_bps = 0
        up_bps = 0
        total_size = 0
        total_done = 0
        pct_sum = 0.0
        active_or_queued = 0

        next_torrents: dict[str, dict] = {}
        done_markers: list[str] = []
        fail_markers: list[str] = []
        fail_codes: set[int] = set()

        for item in raw_torrents:
            if not isinstance(item, dict):
                raise ValueError("invalid torrent entry")
            tid = _torrent_key(item)
            t_status = item.get("status")
            if type(t_status) is not int or not 0 <= t_status <= 6:
                raise ValueError("invalid torrent status")
            err = item.get("error", 0)
            if type(err) is not int or err < 0:
                err = 0
            rate_down = _clamp_int(item.get("rateDownload", 0), 0, 1_000_000_000)
            rate_up = _clamp_int(item.get("rateUpload", 0), 0, 1_000_000_000)
            size_when_done = _clamp_int(item.get("sizeWhenDone", 0), 0, 10_000_000_000_000)
            left_until_done = _clamp_int(item.get("leftUntilDone", 0), 0, 10_000_000_000_000)
            if size_when_done > 0 and left_until_done > size_when_done:
                left_until_done = size_when_done
            pct = item.get("percentDone", 0.0)
            pct = float(pct) if _is_number(pct, 0.0, 1.0) else 0.0
            done_date = _clamp_int(item.get("doneDate", 0), 0, 4_102_444_800)
            is_finished = bool(item.get("isFinished", False))

            down_bps = min(1_000_000_000, down_bps + rate_down)
            up_bps = min(1_000_000_000, up_bps + rate_up)

            if t_status == 4:
                active = min(999, active + 1)
            elif t_status == 3:
                queued = min(999, queued + 1)
            if t_status in (3, 4):
                active_or_queued += 1
                if size_when_done > 0:
                    total_size += size_when_done
                    total_done += size_when_done - left_until_done
                pct_sum += pct

            if err >= 2:
                failed = min(999, failed + 1)

            is_complete = left_until_done == 0 and (pct >= 1.0 or is_finished or t_status in (0, 5, 6))
            if self.initialized:
                prev = self.torrents.get(tid)
                if prev is not None:
                    was_incomplete = prev["left"] > 0 or prev["status"] in (3, 4)
                    if (was_incomplete and is_complete) or (done_date > 0 and done_date > prev["done_date"]):
                        done_markers.append(f"{tid}:{done_date}")
                if err >= 2 and (prev is None or prev["error"] < 2 or err != prev["error"]):
                    fail_markers.append(f"{tid}:{err}")
                    fail_codes.add(err)

            if len(next_torrents) < MAX_TRACKED_TORRENTS:
                next_torrents[tid] = {
                    "status": t_status,
                    "left": left_until_done,
                    "done_date": done_date,
                    "error": err,
                }

        self.torrents = next_torrents
        self.initialized = True

        if active_or_queued == 0:
            progress = None
        elif total_size > 0:
            progress = _clamp_int(math.floor((total_done / total_size) * 100.0), 0, 100)
        else:
            progress = _clamp_int(math.floor((pct_sum / active_or_queued) * 100.0), 0, 100)

        events: list[dict] = []
        notifications: list[dict] = []

        if done_markers:
            ev_id = _make_event_id("tx-done", done_markers)
            if self._admit_event_id(ev_id, now):
                count = min(999, len(done_markers))
                events.append({
                    "v": 1,
                    "ts": now,
                    "id": ev_id,
                    "src": "transmission",
                    "event": "completed",
                    "count": count,
                    "reason": "ok",
                })
                self.last_event = "completed"
                self.last_event_ts = now
                if self._can_notify("completed", now):
                    notifications.append({
                        "v": 1,
                        "ts": now,
                        "id": ev_id,
                        "title": "Download complete",
                        "text": f"Transmission finished {count} download(s).",
                        "ttl": 20,
                        "urgent": False,
                    })

        if fail_markers:
            ev_id = _make_event_id("tx-fail", fail_markers)
            if self._admit_event_id(ev_id, now):
                count = min(999, len(fail_markers))
                reason = "local_error" if 3 in fail_codes else "tracker_error"
                reason_label = "local error" if reason == "local_error" else "tracker error"
                events.append({
                    "v": 1,
                    "ts": now,
                    "id": ev_id,
                    "src": "transmission",
                    "event": "failed",
                    "count": count,
                    "reason": reason,
                })
                self.last_event = "failed"
                self.last_event_ts = now
                if self._can_notify("failed", now):
                    notifications.append({
                        "v": 1,
                        "ts": now,
                        "id": ev_id,
                        "title": "Download failed",
                        "text": f"Transmission reported {count} download error(s) ({reason_label}).",
                        "ttl": 30,
                        "urgent": False,
                    })

        status_msg = {
            "v": 1,
            "ts": now,
            "src": "transmission",
            "avail": True,
            "err": None,
            "active": active,
            "queued": queued,
            "down_bps": down_bps,
            "up_bps": up_bps,
            "progress": progress,
            "failed": failed,
            "last_event": self.last_event,
            "last_event_ts": self.last_event_ts if self.last_event is not None else None,
        }
        return status_msg, events, notifications


def _rpc_once(config: Config, session_id: str | None, *, connection_cls=HTTPConnection):
    token = base64.b64encode(f"{config.rpc_username}:{config.rpc_password}".encode("utf-8")).decode("ascii")
    headers = {
        "Authorization": f"Basic {token}",
        "Content-Type": "application/json",
    }
    if session_id:
        headers["X-Transmission-Session-Id"] = session_id
    body = json.dumps({
        "method": "torrent-get",
        "arguments": {"fields": list(RPC_FIELDS)},
    }, separators=(",", ":")).encode("utf-8")
    conn = connection_cls(config.rpc_host, config.rpc_port, timeout=RPC_TIMEOUT)
    try:
        conn.request("POST", config.rpc_path, body=body, headers=headers)
        resp = conn.getresponse()
        raw = resp.read(RPC_RESPONSE_LIMIT + 1)
        if len(raw) > RPC_RESPONSE_LIMIT:
            raise ValueError("Transmission RPC response exceeded size limit")
        return resp.status, resp.getheader("X-Transmission-Session-Id"), raw
    finally:
        conn.close()


def fetch_rpc(config: Config, session_id: str | None = None, *, connection_cls=HTTPConnection, pause=time.sleep):
    """Query Transmission torrent-get RPC with 409 session-ID handshake and bounded 1-retry."""
    current_sid = session_id
    for attempt in range(2):
        try:
            status, next_sid, raw = _rpc_once(config, current_sid, connection_cls=connection_cls)
            if status == 409 and next_sid:
                current_sid = next_sid
                status, _, raw = _rpc_once(config, current_sid, connection_cls=connection_cls)
            if status in (401, 403):
                raise AuthError(f"Transmission RPC auth HTTP {status}")
            if status != 200:
                raise OSError(f"Transmission RPC HTTP {status}")
            return json.loads(raw.decode("utf-8")), current_sid
        except AuthError:
            raise
        except (OSError, HTTPException, ValueError, UnicodeDecodeError):
            if attempt == 0:
                pause(2)
                continue
            raise


def publish_messages(config: Config, status_msg: dict, events: list[dict], notifications: list[dict], *, clock=time.time):
    """Publish status, non-retained events, and CGDN1 notifications over MQTT v5."""
    packets: list[tuple[str, str, bool, int]] = []
    now = int(clock())
    if validate_status(status_msg, now) is None:
        raise ValueError("invalid status payload")
    packets.append((config.status_topic, json.dumps(status_msg, separators=(",", ":"), allow_nan=False), True, STATUS_TTL))
    for event in events:
        if validate_event(event, now) is None:
            raise ValueError("invalid event payload")
        packets.append((config.event_topic, json.dumps(event, separators=(",", ":"), allow_nan=False), False, EVENT_TTL))
    for note in notifications:
        if validate_notification(note, now) is None:
            raise ValueError("invalid notification payload")
        packets.append((config.notify_topic, json.dumps(note, separators=(",", ":"), allow_nan=False), False, int(note["ttl"])))

    client = mqtt.Client(protocol=mqtt.MQTTv5, reconnect_on_failure=False)
    client.username_pw_set(config.mqtt_username, config.mqtt_password)
    ready = threading.Event()
    accepted = False

    def on_connect(_client, _userdata, _flags, reason, _properties):
        nonlocal accepted
        accepted = getattr(reason, "value", reason) == 0
        ready.set()

    client.on_connect = on_connect
    client.connect(config.broker, config.broker_port, 15)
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


def run_cycle(config: Config, tracker: TransmissionTracker, session_id: str | None = None, *, clock=time.time):
    now = int(clock())
    events: list[dict] = []
    notifications: list[dict] = []
    try:
        rpc_obj, session_id = fetch_rpc(config, session_id)
        status_msg, events, notifications = tracker.process_rpc(rpc_obj, now)
    except AuthError:
        status_msg = tracker.unavailable_status(now, err="auth_failed")
    except (OSError, HTTPException, ValueError, UnicodeDecodeError):
        status_msg = tracker.unavailable_status(now, err="unavailable")
    publish_messages(config, status_msg, events, notifications, clock=lambda: now)
    return status_msg, events, notifications, session_id


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True, help="Private JSON config path outside Git")
    parser.add_argument("--once", action="store_true", help="Run one poll and publish cycle")
    args = parser.parse_args()
    try:
        cfg = Config.read(args.config)
    except (OSError, ValueError, TypeError):
        parser.error("invalid or unavailable private configuration")
    if not cfg.enabled:
        return 0
    tracker = TransmissionTracker(notify_cooldown_seconds=cfg.notify_cooldown_seconds)
    session_id = None
    try:
        while True:
            try:
                status_msg, _, _, session_id = run_cycle(cfg, tracker, session_id)
                ok = bool(status_msg.get("avail"))
            except (OSError, ValueError, RuntimeError):
                ok = False
            if args.once:
                return 0 if ok else 1
            time.sleep(cfg.poll_seconds)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
