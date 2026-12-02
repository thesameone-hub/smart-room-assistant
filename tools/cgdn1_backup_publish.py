"""Monitor weekly router backup execution evidence and publish bounded V1 MQTT topics."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import ipaddress
import json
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


STATUS_TOPIC = "home/infra/backup/status"
EVENT_TOPIC = "home/infra/backup/event"
NOTIFY_TOPIC = "cgdn1/notify/push"

STATUS_TTL = 7200
EVENT_TTL = 300
DEDUP_TTL = 86400
MAX_PAYLOAD = 512
MIN_EPOCH = 1704067200
RUNNING_STALE_SECONDS = 1800
MAX_SEEN_IDS = 64

BACKUP_STATES = frozenset(("completed", "failed", "running", "overdue", "unknown"))
EVENT_KINDS = frozenset(("completed", "failed", "overdue", "recovered"))
EVENT_REASONS = frozenset(("ok", "router_failed", "mount_unavailable", "schedule_missed"))
ROUTERS_PATTERN = re.compile(r"^r[0-9]+:(ok|fail|skip|run)(?:,r[0-9]+:(ok|fail|skip|run))*$")
ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,32}$")

STATUS_KEYS = frozenset((
    "v", "ts", "src", "state", "last_attempt_ts", "last_success_ts",
    "duration_s", "next_ts", "r_ok", "r_total", "routers", "last_event", "last_event_ts",
))
EVENT_KEYS = frozenset(("v", "ts", "id", "src", "event", "count", "reason"))
NOTIFY_KEYS = frozenset(("v", "ts", "id", "title", "text", "ttl", "urgent"))


def _json_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _is_int(value, low, high):
    return type(value) is int and low <= value <= high


def prev_next_schedule(
    now: int,
    *,
    dow: int = 0,
    hour: int = 3,
    minute: int = 30,
    tz_offset_s: int = 19800,
) -> tuple[int, int]:
    """Compute (prev_slot_utc, next_slot_utc) for weekly schedule (dow 0=Sun..6=Sat)."""
    local_now = int(now) + int(tz_offset_s)
    day_num = local_now // 86400
    cur_dow = (day_num + 4) % 7  # 1970-01-01 was Thursday (4)
    days_back = (cur_dow - dow + 7) % 7
    cand_local = (day_num - days_back) * 86400 + hour * 3600 + minute * 60
    if cand_local > local_now:
        cand_local -= 604800
    prev_utc = cand_local - int(tz_offset_s)
    return prev_utc, prev_utc + 604800


def validate_status(payload, now, max_age=STATUS_TTL):
    """Validate a home/infra/backup/status payload against the V1 contract."""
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
    if type(obj["v"]) is not int or obj["v"] != 1 or obj["src"] != "backup":
        return None
    ts = obj["ts"]
    if not _is_int(ts, MIN_EPOCH, now) or now - ts >= max_age:
        return None
    state = obj["state"]
    if state not in BACKUP_STATES:
        return None
    if not _is_int(obj["next_ts"], ts, ts + 700_000):
        return None

    att, suc, dur = obj["last_attempt_ts"], obj["last_success_ts"], obj["duration_s"]
    if state == "unknown":
        if att is not None:
            return None
    elif not _is_int(att, MIN_EPOCH, ts):
        return None
    if suc is not None and not _is_int(suc, MIN_EPOCH, ts):
        return None
    if state in ("running", "unknown"):
        if dur is not None:
            return None
    elif dur is not None and not _is_int(dur, 0, 86400):
        return None

    r_ok, r_total, routers = obj["r_ok"], obj["r_total"], obj["routers"]
    if r_ok is None and r_total is None and routers is None:
        pass
    elif (not _is_int(r_ok, 0, 16) or not _is_int(r_total, 1, 16) or r_ok > r_total
          or not isinstance(routers, str) or len(routers) > 96 or not ROUTERS_PATTERN.fullmatch(routers)):
        return None

    last_ev, last_ts = obj["last_event"], obj["last_event_ts"]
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
    """Validate a home/infra/backup/event payload against the V1 contract."""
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
    if type(obj["v"]) is not int or obj["v"] != 1 or obj["src"] != "backup":
        return None
    if not _is_int(obj["ts"], MIN_EPOCH, now) or now - obj["ts"] >= max_age:
        return None
    if not isinstance(obj["id"], str) or not ID_PATTERN.fullmatch(obj["id"]):
        return None
    if obj["event"] not in EVENT_KINDS or not _is_int(obj["count"], 1, 16) or obj["reason"] not in EVENT_REASONS:
        return None
    encoded = json.dumps(obj, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(encoded) > MAX_PAYLOAD:
        return None
    return obj


def validate_notification(payload, now):
    """Validate a cgdn1/notify/push payload against the CGDN1 V1 contract."""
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
    broker: str
    mqtt_username: str
    mqtt_password: str
    run_marker_path: str = ""
    last_run_marker_path: str = ""
    schedule_dow: int | None = None
    schedule_hour: int | None = None
    schedule_minute: int | None = None
    tz_offset_s: int = 0
    grace_seconds: int = 7200
    poll_seconds: int = 3600
    notify_on_success: bool = False
    notify_cooldown_seconds: int = 3600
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
        cfg = cls(**collector_config(json.loads(raw), "backup"))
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
        ip = ipaddress.IPv4Address(cfg.broker)
        if not (ip.is_loopback or ip.is_private):
            raise ValueError("broker must be loopback or private LAN IPv4")
        if not all(isinstance(x, str) and x for x in (cfg.mqtt_username, cfg.mqtt_password)):
            raise ValueError("missing MQTT credentials")
        if not _is_int(cfg.schedule_dow, 0, 6) or not _is_int(cfg.schedule_hour, 0, 23) or not _is_int(cfg.schedule_minute, 0, 59):
            raise ValueError("configure an explicit backup schedule")
        if not all(type(marker) is str and Path(marker).is_absolute() for marker in
                   (cfg.run_marker_path, cfg.last_run_marker_path)):
            raise ValueError("configure absolute marker paths")
        if not _is_int(cfg.tz_offset_s, -50400, 50400):
            raise ValueError("invalid timezone offset")
        if not _is_int(cfg.grace_seconds, 600, 86400) or not _is_int(cfg.poll_seconds, 300, 7200):
            raise ValueError("invalid timing bounds")
        return cfg


def _make_event_id(kind: str, marker: str) -> str:
    digest = hashlib.sha256(f"{kind}:{marker}".encode("utf-8")).hexdigest()[:16]
    return f"bkp-{kind[:4]}-{digest}"


class BackupTracker:
    """State machine tracking actual backup execution evidence without scanning archives."""

    def __init__(self, *, notify_on_success: bool = False, notify_cooldown_seconds: int = 3600):
        self.notify_on_success = notify_on_success
        self.notify_cooldown_seconds = notify_cooldown_seconds
        self.faulted: bool = False
        self.last_event: str | None = None
        self.last_event_ts: int | None = None
        self.seen_ids: dict[str, int] = {}
        self.last_notify_ts: dict[str, int] = {}

    def _prune_seen(self, now: int):
        for eid in [k for k, exp in self.seen_ids.items() if exp <= now]:
            del self.seen_ids[eid]

    def _admit_event_id(self, event_id: str, now: int) -> bool:
        self._prune_seen(now)
        if event_id in self.seen_ids:
            return False
        while len(self.seen_ids) >= MAX_SEEN_IDS:
            oldest = min(self.seen_ids.items(), key=lambda kv: kv[1])[0]
            del self.seen_ids[oldest]
        self.seen_ids[event_id] = now + DEDUP_TTL
        return True

    def _can_notify(self, kind: str, now: int) -> bool:
        prev = self.last_notify_ts.get(kind)
        if prev is not None and now - prev < self.notify_cooldown_seconds:
            return False
        self.last_notify_ts[kind] = now
        return True

    def _emit(
        self,
        events: list[dict],
        notifications: list[dict],
        now: int,
        kind: str,
        marker: str,
        count: int,
        reason: str,
        *,
        title: str | None = None,
        text: str | None = None,
        ttl: int = 30,
    ):
        ev_id = _make_event_id(kind, marker)
        if not self._admit_event_id(ev_id, now):
            return
        events.append({
            "v": 1, "ts": now, "id": ev_id, "src": "backup",
            "event": kind, "count": count, "reason": reason,
        })
        self.last_event = kind
        self.last_event_ts = now
        if title and text and self._can_notify(kind, now):
            notifications.append({
                "v": 1, "ts": now, "id": ev_id,
                "title": title, "text": text, "ttl": ttl,
                "urgent": False,  # Honor night quiet hours (03:30 AM cron).
            })

    def evaluate(
        self,
        *,
        run_marker: dict | None,
        last_run: dict | None,
        now: int,
        dow: int = 0,
        hour: int = 3,
        minute: int = 30,
        tz_offset_s: int = 19800,
        grace_seconds: int = 7200,
    ) -> tuple[dict, list[dict], list[dict]]:
        """Evaluate execution markers + weekly schedule and return (status, events, notifications)."""
        now = int(now)
        prev_slot, next_slot = prev_next_schedule(
            now, dow=dow, hour=hour, minute=minute, tz_offset_s=tz_offset_s,
        )

        # Ignore stale running marker if process died without cleaning /tmp
        running = (
            isinstance(run_marker, dict)
            and run_marker.get("state") == "running"
            and _is_int(run_marker.get("started_ts"), MIN_EPOCH, now)
            and now - run_marker["started_ts"] < RUNNING_STALE_SECONDS
        )

        valid_last = (
            isinstance(last_run, dict)
            and last_run.get("state") in ("completed", "failed")
            and _is_int(last_run.get("started_ts"), MIN_EPOCH, now)
            and _is_int(last_run.get("finished_ts"), last_run["started_ts"], now)
            and _is_int(last_run.get("duration_s"), 0, 86400)
            and _is_int(last_run.get("r_ok"), 0, 16)
            and _is_int(last_run.get("r_total"), 1, 16)
            and last_run["r_ok"] <= last_run["r_total"]
            and isinstance(last_run.get("routers"), str)
            and bool(ROUTERS_PATTERN.fullmatch(last_run["routers"]))
        )

        last_attempt_ts = None
        last_success_ts = None
        duration_s = None
        r_ok = None
        r_total = None
        routers = None
        events: list[dict] = []
        notifications: list[dict] = []

        if valid_last:
            last_attempt_ts = last_run["started_ts"]
            suc = last_run.get("last_success_ts")
            if _is_int(suc, MIN_EPOCH, now):
                last_success_ts = suc
            elif last_run["state"] == "completed":
                last_success_ts = last_run["finished_ts"]
            r_ok = last_run["r_ok"]
            r_total = last_run["r_total"]
            routers = last_run["routers"]

        if running:
            state = "running"
            last_attempt_ts = run_marker["started_ts"]
            r_ok = run_marker.get("r_ok", r_ok)
            r_total = run_marker.get("r_total", r_total)
            routers = run_marker.get("routers", routers)
        elif not valid_last:
            state = "unknown"
        else:
            duration_s = last_run["duration_s"]
            if now > prev_slot + grace_seconds and last_attempt_ts < prev_slot:
                state = "overdue"
                self.faulted = True
                self._emit(
                    events, notifications, now, "overdue", f"overdue:{prev_slot}",
                    1, "schedule_missed",
                    title="Router backup overdue",
                    text="Weekly router backup missed its scheduled run.",
                    ttl=30,
                )
            elif last_run["state"] == "failed":
                state = "failed"
                self.faulted = True
                failed_cnt = max(1, r_total - r_ok)
                reason = last_run.get("reason")
                if reason not in EVENT_REASONS:
                    reason = "router_failed"
                self._emit(
                    events, notifications, now, "failed", f"fail:{last_attempt_ts}:{last_run['finished_ts']}",
                    failed_cnt, reason,
                    title="Router backup failed",
                    text=f"Weekly backup failed ({r_ok}/{r_total} routers ok).",
                    ttl=30,
                )
            else:
                state = "completed"
                if self.faulted:
                    self.faulted = False
                    self._emit(
                        events, notifications, now, "recovered", f"rec:{last_run['finished_ts']}",
                        r_total, "ok",
                        title="Router backup ok",
                        text=f"Weekly backup completed ({r_ok}/{r_total} routers).",
                        ttl=20,
                    )
                else:
                    self._emit(
                        events, notifications, now, "completed", f"ok:{last_run['finished_ts']}",
                        r_total, "ok",
                        title="Router backup ok" if self.notify_on_success else None,
                        text=f"Weekly backup completed ({r_ok}/{r_total} routers)." if self.notify_on_success else None,
                        ttl=20,
                    )

        status_msg = {
            "v": 1,
            "ts": now,
            "src": "backup",
            "state": state,
            "last_attempt_ts": last_attempt_ts,
            "last_success_ts": last_success_ts,
            "duration_s": duration_s,
            "next_ts": next_slot,
            "r_ok": r_ok,
            "r_total": r_total,
            "routers": routers,
            "last_event": self.last_event,
            "last_event_ts": self.last_event_ts if self.last_event is not None else None,
        }
        return status_msg, events, notifications


def publish_messages(config: Config, status_msg: dict, events: list[dict], notifications: list[dict], *, clock=time.time):
    now = int(clock())
    packets: list[tuple[str, str, bool, int]] = []
    if validate_status(status_msg, now) is None:
        raise ValueError("invalid backup status payload")
    packets.append((config.status_topic, json.dumps(status_msg, separators=(",", ":"), allow_nan=False), True, STATUS_TTL))
    for ev in events:
        if validate_event(ev, now) is None:
            raise ValueError("invalid backup event payload")
        packets.append((config.event_topic, json.dumps(ev, separators=(",", ":"), allow_nan=False), False, EVENT_TTL))
    for note in notifications:
        if validate_notification(note, now) is None:
            raise ValueError("invalid backup notification payload")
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


def _read_optional_json(path_str: str):
    path = Path(path_str)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    try:
        cfg = Config.read(args.config)
    except (OSError, ValueError, TypeError):
        parser.error("invalid or unavailable private configuration")
    if not cfg.enabled:
        return 0
    tracker = BackupTracker(
        notify_on_success=cfg.notify_on_success,
        notify_cooldown_seconds=cfg.notify_cooldown_seconds,
    )
    try:
        while True:
            now = int(time.time())
            status_msg, events, notifications = tracker.evaluate(
                run_marker=_read_optional_json(cfg.run_marker_path),
                last_run=_read_optional_json(cfg.last_run_marker_path),
                now=now,
                dow=cfg.schedule_dow,
                hour=cfg.schedule_hour,
                minute=cfg.schedule_minute,
                tz_offset_s=cfg.tz_offset_s,
                grace_seconds=cfg.grace_seconds,
            )
            publish_messages(cfg, status_msg, events, notifications, clock=lambda: now)
            if args.once:
                return 0
            time.sleep(cfg.poll_seconds)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
