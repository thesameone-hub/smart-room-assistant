import asyncio
from binascii import crc_hqx
import json
import struct
import time
from types import SimpleNamespace

from aioesphomeapi.model import NumberInfo, NumberState, SelectInfo, SelectState, SwitchInfo, SwitchState, TextSensorInfo, TextSensorState
import pytest

from cgdn1_display_settings import (
    BLOB, DisplaySettings, PAGE_STATE, PROJECT, SETTINGS, SMART_ENTITIES, SMART_STATE,
    capture_page_clock, restore_page_clock, restore_plan, rollback_projection, smart_snapshot, stage_rollback,
)


def checked_wire(payload):
    return (payload + crc_hqx(payload, 0xFFFF).to_bytes(2, "little")).hex()


def rollback_fixture():
    # V0.3.7 canonical version of the V0.3.5 non-default settings in test_page_manager.py.
    base = checked_wire(bytes.fromhex("495502b731a79682632780003f06"))
    extension = bytes.fromhex("00010000") + bytes(36)  # First sensor uses Modern.
    return base, checked_wire(b"IU\x03" + bytes.fromhex(base) + extension)


def test_legacy_display_capture_and_restore():
    entities = {}
    states = {}
    targets = {}
    for key, (name, kind) in enumerate(SETTINGS, 1):
        if kind is SelectInfo:
            entities[name] = kind(key=key, name=name, options=["original", "fallback"])
            states[key] = SelectState(key=key, state="fallback")
            targets[name] = "original"
        elif kind is NumberInfo:
            entities[name] = kind(key=key, name=name, min_value=1, max_value=6, step=1)
            states[key] = NumberState(key=key, state=1)
            targets[name] = 6
        else:
            entities[name] = kind(key=key, name=name)
            states[key] = SwitchState(key=key, state=False)
            targets[name] = True

    class Fixture:
        sent = []

        def subscribe_states(self, callback):
            self.callback = callback
            for state in states.values():
                callback(state)

        def command(self, key, value):
            self.sent.append(key)
            self.callback(type(states[key])(key=key, state=value))

        select_command = number_command = switch_command = command

    async def verify():
        snapshot = {"format": 1, "project": PROJECT, "firmware": "0.3.3", "values": targets}
        plan = restore_plan(snapshot, entities)
        assert [name for name, _, _ in plan][:3] == ["OLED protection", "Default home page", "Visible OLED pages"]
        fixture = Fixture()
        client = DisplaySettings(fixture, entities)
        assert await client.capture() != targets
        await client.restore(plan)
        assert await client.capture() == targets
        assert len(fixture.sent) == len(SETTINGS)
        await client.restore(plan)
        assert len(fixture.sent) == len(SETTINGS)
        for bad in ({**targets, "OLED auto-rotate": 1}, {**targets, "Visible OLED pages": "Custom"}):
            with pytest.raises(ValueError):
                restore_plan(dict(snapshot, values=bad), entities)

    asyncio.run(verify())


def test_smart_capture_and_restore_readback():
    base, blob = rollback_fixture()
    entities, states = {}, []
    for key, (name, kind) in enumerate(SMART_ENTITIES, 1):
        if kind is TextSensorInfo:
            info = kind(key=key, name=name)
            value = blob if name == BLOB else '{"storage":"stored"}'
            state = TextSensorState(key=key, state=value)
        elif kind is SelectInfo:
            info = kind(key=key, name=name, options=["Balanced", "Always-on"])
            state = SelectState(key=key, state="Balanced")
        else:
            info = kind(key=key, name=name, min_value=0, max_value=30, step=1)
            state = NumberState(key=key, state=5)
        entities[name] = info
        states.append(state)

    class Fixture:
        calls = 0

        def subscribe_states(self, callback):
            self.callback = callback
            for state in states:
                callback(state)

        async def execute_service(self, service, params):
            assert service == "restore" and params == {"blob": blob}
            self.calls += 1
            self.callback(TextSensorState(key=entities[BLOB].key, state=blob))

    async def verify():
        fixture = Fixture()
        settings = DisplaySettings(fixture, entities)
        captured = await smart_snapshot(settings)
        assert captured["blob"] == blob
        saved = dict(captured, format=2, project=PROJECT, firmware="0.3.7")
        fixture.callback(TextSensorState(key=entities[BLOB].key, state=base))
        await smart_snapshot(settings, saved, "restore")
        assert fixture.calls == 1
        await smart_snapshot(settings, saved, "restore")
        assert fixture.calls == 1
        with pytest.raises(ValueError):
            await smart_snapshot(settings, dict(saved, blob=blob[:-1] + ("0" if blob[-1] != "0" else "1")), "restore")
        fixture.callback(TextSensorState(key=entities[SMART_STATE].key, state='{"storage":"pending"}'))
        with pytest.raises(ValueError):
            await smart_snapshot(settings)

    asyncio.run(verify())


@pytest.mark.parametrize("target", ["0.3.5", "0.3.3"])
def test_rollback_stages_verified_old_format_after_private_backup(tmp_path, target):
    base, blob = rollback_fixture()
    expected = base if target == "0.3.5" else "495501011b23000301005a00ff010000"
    assert rollback_projection(blob, target) == expected
    assert rollback_projection(expected, target) == expected
    if target == "0.3.3":
        assert struct.unpack("<H8B3H", bytes.fromhex(expected)) == (
            0x5549, 1, 1, 27, 35, 0, 3, 1, 0, 90, 0x1ff, 0,
        )
    snapshot = tmp_path / "private.json"

    class Fixture:
        states = {
            BLOB: blob, SMART_STATE: '{"storage":"stored"}', "OLED protection": "Balanced",
            "Display brightness": 4, "OLED dim after": 20, "OLED sleep after": 45,
        }

        @property
        def client(self):
            return self

        async def capture(self):
            return dict(self.states)

        async def execute_service(self, service, params):
            assert json.loads(snapshot.read_text())["blob"] == blob
            assert service == "restore" and params == {"blob": expected}
            self.states[BLOB] = expected
            self.states[SMART_STATE] = '{"storage":"pending"}'

        async def wait(self, condition, timeout):
            assert timeout == 310 and not condition()
            self.states[SMART_STATE] = '{"storage":"error"}'
            with pytest.raises(ValueError, match="flash"):
                condition()
            self.states[SMART_STATE] = '{"storage":"stored"}'
            assert condition()

    asyncio.run(stage_rollback(Fixture(), "restore", snapshot, {"firmware": "0.3.7"}, target))
    assert json.loads(snapshot.read_text())["blob"] == blob


def test_v035_capture_requires_fresh_matching_receipt_and_preserves_legacy_order(monkeypatch):
    page = {"order": "9801234567", "visible": 0x205, "rotate": 0x201, "home": 9, "return_minutes": 3}
    clock = {"style": 3, "fields": 7, "row": 2, "battery": 1}
    native = dict.fromkeys(name for name, _ in SETTINGS)
    native.update({PAGE_STATE: json.dumps(page), "Clock style": "Air quality", "Clock time format": "24-hour",
                   "OLED auto-rotate": True, "OLED rotation interval": 90, "OLED shift interval": 27,
                   "OLED dimmed brightness": 35})
    receipt = {
        **page, **clock, "v": 1, "id": "a" * 32, "op": "show_page", "status": "blocked", "ts": int(time.time()),
        "format24": True, "rotation_on": True, "seconds": 90, "shift": 27, "dim": 35,
    }
    sent = []

    class Fixture:
        async def capture(self):
            return dict(native)

    def get_receipt(origin, page_id):
        sent.append((origin, page_id))
        return dict(receipt)

    monkeypatch.setattr("cgdn1_display_settings.page_clock_receipt", get_receipt)
    result = asyncio.run(capture_page_clock(Fixture(), "http://192.0.2.1:8080"))
    assert result["pages"] == page and result["clock"] == clock
    assert sent == [("http://192.0.2.1:8080", 1)]

    receipt["ts"] -= 120
    with pytest.raises(ValueError, match="fresh"):
        asyncio.run(capture_page_clock(Fixture(), sent[0][0]))
    native[PAGE_STATE] = json.dumps(dict(page, visible=1023))
    sent.clear()
    with pytest.raises(ValueError, match="all pages"):
        asyncio.run(capture_page_clock(Fixture(), "http://192.0.2.1:8080"))
    assert not sent

    async def no_wait(seconds):
        assert seconds == 2

    def show_page(origin, page_id):
        sent.append(page_id)
        return dict(receipt, visible=1023, status="applied", page=page_id,
                    id=str(page_id) * 32, ts=int(time.time()))

    monkeypatch.setattr("cgdn1_display_settings.asyncio.sleep", no_wait)
    monkeypatch.setattr("cgdn1_display_settings.page_clock_receipt", show_page)
    evidence = {}
    result = asyncio.run(capture_page_clock(Fixture(), "http://192.0.2.1:8080", 2, evidence))
    assert sent == [9, 2]
    assert result["clock"] == clock
    assert evidence["capture"]["id"] != evidence["restored_page"]["id"]
    assert evidence["restored_page"]["page"] == 2

    def invalid_probe(origin, page_id):
        response = show_page(origin, page_id)
        return dict(response, ts=0) if page_id == 9 else response

    sent.clear()
    monkeypatch.setattr("cgdn1_display_settings.page_clock_receipt", invalid_probe)
    with pytest.raises(ValueError, match="fresh"):
        asyncio.run(capture_page_clock(Fixture(), "http://192.0.2.1:8080", 2))
    assert sent == [9, 2]


def test_v035_restore_uses_exact_native_page_and_clock_actions(monkeypatch):
    page = {"order": "9801234567", "visible": 0x205, "rotate": 0x201, "home": 9, "return_minutes": 3}
    clock = {"style": 3, "fields": 7, "row": 2, "battery": 1}
    values, entities = {}, {}
    for name, kind in SETTINGS:
        if kind is NumberInfo:
            values[name] = 3
            entities[name] = kind(name=name, min_value=0, max_value=300)
        elif kind is SelectInfo:
            values[name] = "Custom" if name == "Visible OLED pages" else "Original"
            entities[name] = kind(name=name, options=[values[name]])
        else:
            values[name] = True
            entities[name] = kind(name=name)
    capture = {"values": values, "pages": page, "clock": clock}

    class Fixture:
        def __init__(self):
            self.client = self
            self.entities = entities
            self.states = {}
            self.actions = []

        async def restore(self, plan):
            assert {name for name, _, _ in plan} == values.keys() - {
                "Default home page", "Visible OLED pages", "Auto-return to home page",
            }

        async def execute_service(self, service, params):
            self.actions.append((service.name, params))
            if service.name == "configure_pages":
                self.states[PAGE_STATE] = json.dumps(params)
            else:
                self.states["Clock style"] = "Air quality"

        async def wait(self, condition):
            assert condition()

    async def fresh_capture(settings, dashboard, allow_page_probe):
        assert settings.actions == [("configure_pages", page), ("configure_clock", clock)]
        assert not allow_page_probe
        return capture

    monkeypatch.setattr("cgdn1_display_settings.capture_page_clock", fresh_capture)
    saved = dict(capture, format=3, project=PROJECT, firmware="0.3.5")
    services = [SimpleNamespace(name="configure_pages"), SimpleNamespace(name="configure_clock")]
    asyncio.run(restore_page_clock(Fixture(), saved, services, "http://192.0.2.1:8080", None))
