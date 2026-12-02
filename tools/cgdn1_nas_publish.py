"""Monitor NAS mount, disk identity, standby-safe SMART health, and capacity without waking sleeping HDDs."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import subprocess
import threading
import time

if __package__:
    from .cgdn1_infra_config import collector_config
else:
    from cgdn1_infra_config import collector_config

import paho.mqtt.client as mqtt
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties


STATUS_TOPIC = "home/infra/nas/status"
EVENT_TOPIC = "home/infra/nas/event"
NOTIFY_TOPIC = "cgdn1/notify/push"

STATUS_TTL = 180
EVENT_TTL = 300
DEDUP_TTL = 86400
MAX_PAYLOAD = 512
MIN_EPOCH = 1704067200
MAX_SEEN_IDS = 64

POWER_STATES = frozenset(("active", "standby", "unknown", "unavailable"))
SMART_STATES = frozenset(("passed", "failed", "unavailable", "unknown"))
EVENT_KINDS = frozenset((
    "unmounted", "disk_mismatch", "smart_failed", "capacity_warn", "capacity_crit", "recovered",
))
EVENT_REASONS = {
    "unmounted": "mount_missing",
    "disk_mismatch": "identity_mismatch",
    "smart_failed": "smart_error",
    "capacity_warn": "above_warn_threshold",
    "capacity_crit": "above_crit_threshold",
    "recovered": "ok",
}
ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
STATUS_KEYS = frozenset((
    "v", "ts", "src", "mounted", "disk_ok", "power", "smart",
    "used_pct", "avail_gb", "total_gb", "last_smart_ts", "last_cap_ts",
    "last_event", "last_event_ts",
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


def validate_status(payload, now, max_age=STATUS_TTL):
    """Validate a home/infra/nas/status payload against the V1 contract."""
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
    if type(obj["v"]) is not int or obj["v"] != 1 or obj["src"] != "nas":
        return None
    ts = obj["ts"]
    if not _is_int(ts, MIN_EPOCH, now) or now - ts >= max_age:
        return None
    if (type(obj["mounted"]) is not bool or type(obj["disk_ok"]) is not bool
            or obj["power"] not in POWER_STATES or obj["smart"] not in SMART_STATES):
        return None
    if not obj["mounted"] and obj["disk_ok"]:
        return None
    used_pct, avail_gb, total_gb = obj["used_pct"], obj["avail_gb"], obj["total_gb"]
    cap_fields = (used_pct, avail_gb, total_gb)
    if not obj["mounted"]:
        if any(x is not None for x in cap_fields) or obj["last_cap_ts"] is not None:
            return None
    elif any(x is not None for x in cap_fields):
        if (not _is_int(used_pct, 0, 100)
                or not _is_int(avail_gb, 0, 1_000_000)
                or not _is_int(total_gb, 1, 1_000_000)
                or avail_gb > total_gb
                or not _is_int(obj["last_cap_ts"], MIN_EPOCH, ts)):
            return None
    elif obj["last_cap_ts"] is not None:
        return None
    if obj["last_smart_ts"] is not None and not _is_int(obj["last_smart_ts"], MIN_EPOCH, ts):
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
    """Validate a home/infra/nas/event payload against the V1 contract."""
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
    if type(obj["v"]) is not int or obj["v"] != 1 or obj["src"] != "nas":
        return None
    if not _is_int(obj["ts"], MIN_EPOCH, now) or now - obj["ts"] >= max_age:
        return None
    if not isinstance(obj["id"], str) or not ID_PATTERN.fullmatch(obj["id"]):
        return None
    ev = obj["event"]
    if ev not in EVENT_KINDS or not _is_int(obj["count"], 1, 999) or obj["reason"] != EVENT_REASONS[ev]:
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
    mount_point: str = ""
    expected_vendor: str = ""
    expected_model: str = ""
    smart_type: str = "sat"
    mount_poll_seconds: int = 60
    cap_poll_seconds: int = 900
    smart_poll_seconds: int = 1800
    warn_pct: int = 85
    crit_pct: int = 95
    clear_pct: int = 80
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
        cfg = cls(**collector_config(json.loads(raw), "nas"))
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
        if not isinstance(cfg.mount_point, str) or not cfg.mount_point.startswith("/"):
            raise ValueError("invalid mount_point")
        if not isinstance(cfg.expected_vendor, str) or not cfg.expected_vendor.strip():
            raise ValueError("invalid expected_vendor")
        if not isinstance(cfg.expected_model, str) or not cfg.expected_model.strip():
            raise ValueError("invalid expected_model")
        if not isinstance(cfg.smart_type, str) or not re.fullmatch(r"[A-Za-z0-9,_-]{1,24}", cfg.smart_type):
            raise ValueError("invalid smart_type")
        if not _is_int(cfg.mount_poll_seconds, 15, 600):
            raise ValueError("mount_poll_seconds must be 15 to 600")
        if not _is_int(cfg.cap_poll_seconds, 300, 7200):
            raise ValueError("cap_poll_seconds must be 300 to 7200")
        if not _is_int(cfg.smart_poll_seconds, 300, 7200):
            raise ValueError("smart_poll_seconds must be 300 to 7200")
        if not (50 <= cfg.clear_pct < cfg.warn_pct < cfg.crit_pct <= 99):
            raise ValueError("invalid capacity thresholds")
        if not _is_int(cfg.notify_cooldown_seconds, 0, 86400):
            raise ValueError("notify_cooldown_seconds must be 0 to 86400")
        return cfg


def parse_proc_mounts_device(mounts_text: str, mount_point: str) -> str | None:
    """Return base block device name (e.g. 'sda') for mount_point, or None if unmounted."""
    for line in mounts_text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == mount_point:
            src = parts[0]
            m = re.fullmatch(r"/dev/(sd[a-z]+)[0-9]*", src)
            if m:
                return m.group(1)
            m_nvme = re.fullmatch(r"/dev/(nvme[0-9]+n[0-9]+)p[0-9]+", src)
            if m_nvme:
                return m_nvme.group(1)
            m_plain = re.fullmatch(r"/dev/([A-Za-z0-9_-]+)", src)
            return m_plain.group(1) if m_plain else None
    return None


def verify_disk_identity(
    disk_name: str | None,
    expected_vendor: str,
    expected_model: str,
    *,
    sysfs_root: Path = Path("/sys/block"),
) -> bool:
    """Verify sysfs vendor and model match the expected NAS enclosure."""
    if not disk_name or not re.fullmatch(r"[A-Za-z0-9_-]+", disk_name):
        return False
    dev_dir = sysfs_root / disk_name / "device"
    try:
        vendor = (dev_dir / "vendor").read_text(encoding="utf-8", errors="ignore").strip()
        model = (dev_dir / "model").read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return False
    return vendor == expected_vendor.strip() and model == expected_model.strip()


def parse_smartctl(returncode: int, output: str) -> tuple[str, str, str]:
    """Interpret `smartctl -n standby,3,5 -d <type> -H <device>` unambiguously.

    Returns (power, smart, detail). Never treats standby, unsupported power-mode detection,
    permission failure, or disconnected device as a SMART disk failure.
    """
    upper = output.upper()
    if returncode == 3 and ("STANDBY" in upper or "SLEEP" in upper):
        return "standby", "unknown", "standby"
    if returncode == 5 or "CHECK POWER MODE" in upper and ("FAILED" in upper or "UNSUPPORTED" in upper or "EXIT(5)" in upper):
        return "unknown", "unavailable", "power_mode_unsupported"
    if "PERMISSION DENIED" in upper or "EACCES" in upper:
        return "unknown", "unavailable", "permission_denied"
    if "NO SUCH FILE" in upper or "NO SUCH DEVICE" in upper or "ENODEV" in upper or "NOT FOUND" in upper:
        return "unavailable", "unavailable", "disconnected"
    if "UNKNOWN USB BRIDGE" in upper:
        return "unknown", "unavailable", "unsupported_bridge"
    if returncode == 0 and "PASSED" in upper:
        return "active", "passed", "ok"
    if "FAILED" in upper or (returncode not in (0, 2, 3, 5) and (returncode & 0x08) != 0):
        return "active", "failed", "smart_error"
    if returncode == 2:
        return "unavailable", "unavailable", "open_failed"
    return "unknown", "unavailable", "probe_error"


def parse_df_pk(output: str, mount_point: str) -> tuple[int, int, int] | None:
    """Parse POSIX `df -Pk <mount_point>` into (used_pct, avail_gb, total_gb) in GiB."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if len(lines) < 2:
        return None
    parts = lines[-1].split()
    if len(parts) < 6 or parts[5] != mount_point:
        return None
    try:
        total_kib = int(parts[1])
        avail_kib = int(parts[3])
        used_pct = int(parts[4].rstrip("%"))
    except ValueError:
        return None
    if total_kib <= 0 or avail_kib < 0 or not 0 <= used_pct <= 100:
        return None
    total_gb = max(1, min(1_000_000, total_kib // (1024 * 1024)))
    avail_gb = max(0, min(total_gb, avail_kib // (1024 * 1024)))
    return used_pct, avail_gb, total_gb


def _make_event_id(kind: str, bucket: str) -> str:
    digest = hashlib.sha256(f"{kind}:{bucket}".encode("utf-8")).hexdigest()[:16]
    return f"nas-{kind[:4]}-{digest}"


class NasTracker:
    """Standby-preserving RAM state machine for USB NAS monitoring."""

    def __init__(
        self,
        *,
        warn_pct: int = 85,
        crit_pct: int = 95,
        clear_pct: int = 80,
        notify_cooldown_seconds: int = 3600,
    ):
        self.warn_pct = warn_pct
        self.crit_pct = crit_pct
        self.clear_pct = clear_pct
        self.notify_cooldown_seconds = notify_cooldown_seconds
        self.smart: str = "unknown"
        self.last_smart_ts: int | None = None
        self.used_pct: int | None = None
        self.avail_gb: int | None = None
        self.total_gb: int | None = None
        self.last_cap_ts: int | None = None
        self.faulted: bool = False
        self.cap_level: int = 0  # 0=normal, 1=warn(>=85), 2=crit(>=95)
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
        bucket: str,
        title: str,
        text: str,
        *,
        ttl: int,
    ):
        ev_id = _make_event_id(kind, bucket)
        if not self._admit_event_id(ev_id, now):
            return
        events.append({
            "v": 1,
            "ts": now,
            "id": ev_id,
            "src": "nas",
            "event": kind,
            "count": 1,
            "reason": EVENT_REASONS[kind],
        })
        self.last_event = kind
        self.last_event_ts = now
        if self._can_notify(kind, now):
            notifications.append({
                "v": 1,
                "ts": now,
                "id": ev_id,
                "title": title,
                "text": text,
                "ttl": ttl,
                "urgent": False,  # Honor quiet hours and OLED protection policies.
            })

    def process_sample(
        self,
        *,
        mounted: bool,
        disk_ok: bool,
        power: str,
        smart_result: str,
        smart_ts: int | None = None,
        capacity: tuple[int, int, int] | None = None,
        cap_ts: int | None = None,
        now: int,
    ) -> tuple[dict, list[dict], list[dict]]:
        """Process one NAS poll and return (status_msg, events, notifications)."""
        now = int(now)
        if power not in POWER_STATES or smart_result not in SMART_STATES:
            raise ValueError("invalid probe state")
        if not mounted:
            disk_ok = False

        # Never overwrite actual SMART timestamps on standby; report unavailable explicitly.
        if power == "active" and smart_result in ("passed", "failed"):
            self.smart = smart_result
            self.last_smart_ts = int(smart_ts if smart_ts is not None else now)
        elif smart_result == "unavailable":
            self.smart = "unavailable"

        if not mounted:
            self.used_pct = None
            self.avail_gb = None
            self.total_gb = None
            self.last_cap_ts = None
        elif disk_ok and power == "active" and capacity is not None:
            self.used_pct, self.avail_gb, self.total_gb = capacity
            self.last_cap_ts = int(cap_ts if cap_ts is not None else now)

        events: list[dict] = []
        notifications: list[dict] = []
        bucket = str(now // DEDUP_TTL)

        if not mounted:
            self.faulted = True
            self._emit(
                events, notifications, now, "unmounted", f"unmounted:{bucket}",
                "NAS unmounted", "The configured NAS mount is unavailable.", ttl=45,
            )
        elif not disk_ok:
            self.faulted = True
            self._emit(
                events, notifications, now, "disk_mismatch", f"mismatch:{bucket}",
                "NAS disk mismatch", "Mounted storage did not match expected USB drive.", ttl=45,
            )
        elif self.smart == "failed":
            self.faulted = True
            self._emit(
                events, notifications, now, "smart_failed", f"smart:{bucket}",
                "NAS disk fault", "USB NAS drive reported a SMART health failure.", ttl=45,
            )
        else:
            if self.faulted and (self.smart in ("passed", "unavailable") or power == "standby"):
                self.faulted = False
                self._emit(
                    events, notifications, now, "recovered", f"rec:{now}",
                    "NAS recovered", "USB NAS mount and disk identity returned to normal.", ttl=20,
                )

            if self.used_pct is not None:
                if self.used_pct >= self.crit_pct and self.cap_level < 2:
                    self.cap_level = 2
                    self._emit(
                        events, notifications, now, "capacity_crit", f"crit:{self.used_pct}:{bucket}",
                        "NAS storage critical", f"USB NAS storage reached {self.used_pct}% capacity.", ttl=45,
                    )
                elif self.used_pct >= self.warn_pct and self.cap_level < 1:
                    self.cap_level = 1
                    self._emit(
                        events, notifications, now, "capacity_warn", f"warn:{self.used_pct}:{bucket}",
                        "NAS storage high", f"USB NAS storage reached {self.used_pct}% capacity.", ttl=30,
                    )
                elif self.used_pct < self.clear_pct and self.cap_level > 0:
                    self.cap_level = 0

        status_msg = {
            "v": 1,
            "ts": now,
            "src": "nas",
            "mounted": mounted,
            "disk_ok": disk_ok,
            "power": power,
            "smart": self.smart,
            "used_pct": self.used_pct,
            "avail_gb": self.avail_gb,
            "total_gb": self.total_gb,
            "last_smart_ts": self.last_smart_ts,
            "last_cap_ts": self.last_cap_ts,
            "last_event": self.last_event,
            "last_event_ts": self.last_event_ts if self.last_event is not None else None,
        }
        return status_msg, events, notifications


def probe_system(
    config: Config,
    *,
    runner=subprocess.run,
    mounts_reader=None,
    sysfs_root: Path = Path("/sys/block"),
    need_smart: bool = True,
    need_cap: bool = True,
    cached_power: str = "unknown",
    cached_smart: str = "unknown",
    now: int | None = None,
):
    """Read /proc/mounts, verify disk identity, optionally probe SMART, and call df ONLY when active."""
    ts = int(now if now is not None else time.time())
    mounts_text = mounts_reader() if mounts_reader else Path("/proc/mounts").read_text(encoding="utf-8")
    disk = parse_proc_mounts_device(mounts_text, config.mount_point)
    mounted = disk is not None
    disk_ok = verify_disk_identity(
        disk, config.expected_vendor, config.expected_model, sysfs_root=sysfs_root,
    ) if mounted else False

    power = cached_power if (mounted and disk_ok) else "unavailable"
    smart_res = cached_smart if (mounted and disk_ok) else "unknown"
    smart_ts = None

    if mounted and disk_ok and need_smart:
        sm = runner(
            ["smartctl", "-n", "standby,3,5", "-d", config.smart_type, "-H", f"/dev/{disk}"],
            capture_output=True, text=True, timeout=10,
        )
        power, smart_res, _ = parse_smartctl(sm.returncode, sm.stdout + "\n" + sm.stderr)
        if power == "active" and smart_res in ("passed", "failed"):
            smart_ts = ts

    capacity = None
    cap_ts = None
    if mounted and disk_ok and power == "active" and need_cap:
        df = runner(["df", "-Pk", config.mount_point], capture_output=True, text=True, timeout=10)
        if df.returncode == 0:
            capacity = parse_df_pk(df.stdout, config.mount_point)
            if capacity is not None:
                cap_ts = ts

    return mounted, disk_ok, power, smart_res, smart_ts, capacity, cap_ts


def publish_messages(config: Config, status_msg: dict, events: list[dict], notifications: list[dict], *, clock=time.time):
    """Publish NAS status, events, and quiet-hours-compliant CGDN1 notifications over MQTT v5."""
    now = int(clock())
    packets: list[tuple[str, str, bool, int]] = []
    if validate_status(status_msg, now) is None:
        raise ValueError("invalid NAS status payload")
    packets.append((config.status_topic, json.dumps(status_msg, separators=(",", ":"), allow_nan=False), True, STATUS_TTL))
    for ev in events:
        if validate_event(ev, now) is None:
            raise ValueError("invalid NAS event payload")
        packets.append((config.event_topic, json.dumps(ev, separators=(",", ":"), allow_nan=False), False, EVENT_TTL))
    for note in notifications:
        if validate_notification(note, now) is None:
            raise ValueError("invalid NAS notification payload")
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True, help="Private JSON config path outside Git")
    parser.add_argument("--once", action="store_true", help="Run one NAS check and publish cycle")
    args = parser.parse_args()
    try:
        cfg = Config.read(args.config)
    except (OSError, ValueError, TypeError):
        parser.error("invalid or unavailable private configuration")
    if not cfg.enabled:
        return 0
    tracker = NasTracker(
        warn_pct=cfg.warn_pct, crit_pct=cfg.crit_pct, clear_pct=cfg.clear_pct,
        notify_cooldown_seconds=cfg.notify_cooldown_seconds,
    )
    last_smart_probe = 0
    last_cap_probe = 0
    cached_power = "unknown"
    cached_smart = "unknown"
    try:
        while True:
            now = int(time.time())
            need_smart = (now - last_smart_probe) >= cfg.smart_poll_seconds
            need_cap = (now - last_cap_probe) >= cfg.cap_poll_seconds
            mounted, disk_ok, power, smart_res, smart_ts, capacity, cap_ts = probe_system(
                cfg, need_smart=need_smart, need_cap=need_cap,
                cached_power=cached_power, cached_smart=cached_smart, now=now,
            )
            if need_smart and mounted and disk_ok:
                last_smart_probe = now
            if power == "active" and capacity is not None:
                last_cap_probe = now
            cached_power, cached_smart = power, smart_res
            status_msg, events, notifications = tracker.process_sample(
                mounted=mounted, disk_ok=disk_ok, power=power, smart_result=smart_res,
                smart_ts=smart_ts, capacity=capacity, cap_ts=cap_ts, now=now,
            )
            publish_messages(cfg, status_msg, events, notifications, clock=lambda: now)
            if args.once:
                return 0 if mounted and disk_ok and smart_res != "failed" else 1
            time.sleep(cfg.mount_poll_seconds)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
