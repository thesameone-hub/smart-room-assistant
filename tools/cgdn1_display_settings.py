"""Capture and explicitly restore supported CGDN1 display settings over secure native API."""
import argparse
import asyncio
import binascii
from http.client import HTTPConnection, HTTPException, HTTPSConnection
import json
import os
from pathlib import Path
import re
import ssl
import sys
import struct
import time
from urllib.parse import urlsplit

from aioesphomeapi import APIClient, APIConnectionError
from aioesphomeapi.model import NumberInfo, SelectInfo, SwitchInfo, TextSensorInfo


REPO = Path(__file__).resolve().parents[1]
# Apply protection before timing overrides, and the preset after the desired home.
SETTINGS = (
    ("OLED protection", SelectInfo),
    ("Default home page", SelectInfo),
    ("Visible OLED pages", SelectInfo),
    ("Clock time format", SelectInfo),
    ("Display brightness", NumberInfo),
    ("OLED shift interval", NumberInfo),
    ("OLED dimmed brightness", NumberInfo),
    ("OLED dim after", NumberInfo),
    ("OLED sleep after", NumberInfo),
    ("Auto-return to home page", NumberInfo),
    ("OLED rotation interval", NumberInfo),
    ("OLED auto-rotate", SwitchInfo),
)
LEGACY_VERSIONS = {"0.3.0", "0.3.3"}
PROJECT = "cgdn1.assistant"
V51_VERSION = "0.5.1"
V52_VERSION = "0.5.2"
V53_VERSION = "0.5.3"
V60_VERSION = "0.6.0"
V5_VERSION = "0.5.0"
V4_VERSION = "0.4.0"
SMART_VERSION = "0.3.7"
PAGE_CLOCK_VERSION = "0.3.5"
BLOB = "OLED preference snapshot"
SMART_STATE = "OLED smart page state"
PAGE_STATE = "OLED Page Manager state"
CLOCK_STYLES = ("Weather", "Classic", "Minimal", "Air quality")
PAGE_FIELDS = ("order", "visible", "rotate", "home", "return_minutes")
CLOCK_FIELDS = ("style", "fields", "row", "battery")
PAGE_CLOCK_ENTITIES = SETTINGS + (("Clock style", SelectInfo), (PAGE_STATE, TextSensorInfo))
SMART_ENTITIES = (
    ("OLED protection", SelectInfo),
    ("Display brightness", NumberInfo),
    ("OLED dim after", NumberInfo),
    ("OLED sleep after", NumberInfo),
    (BLOB, TextSensorInfo),
    (SMART_STATE, TextSensorInfo),
)


def private_path(path):
    path = path.expanduser().resolve()
    if path == REPO or REPO in path.parents:
        raise ValueError("use a private path outside the repository")
    return path


def read_json(path, limit=16384):
    if path.stat().st_size > limit:
        raise ValueError("private file exceeds the supported size")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def valid(info, value):
    if isinstance(info, TextSensorInfo):
        return type(value) is str and 0 < len(value) <= 192
    if isinstance(info, SelectInfo):
        return type(value) is str and value in info.options
    if isinstance(info, NumberInfo):
        return type(value) in (int, float) and info.min_value <= value <= info.max_value
    return isinstance(info, SwitchInfo) and type(value) is bool


def validate_blob(value):
    if type(value) is not str or not re.fullmatch(r"(?:[0-9a-f]{32}|[0-9a-f]{122}|[0-9a-f]{124}|[0-9a-f]{140}|[0-9a-f]{160}|[0-9a-f]{166}|[0-9a-f]{170})", value):
        raise ValueError("invalid preference snapshot length")
    blob = bytes.fromhex(value)
    if blob[:3] == b"IU\x01" and len(blob) == 16:
        return value
    if (blob[:3], len(blob)) not in ((b"IU\x02", 16), (b"IU\x03", 61), (b"IU\x04", 62), (b"IU\x05", 70), (b"IU\x06", 80), (b"IU\x07", 83), (b"IU\x08", 85)):
        raise ValueError("unsupported preference snapshot version")
    if binascii.crc_hqx(blob[:-2], 0xFFFF) != int.from_bytes(blob[-2:], "little"):
        raise ValueError("invalid preference snapshot checksum")
    if len(blob) in (83, 85):
        flags, dim, sleep = blob[78:81] if len(blob) == 83 else blob[79:82]
        if flags > 7 or (dim > 30 and dim != 255) or (sleep > 60 and sleep != 255):
            raise ValueError("invalid regional link flags or OLED timers")
    if len(blob) == 85:
        order = int.from_bytes(blob[3:15], "little")
        pages = [(order >> (i * 5)) & 31 for i in range(18)]
        visible = int.from_bytes(blob[15:18], "little")
        rotation = int.from_bytes(blob[18:21], "little")
        home = (int.from_bytes(blob[21:27], "little") >> 13) & 31
        if (order >> 90 or sorted(pages) != list(range(18)) or pages[-1] != 8 or visible >> 18
                or not visible & (1 << 8) or rotation & ~visible or not visible & (1 << home)
                or blob[82] > 4 or blob[78] >> 6 or (blob[78] >> 3) & 7 > 4):
            raise ValueError("invalid V0.6 page layout")
    return value


def _lehmer_rank(order):
    rank = 0
    n = len(order)
    for i in range(n):
        smaller = sum(1 for j in range(i + 1, n) if order[j] < order[i])
        rank = rank * (n - i) + smaller
    return rank


def _project_v4_to_v3_or_v2(raw: bytes, target: str) -> bytes:
    # raw is 62B IU\x04: 3B hdr + 7B nibbles + 2B vis + 2B rot + 6B packed + 40B ext + 2B crc
    base = raw[3:20]
    order14 = [(base[i // 2] >> ((i & 1) * 4)) & 0x0F for i in range(14)]
    vis14 = int.from_bytes(base[7:9], "little")
    rot14 = int.from_bytes(base[9:11], "little")
    packed = int.from_bytes(base[11:17], "little")
    clk24 = packed & 1
    shift = (packed >> 1) & 63
    dim = (packed >> 7) & 63
    home = (packed >> 13) & 15
    ret_min = (packed >> 17) & 15
    auto_rot = (packed >> 21) & 1
    rot_s = (packed >> 22) & 511
    style = (packed >> 31) & 3
    fields = (packed >> 33) & 31
    row = (packed >> 38) & 3
    batt = (packed >> 40) & 3

    order10 = [p for p in order14 if p < 10]
    vis10 = (vis14 & 0x03FF) | 0x0100
    rot10 = (rot14 & vis10) & 0x03FF
    if home >= 10 or not (vis10 & (1 << home)):
        home = 0 if (vis10 & 1) else 8

    v2 = bytearray(16)
    v2[:3] = b"IU\x02"
    bits = (
        (clk24)
        | (shift << 1)
        | (dim << 7)
        | (home << 13)
        | (ret_min << 17)
        | (auto_rot << 21)
        | (rot_s << 22)
        | (vis10 << 31)
        | (_lehmer_rank(order10) << 41)
        | (rot10 << 63)
        | (style << 73)
        | (fields << 75)
        | (row << 80)
        | (batt << 82)
    )
    v2[3:14] = bits.to_bytes(11, "little")
    crc2 = binascii.crc_hqx(bytes(v2[:14]), 0xFFFF)
    v2[14:16] = crc2.to_bytes(2, "little")
    if target != SMART_VERSION:
        return bytes(v2)

    ext = bytearray(raw[20:60])
    ext[0] &= 0x3F
    ext[2] &= 0x0F
    ext[3] &= 0x0F
    if ext == bytearray(40):
        return bytes(v2)
    v3 = bytearray(61)
    v3[:3] = b"IU\x03"
    v3[3:19] = v2
    v3[19:59] = ext
    crc3 = binascii.crc_hqx(bytes(v3[:59]), 0xFFFF)
    v3[59:61] = crc3.to_bytes(2, "little")
    return bytes(v3)


def _project_v5_to_v4(raw: bytes) -> bytes:
    # raw is 70B IU\x05: 3B hdr + 11B 5-bit order + 3B vis + 3B rot + 6B packed + 42B ext + 2B crc
    base = raw[3:26]
    order17 = []
    for i in range(17):
        bp = i * 5
        w = base[bp // 8] | ((base[bp // 8 + 1] << 8) if (bp // 8 + 1) < 11 else 0)
        order17.append((w >> (bp % 8)) & 0x1F)
    vis17 = int.from_bytes(base[11:14], "little")
    rot17 = int.from_bytes(base[14:17], "little")
    packed = int.from_bytes(base[17:23], "little")
    clk24 = packed & 1
    shift = (packed >> 1) & 63
    dim = (packed >> 7) & 63
    home = (packed >> 13) & 31
    ret_min = (packed >> 18) & 15
    auto_rot = (packed >> 22) & 1
    rot_s = (packed >> 23) & 511
    style = (packed >> 32) & 3
    fields = (packed >> 34) & 31
    row = (packed >> 39) & 3
    batt = (packed >> 41) & 3

    order14 = [p for p in order17 if p < 14]
    vis14 = (vis17 & 0x3FFF) | 0x0100
    rot14 = (rot17 & vis14) & 0x3FFF
    if home >= 14 or not (vis14 & (1 << home)):
        home = 0 if (vis14 & 1) else 8

    v4 = bytearray(62)
    v4[:3] = b"IU\x04"
    for i, pg in enumerate(order14):
        v4[3 + i // 2] |= (pg & 0x0F) << ((i & 1) * 4)
    v4[10:12] = vis14.to_bytes(2, "little")
    v4[12:14] = rot14.to_bytes(2, "little")
    p4 = (
        clk24
        | (shift << 1)
        | (dim << 7)
        | (home << 13)
        | (ret_min << 17)
        | (auto_rot << 21)
        | (rot_s << 22)
        | (style << 31)
        | (fields << 33)
        | (row << 38)
        | (batt << 40)
    )
    v4[14:20] = p4.to_bytes(6, "little")
    v4[20:60] = raw[26:66]
    v4[60:62] = binascii.crc_hqx(bytes(v4[:60]), 0xFFFF).to_bytes(2, "little")
    return bytes(v4)


def _project_v6_to_v5(raw: bytes) -> bytes:
    # raw is 80B IU\x06: 3B hdr + 23B V5 base + 42B V5 ext + 10B appearance + 2B crc
    v5 = bytearray(70)
    v5[:3] = b"IU\x05"
    v5[3:68] = raw[3:68]
    v5[68:70] = binascii.crc_hqx(bytes(v5[:68]), 0xFFFF).to_bytes(2, "little")
    return bytes(v5)


def _project_v8_to_v7(raw: bytes) -> bytes:
    order = int.from_bytes(raw[3:15], "little")
    pages = [(order >> (i * 5)) & 31 for i in range(18)]
    pages.remove(17)
    perm = sum(page << (i * 5) for i, page in enumerate(pages)).to_bytes(11, "little")
    visible = int.from_bytes(raw[15:18], "little") & 0x1FFFF
    rotation = int.from_bytes(raw[18:21], "little") & 0x1FFFF
    options = int.from_bytes(raw[21:27], "little")
    if (options >> 13) & 31 == 17:
        fallback = 0 if visible & 1 else 8
        options = (options & ~(31 << 13)) | (fallback << 13)
    appearance = bytearray(raw[69:79])
    appearance[-1] &= 7
    payload = (b"IU\x07" + perm + visible.to_bytes(3, "little") + rotation.to_bytes(3, "little") +
               options.to_bytes(6, "little") + raw[27:69] + appearance + raw[79:82])
    return payload + binascii.crc_hqx(payload, 0xFFFF).to_bytes(2, "little")


def rollback_projection(blob, target):
    """Project the candidate's snapshot into the requested legacy reader's format."""
    if target not in (V53_VERSION, V52_VERSION, V5_VERSION, V4_VERSION, SMART_VERSION, PAGE_CLOCK_VERSION, "0.3.3"):
        raise ValueError("unsupported rollback target")
    raw = bytes.fromhex(validate_blob(blob))
    if len(raw) == 85:
        raw = _project_v8_to_v7(raw)
        validate_blob(raw.hex())
    if target == V53_VERSION:
        return raw.hex()
    if len(raw) == 83:
        payload = b"IU\x06" + raw[3:-5]
        raw = payload + binascii.crc_hqx(payload, 0xFFFF).to_bytes(2, "little")
        validate_blob(raw.hex())
    if target == V52_VERSION:
        return raw.hex()
    if len(raw) == 80:
        raw = _project_v6_to_v5(raw)
        validate_blob(raw.hex())
    if target == V5_VERSION:
        return raw.hex()
    if len(raw) == 70:
        raw = _project_v5_to_v4(raw)
        validate_blob(raw.hex())
    if target == V4_VERSION:
        return raw.hex()
    if len(raw) == 62:
        raw = _project_v4_to_v3_or_v2(raw, target if target == SMART_VERSION else PAGE_CLOCK_VERSION)
        validate_blob(raw.hex())
    if target == SMART_VERSION:
        return raw.hex()
    if len(raw) == 61:
        raw = raw[3:19]
        validate_blob(raw.hex())
        if raw[2] != 2:
            raise ValueError("the smart snapshot has no V2 projection")
    if target == PAGE_CLOCK_VERSION:
        return raw.hex()
    if raw[2] == 1:
        _, _, clock_24h, shift, dim, home, delay, rotate, _, seconds, visible, _ = struct.unpack("<H8B3H", raw)
    else:
        base = int.from_bytes(raw[3:14], "little")
        clock_24h = base & 1
        shift = (base >> 1) & 63
        dim = (base >> 7) & 63
        home = (base >> 13) & 15
        delay = (base >> 17) & 15
        rotate = (base >> 21) & 1
        seconds = (base >> 22) & 511
        visible = (base >> 31) & 511
    # V0.3.3 republishes the preset and home through its own select callbacks on boot.
    home = home if home in (0, 1, 3, 5) else 0
    visible = visible if visible in (0x1ff, 0x1eb, 0x12b, 0x103) and visible & (1 << home) else 0x1ff
    return struct.pack("<H8B3H", 0x5549, 1, clock_24h, shift, dim, home, delay,
                       rotate, 0, seconds, visible, 0).hex()


def dashboard_endpoint(origin):
    endpoint = urlsplit(origin)
    if (endpoint.scheme not in ("http", "https") or endpoint.path or endpoint.query or endpoint.fragment
            or endpoint.username or endpoint.password or not endpoint.hostname or not endpoint.port):
        raise ValueError("expected the private dashboard HTTP(S) origin with explicit port")
    return endpoint


def _extract_session_cookie(response):
    for header in response.headers.get_all("Set-Cookie", []):
        pair = header.split(";", 1)[0].strip()
        if pair.startswith("cgdn1_session="):
            token = pair.split("=", 1)[1].strip()
            if re.fullmatch(r"[0-9a-f]{64}", token):
                return f"cgdn1_session={token}"
    return None


def page_clock_receipt(origin, page, *, username=None, password=None, ca_file=None):
    endpoint = dashboard_endpoint(origin)
    username = username or os.environ.get("CGDN1_DASHBOARD_USER")
    password = password or os.environ.get("CGDN1_DASHBOARD_PASSWORD")
    ca_file = ca_file or os.environ.get("CGDN1_DASHBOARD_CA")
    if password and endpoint.scheme != "https" and endpoint.hostname not in ("127.0.0.1", "localhost"):
        raise ValueError("dashboard credentials require an https origin")
    if endpoint.scheme == "https":
        context = ssl.create_default_context(cafile=str(ca_file)) if ca_file else ssl.create_default_context()
        conn = HTTPSConnection(endpoint.hostname, endpoint.port, timeout=7, context=context)
    else:
        conn = HTTPConnection(endpoint.hostname, endpoint.port, timeout=7)
    cookie = None

    def request(method, route, body=None):
        headers = {"Origin": origin, "Content-Type": "application/json"}
        if cookie:
            headers["Cookie"] = cookie
        conn.request(method, route, body=body, headers=headers)
        response = conn.getresponse()
        payload = response.read(1025)
        if response.status != 200 or len(payload) > 1024:
            raise ValueError("dashboard did not confirm the capture probe")
        return response, json.loads(payload)

    try:
        if username and password:
            resp, _ = request("POST", "/api/v1/auth/login", json.dumps({"username": username, "password": password}))
            cookie = _extract_session_cookie(resp)
            if not cookie:
                raise ValueError("dashboard login did not return a session cookie")
        _, session_doc = request("GET", "/api/v1/control/session")
        csrf = session_doc.get("csrf")
        if type(csrf) is not str or not re.fullmatch("[0-9a-f]{32}", csrf):
            raise ValueError("invalid dashboard session")
        _, receipt = request("POST", "/api/v1/control/set", json.dumps({"op": "show_page", "value": page, "csrf": csrf}))
        return receipt
    finally:
        if cookie:
            try:
                request("POST", "/api/v1/auth/logout")
            except (HTTPException, OSError, ValueError):
                pass
        conn.close()


def validate_page_clock(page, clock):
    order = page.get("order")
    if type(order) is not str or sorted(order) != list("0123456789"):
        raise ValueError("invalid V0.3.5 page order")
    for values, limits in (
        (page, {"visible": (1, 1023), "rotate": (0, 1023), "home": (0, 9), "return_minutes": (0, 15)}),
        (clock, {"style": (0, 3), "fields": (0, 31), "row": (0, 3), "battery": (0, 2)}),
    ):
        for name, (low, high) in limits.items():
            value = values.get(name)
            if type(value) is not int or not low <= value <= high:
                raise ValueError("invalid V0.3.5 page or clock setting")
    if not page["visible"] & (1 << page["home"]) or page["rotate"] & ~page["visible"]:
        raise ValueError("invalid V0.3.5 page masks")


def verify_page_receipt(receipt, expected_status, selected=None):
    if (receipt.get("v") != 1 or receipt.get("op") != "show_page" or receipt.get("status") != expected_status
            or not re.fullmatch("[0-9a-f]{32}", str(receipt.get("id")))
            or type(receipt.get("ts")) is not int or abs(time.time() - receipt["ts"]) > 30
            or (selected is not None and receipt.get("page") != selected)):
        raise ValueError("missing fresh correlated device receipt for the page command")


async def capture_page_clock(settings, dashboard, original_page=None, evidence=None):
    before = await settings.capture()
    page = json.loads(before[PAGE_STATE])
    visible = page["visible"]
    if type(visible) is not int or not 1 <= visible <= 1023:
        raise ValueError("invalid V0.3.5 visibility mask")
    hidden = next((i for i in range(10) if not visible & (1 << i)), None)
    if hidden is not None:
        receipt = await asyncio.to_thread(page_clock_receipt, dashboard, hidden)
        verify_page_receipt(receipt, "blocked")
    else:
        if type(original_page) is not int or original_page not in range(10):
            raise ValueError("all pages are visible; provide the observed starting page to restore it")
        dashboard_endpoint(dashboard)
        selected = page["home"] if page["home"] != original_page else next(
            int(value) for value in page["order"] if int(value) != original_page
        )
        try:
            receipt = await asyncio.to_thread(page_clock_receipt, dashboard, selected)
            verify_page_receipt(receipt, "applied", selected)
        finally:
            # The existing gateway enforces a two-second interval between commands.
            await asyncio.sleep(2)
            restored = await asyncio.to_thread(page_clock_receipt, dashboard, original_page)
            verify_page_receipt(restored, "applied", original_page)
        comparable = receipt.keys() - {"id", "ts", "page"}
        if (restored["id"] == receipt["id"] or restored["ts"] < receipt["ts"]
                or any(restored.get(field) != receipt[field] for field in comparable)):
            raise ValueError("capture and page restoration receipts disagree")
        if evidence is not None:
            evidence["restored_page"] = {key: restored[key] for key in ("id", "op", "ts", "page")}
    clock = {name: receipt.get(name) for name in CLOCK_FIELDS}
    validate_page_clock(page, clock)
    after = await settings.capture()
    expected = {
        **page, "style": CLOCK_STYLES.index(before["Clock style"]),
        "format24": before["Clock time format"] == "24-hour",
        "rotation_on": before["OLED auto-rotate"], "seconds": before["OLED rotation interval"],
        "shift": before["OLED shift interval"], "dim": before["OLED dimmed brightness"],
    }
    if after != before or any(receipt.get(name) != value for name, value in expected.items()):
        raise ValueError("device settings changed during capture or readers disagree")
    if evidence is not None:
        evidence["capture"] = {key: receipt[key] for key in ("id", "op", "ts", "status")}
    return {"values": {name: before[name] for name, _ in SETTINGS},
            "pages": {name: page[name] for name in PAGE_FIELDS}, "clock": clock}


def restore_plan(snapshot, entities):
    if (snapshot.get("format") != 1 or snapshot.get("project") != PROJECT
            or snapshot.get("firmware") not in LEGACY_VERSIONS):
        raise ValueError("expected a pre-upgrade V0.3.0 or V0.3.3 snapshot")
    current = snapshot.get("values")
    if not isinstance(current, dict) or current.keys() != entities.keys():
        raise ValueError("the snapshot does not match the target's supported display settings")
    plan = []
    for name, _ in SETTINGS:
        info = entities[name]
        value = current[name]
        if not valid(info, value):
            raise ValueError("unsupported display value in snapshot")
        plan.append((name, info, value))
    return plan


class DisplaySettings:
    def __init__(self, client, entities):
        self.client = client
        self.entities = entities
        self.states = {}
        self.changed = asyncio.Event()
        self.keys = {info.key: name for name, info in entities.items()}
        self.client.subscribe_states(self.observe)

    def observe(self, state):
        name = self.keys.get(state.key)
        if name and not getattr(state, "missing_state", False):
            value = state.state
            if valid(self.entities[name], value):
                self.states[name] = value
                self.changed.set()

    async def wait(self, condition, timeout=4):
        async with asyncio.timeout(timeout):
            while not condition():
                self.changed.clear()
                await self.changed.wait()

    async def capture(self):
        await self.wait(lambda: self.states.keys() == self.entities.keys())
        return dict(self.states)

    async def restore(self, plan):
        await self.capture()
        for name, info, value in plan:
            if self.states[name] == value:
                continue
            if isinstance(info, SelectInfo):
                self.client.select_command(info.key, value)
            elif isinstance(info, NumberInfo):
                self.client.number_command(info.key, value)
            else:
                self.client.switch_command(info.key, value)
            await self.wait(lambda: self.states.get(name) == value)
        if any(self.states.get(name) != value for name, _, value in plan):
            raise ValueError("final readback disagrees with the captured settings")


async def smart_snapshot(settings, saved=None, service=None):
    current = await settings.capture()
    base = {name: current[name] for name, _ in SMART_ENTITIES if name not in (BLOB, SMART_STATE)}
    if saved is None:
        storage = json.loads(current[SMART_STATE]).get("storage")
        if storage not in ("stored", "defaults"):
            raise ValueError("wait for stable preference storage before capturing")
        return {"values": base, "blob": validate_blob(current[BLOB])}
    versions = (SMART_VERSION, V4_VERSION, V5_VERSION, V51_VERSION, V52_VERSION, V53_VERSION, V60_VERSION)
    if (saved.get("format"), saved.get("project")) != (2, PROJECT) or saved.get("firmware") not in versions:
        raise ValueError("expected a supported smart display snapshot")
    blob = validate_blob(saved.get("blob"))
    values = saved.get("values")
    if not isinstance(values, dict) or values.keys() != base.keys() or service is None:
        raise ValueError("the snapshot does not match this firmware's controls")
    plan = []
    for name, value in values.items():
        info = settings.entities[name]
        if not valid(info, value):
            raise ValueError("unsupported display value in snapshot")
        plan.append((name, info, value))
    await settings.restore(plan)
    if (settings.states[BLOB] != blob
            or json.loads(settings.states[SMART_STATE]).get("storage") in ("error", "defaults")):
        await settings.client.execute_service(service, {"blob": blob})
        await settings.wait(lambda: settings.states.get(BLOB) == blob)


async def restore_page_clock(settings, saved, services, dashboard, original_page):
    if (saved.get("format"), saved.get("project"), saved.get("firmware")) != (3, PROJECT, PAGE_CLOCK_VERSION):
        raise ValueError("expected a V0.3.5 page and clock snapshot")
    page, clock, values = saved["pages"], saved["clock"], saved["values"]
    if (page.keys() != set(PAGE_FIELDS) or clock.keys() != set(CLOCK_FIELDS)
            or values.keys() != {name for name, _ in SETTINGS}):
        raise ValueError("incomplete V0.3.5 snapshot")
    validate_page_clock(page, clock)
    dashboard_endpoint(dashboard)
    if page["visible"] == 1023 and (type(original_page) is not int or original_page not in range(10)):
        raise ValueError("verification needs the observed starting page")
    configure = {service.name: service for service in services}
    page_service = configure["configure_pages"]
    clock_service = configure["configure_clock"]
    plan = []
    for name, _ in SETTINGS:
        info, value = settings.entities[name], values[name]
        if not valid(info, value):
            raise ValueError("unsupported V0.3.5 display value")
        if name not in ("Default home page", "Visible OLED pages", "Auto-return to home page"):
            plan.append((name, info, value))
    await settings.restore(plan)
    await settings.client.execute_service(page_service, page)
    await settings.wait(lambda: json.loads(settings.states[PAGE_STATE]) == page)
    await settings.client.execute_service(clock_service, clock)
    await settings.wait(lambda: settings.states["Clock style"] == CLOCK_STYLES[clock["style"]])
    captured = await capture_page_clock(settings, dashboard, original_page)
    if captured != {"values": values, "pages": page, "clock": clock}:
        raise ValueError("final V0.3.5 readback disagrees with the snapshot")


def write_snapshot(path, values):
    with path.open("x", encoding="utf-8") as file:
        json.dump(values, file, indent=2)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
    if read_json(path) != values:
        raise ValueError("private snapshot did not round-trip")


async def stage_rollback(settings, service, snapshot_path, metadata, target):
    if service is None:
        raise ValueError("firmware does not expose the preference restore action")
    captured = await smart_snapshot(settings)
    projection = rollback_projection(captured["blob"], target)
    storage = json.loads(settings.states[SMART_STATE]).get("storage")
    write_snapshot(snapshot_path, {**metadata, **captured})
    if settings.states[BLOB] != projection or storage == "defaults":
        await settings.client.execute_service(service, {"blob": projection})

    def stored():
        storage = json.loads(settings.states[SMART_STATE]).get("storage")
        if storage == "error":
            raise ValueError("firmware reported a flash write or readback error")
        return settings.states[BLOB] == projection and storage == "stored"

    await settings.wait(stored, timeout=310)


async def run(config, snapshot_path, restore, target=None, original_page=None):
    client = APIClient(config["host"], 6053, None, noise_psk=config["api_key"])
    await client.connect(login=True)
    try:
        device, available, services = await client.device_info_and_list_entities()
        smart = device.project_version in (SMART_VERSION, V4_VERSION, V5_VERSION, V51_VERSION, V52_VERSION, V53_VERSION, V60_VERSION)
        page_clock = device.project_version == PAGE_CLOCK_VERSION
        if device.project_name != PROJECT or (not smart and not page_clock and device.project_version not in LEGACY_VERSIONS):
            raise ValueError("expected the supported pre-upgrade or rolled-back firmware")
        if target and not smart:
            raise ValueError("rollback staging requires a running V0.3.7 or V0.4.0 candidate")
        entities = {}
        required = SMART_ENTITIES if smart else PAGE_CLOCK_ENTITIES if page_clock else SETTINGS
        for name, kind in required:
            found = [entity for entity in available if isinstance(entity, kind) and entity.name == name]
            if len(found) != 1:
                raise ValueError("device did not return the complete supported display entity set")
            entities[name] = found[0]
        settings = DisplaySettings(client, entities)
        metadata = {"format": 2 if smart else 3 if page_clock else 1, "project": PROJECT,
                    "firmware": device.project_version, "device": device.mac_address}
        service = next((entry for entry in services if entry.name == "restore_display_blob"), None)
        if target:
            await stage_rollback(settings, service, snapshot_path, metadata, target)
            print("Private V0.3.7 snapshot saved and legacy projection confirmed stored.")
        elif restore:
            saved = read_json(snapshot_path)
            # Use identity only inside the already private snapshot.
            if saved.get("device") != device.mac_address:
                raise ValueError("snapshot belongs to another device")
            if smart:
                await smart_snapshot(settings, saved, service)
                print("Display settings applied and read back. Check OLED smart page state for flash status.")
            elif page_clock:
                await restore_page_clock(settings, saved, services, config["dashboard"], original_page)
                print("V0.3.5 clock and page settings applied and read back in RAM.")
            else:
                await settings.restore(restore_plan(saved, entities))
                print("Supported display settings restored and read back.")
        else:
            if smart:
                values = await smart_snapshot(settings)
            elif page_clock:
                evidence = {}
                values = await capture_page_clock(settings, config["dashboard"], original_page, evidence)
                values["receipt_evidence"] = evidence
            else:
                values = {"values": await settings.capture()}
            write_snapshot(snapshot_path, {**metadata, **values})
            print("Captured display settings to private storage.")
    finally:
        await client.disconnect()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path, help="private JSON with host and api_key")
    parser.add_argument("--snapshot", required=True, type=Path)
    operations = parser.add_mutually_exclusive_group()
    operations.add_argument("--restore-supported", action="store_true", help="write only after separate rollback approval")
    operations.add_argument("--stage-rollback", choices=(V4_VERSION, SMART_VERSION, PAGE_CLOCK_VERSION, "0.3.3"),
                            help="back up smart preferences to a new file and store legacy settings before approved rollback")
    parser.add_argument("--original-page", type=int, choices=range(10),
                        help="observed starting page to restore after an authorized probe when all pages are visible")
    args = parser.parse_args()
    try:
        snapshot = private_path(args.snapshot)
        config = read_json(private_path(args.config))
        asyncio.run(run(config, snapshot, args.restore_supported, args.stage_rollback, args.original_page))
    except (APIConnectionError, HTTPException, OSError, ValueError, TypeError, KeyError, TimeoutError, AttributeError):
        print("Display settings operation stopped. Check private input and device compatibility.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
