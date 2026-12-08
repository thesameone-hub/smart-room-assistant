"""Host tests for V0.5 dashboard intelligence backend, weather contract, and frontend guards."""
from __future__ import annotations

import base64
import json
import re
import secrets
import sys
import time
from http.client import HTTPConnection
from http.server import HTTPServer
from pathlib import Path
from threading import Thread

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "integrations" / "dashboard"))

import backend  # noqa: E402
import intel  # noqa: E402


def _make_series(start: int, count: int, step_s: int, fn):
    return [(start + i * step_s, fn(i)) for i in range(count)]


def test_intel_trends_spike_gap_and_prediction():
    now = 1796016600
    pts = _make_series(now - 900, 16, 60, lambda i: 700 + i * 16.0)
    # Inject an isolated spike at the middle that must not destroy trend fit
    pts[8] = (pts[8][0], 2200.0)
    tr = intel.analyze_series("co2", pts, now)
    assert tr["fresh"] and tr["ready"]
    assert tr["direction"] == "rising"
    assert tr["confidence"] == "high"
    assert 13.0 <= tr["rate_per_min"] <= 19.0
    pred = intel.predict_threshold(tr, "CO2", 1000.0, 4.0, 15)
    assert pred["state"] == "approaching"
    assert 1 <= pred["eta_low_min"] <= pred["eta_high_min"] <= 15

    # Gap > 5 min resets prior samples
    gapped = _make_series(now - 1200, 6, 60, lambda i: 600 + i * 20.0) + [(now, 820.0)]
    gtr = intel.analyze_series("co2", gapped, now)
    assert gtr["sample_count"] == 1
    assert not gtr["ready"]

    # Stale > 3 min yields non-fresh & insufficient prediction
    stale = intel.analyze_series("co2", pts, now + 240)
    assert not stale["fresh"]
    assert intel.predict_threshold(stale, "CO2", 1000.0, 4.0, 15)["state"] == "insufficient"


def test_intel_ventilation_aqi_forecast_and_action():
    now = 1796016600
    base = now // 3600 * 3600 + 3600
    slots = "".join(f"{120 if i < 3 else 18:03d}{150 if i < 3 else 25:03d}{185 if i < 3 else 60:03d}" for i in range(24))
    hours = intel.parse_aqi_forecast({"v": 1, "ts": now, "src": "open-meteo", "base": base, "hourly": slots}, now)
    assert len(hours) == 24
    vent = intel.evaluate_ventilation(
        {"co2": 1150, "pm25": 14, "temp": 24.0},
        {"temp_c": 20.5},
        {"pm25": 110, "us_aqi": 179},
        hours, 1000.0, 25.0, True,
    )
    assert vent["state"] == "conflict_co2_pm"
    assert vent["conflict"] is True
    assert vent["opportunity_in_hours"] == 3

    action = {
        "id": "act-1", "type": "vent_start", "origin": "manual", "active": True,
        "start_ts": now - 480, "ended_ts": None,
        "baseline": {"co2": 1240, "pm25": 16},
    }
    ev = intel.compute_action_status(action, {"co2": 880, "pm25": 14}, recent_sample_count=8, now=now)
    assert ev["outcome"] == "Target reached"
    assert ev["target_reached"] is True
    assert ev["delta"] == -360
    assert ev["pct_change"] is not None and ev["pct_change"] < 0


def test_backend_intel_and_action_http_endpoints():
    now = [1796016060]
    ov = backend.Overview(clock=lambda: now[0])
    for i in range(10):
        pkt = {
            "v": 1, "ts": now[0], "temp": 23.4, "rh": 48.0, "co2": 820 + i * 15, "pm25": 14,
            "pm1": 9, "pm10": 18, "heap": 90000, "sev": "OK", "snoozed": False,
            "act": "Comfortable", "rsn": "Stable", "oled": "active", "lvl": 4,
        }
        assert ov.ingest("cgdn1/telemetry/summary", json.dumps(pkt).encode())
        if i < 9:
            now[0] += 60
    assert ov.ingest("cgdn1/status", json.dumps({"v": 1, "state": "online", "fw": "0.5.0", "ts": None}).encode())
    assert ov.ingest("cgdn1/telemetry/intel", json.dumps({
        "v": 1, "ts": now[0], "tier": 4, "sev": "OK", "conf": "high", "pred": "approaching"
    }).encode())

    pw = secrets.token_hex(16)
    auth = "Basic " + base64.b64encode(f"observer:{pw}".encode()).decode()
    handler = backend.handler_for(ov, "observer", pw, fixture=True)
    with HTTPServer(("127.0.0.1", 0), handler) as srv:
        t = Thread(target=srv.serve_forever, daemon=True)
        t.start()
        origin = f"http://127.0.0.1:{srv.server_port}"

        def req(method, path, headers=None, body=None):
            c = HTTPConnection("127.0.0.1", srv.server_port, timeout=3)
            try:
                c.request(method, path, body=body, headers=headers or {})
                r = c.getresponse()
                return r.status, r.read()
            finally:
                c.close()

        try:
            st, body = req("GET", "/api/v1/intel", {"Authorization": auth})
            assert st == 200
            snap = json.loads(body)
            assert snap["source"] == "device_v05"
            assert snap["firmware"]["oled_state"] == "active"
            assert snap["firmware"]["display_level"] == 4
            assert snap["prediction"]["state"] == "approaching"

            st, sdata = req("GET", "/api/v1/control/session", {"Authorization": auth})
            assert st == 200
            csrf = json.loads(sdata)["csrf"]
            hdr = {"Authorization": auth, "Origin": origin, "Content-Type": "application/json", "X-CGDN1-CSRF": csrf}

            assert req("POST", "/api/v1/intel/action", hdr, json.dumps({"cmd": "start", "type": "vent_start", "csrf": "bad"}))[0] == 403
            assert req("POST", "/api/v1/intel/action", dict(hdr, **{"Content-Type": "text/plain", "Content-Length": "2"}))[0] == 415
            assert req("POST", "/api/v1/intel/action", dict(hdr, **{"Content-Length": "600"}))[0] == 413

            st, out = req("POST", "/api/v1/intel/action", hdr, json.dumps({"cmd": "start", "type": "vent_start", "csrf": csrf}))
            assert st == 200
            assert json.loads(out)["action"]["active"] is True

            now[0] += 180
            assert json.loads(req("GET", "/api/v1/intel", {"Authorization": auth})[1])["action"]["active"] is True

            st, out = req("POST", "/api/v1/intel/action", hdr, json.dumps({"cmd": "finish", "csrf": csrf}))
            assert st == 200
            assert json.loads(out)["action"]["active"] is False

            # Finish when inactive fails 400
            assert req("POST", "/api/v1/intel/action", hdr, json.dumps({"cmd": "cancel", "csrf": csrf}))[0] == 400
        finally:
            srv.shutdown()


def test_weather_and_frontend_v05_contracts():
    wsh = (ROOT / "integrations" / "weather" / "cgdn1-weather.sh").read_text(encoding="utf-8")
    assert "forecast_days=2&current=pm2_5,pm10,us_aqi&hourly=pm2_5,pm10,us_aqi" in wsh
    assert "home/outdoor/aqi_forecast" in wsh
    assert "/overlay" not in wsh

    preview_js = ROOT / "integrations" / "dashboard" / "preview.js"
    assert preview_js.stat().st_size < 65536
    assert "0123456789abcdefgh" in preview_js.with_name("dashboard-pages.js").read_text(encoding="utf-8")

    dash = ROOT / "integrations" / "dashboard"
    insights_js = (dash / "dashboard-insights.js").read_text(encoding="utf-8")
    index_html = (dash / "index.html").read_text(encoding="utf-8")
    pages_js = (dash / "dashboard-pages.js").read_text(encoding="utf-8")
    oled_js = (dash / "oled-preview.js").read_text(encoding="utf-8")

    # Strict CSP checks: no inline styles in V0.5 JS or HTML
    assert "style=" not in index_html.lower()
    assert ".style." not in insights_js
    assert 'href="#insights"' in index_html
    assert 'src="/dashboard-insights.js"' in index_html
    assert '"Environmental Outlook", "Ventilation", "Action Progress"' in pages_js
    assert "DEFAULT_ORDER_V5" in pages_js
    assert "sensor-follow-" in pages_js
    for fn in ("renderOutlook", "renderVentilation", "renderAction"):
        assert fn in oled_js
