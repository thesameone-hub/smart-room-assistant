"""Host tests for Router Transmission failure details & acknowledgement API + UI safety."""
from __future__ import annotations

import base64
from http.client import HTTPConnection
from http.server import HTTPServer
import json
from pathlib import Path
import secrets
import shutil
import subprocess
from threading import Thread

import pytest

from integrations.dashboard import backend

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
SHIM = ROOT / "tests" / "fixtures" / "ucode-shim.cjs"
TX_ROUTER_UC = ROOT / "integrations" / "dashboard" / "router" / "transmission.uc"
NOW = 1796120100
ORIGIN = "http://192.0.2.1:8089"
CSRF = "0123456789abcdef0123456789abcdef"


def _run_router(script: str, payload: dict):
    if not NODE:
        pytest.skip("node is required for ucode shim tests")
    run = subprocess.run(
        [NODE, "-e", script, str(SHIM), str(TX_ROUTER_UC)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
    )
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def _sample_view(now: int = NOW) -> dict:
    return {
        "v": 1, "ts": now - 10, "avail": True, "err": None, "web_port": 9091,
        "total_failed": 2, "unacked_failed": 2, "acked_failed": 0, "truncated": False,
        "items": [
            {
                "tid": "0123456789abcdef", "ack_key": "0123456789abcdef:3",
                "name": "<img src=x onerror=alert(1)>", "short_name": "<img src=x>",
                "error_code": 3, "error_kind": "local_error", "error_msg": "No space left",
                "status": 0, "progress": 42, "detected_ts": now - 100, "activity_ts": now - 90,
                "acked": False, "acked_ts": None,
            },
            {
                "tid": "fedcba9876543210", "ack_key": "fedcba9876543210:2",
                "name": "Debian.iso", "short_name": "Debian.iso",
                "error_code": 2, "error_kind": "tracker_error", "error_msg": "HTTP 503",
                "status": 4, "progress": 15, "detected_ts": None, "activity_ts": now - 300,
                "acked": False, "acked_ts": None,
            },
        ],
    }


def test_transmission_uc_never_calls_rpc_or_shell():
    src = TX_ROUTER_UC.read_text(encoding="utf-8")
    for forbidden in ("popen", "system(", "nc ", "9091/transmission", "torrent-", "rpc.json", "/tmp/cgdn1-transmission/"):
        assert forbidden not in src


def test_get_failures_missing_stale_fresh_and_live_ack_overlay(tmp_path):
    ctrl = tmp_path / "control"
    ctrl.mkdir()
    (ctrl / "enabled").write_bytes(b"1\n")
    (ctrl / "csrf").write_text(CSRF, encoding="utf-8")
    view_path = tmp_path / "failed.json"
    acks_path = tmp_path / "acks.json"

    res = _run_router(
        r"""
const [shim, uc] = process.argv.slice(1);
const cfg = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const fs = require("node:fs");
const m = require(shim).load(uc);
const opts = { view_path: cfg.view, acks_path: cfg.acks, control_dir: cfg.ctrl, now: cfg.now };
const missing = JSON.parse(m.transmission_response("GET", "/api/v1/transmission/failures", cfg.origin, opts)[2]);
fs.writeFileSync(cfg.view, JSON.stringify({ ...cfg.sample, ts: cfg.now - 200 }));
const stale = JSON.parse(m.transmission_response("GET", "/api/v1/transmission/failures", cfg.origin, opts)[2]);
fs.writeFileSync(cfg.view, JSON.stringify(cfg.sample));
fs.writeFileSync(cfg.acks, JSON.stringify({ v: 1, acks: { "0123456789abcdef:3": { ts: cfg.now - 50 } } }));
const fresh = JSON.parse(m.transmission_response("GET", "/api/v1/transmission/failures", cfg.origin, opts)[2]);
console.log(JSON.stringify({ missing, stale, fresh }));
""",
        {"view": str(view_path), "acks": str(acks_path), "ctrl": str(ctrl), "now": NOW, "origin": ORIGIN, "sample": _sample_view()},
    )
    assert res["missing"]["state"] == "missing" and res["missing"]["ack_enabled"] is True
    assert res["stale"]["state"] == "stale" and res["stale"]["items"] == []
    fresh = res["fresh"]
    assert fresh["state"] == "fresh" and fresh["unacked_failed"] == 1 and fresh["acked_failed"] == 1
    assert fresh["items"][0]["ack_key"] == "fedcba9876543210:2" and fresh["items"][0]["acked"] is False
    assert fresh["items"][1]["ack_key"] == "0123456789abcdef:3" and fresh["items"][1]["acked"] is True


def test_post_ack_guards_rate_limit_idempotency_and_64_eviction(tmp_path):
    ctrl = tmp_path / "control"
    ctrl.mkdir()
    (ctrl / "enabled").write_bytes(b"1\n")
    (ctrl / "csrf").write_text(CSRF, encoding="utf-8")
    view_path = tmp_path / "failed.json"
    acks_path = tmp_path / "acks.json"
    view_path.write_text(json.dumps(_sample_view()), encoding="utf-8")

    res = _run_router(
        r"""
const [shim, uc] = process.argv.slice(1);
const cfg = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const fs = require("node:fs");

function call(method, bodyStr, envExtra, now, lockOk = true) {
  const env = {
    HTTP_ORIGIN: cfg.origin,
    CONTENT_TYPE: "application/json",
    CONTENT_LENGTH: String(Buffer.byteLength(bodyStr, "utf8")),
    ...envExtra,
  };
  const m = require(shim).load(uc, {
    getenv: k => (k in env ? env[k] : null),
    readfile: (p, lim) => {
      if (p === "/dev/stdin") return bodyStr.slice(0, lim);
      try { const t = fs.readFileSync(p, "utf8"); return lim ? t.slice(0, lim) : t; } catch { return null; }
    },
    open: (p, mode) => {
      const fd = fs.openSync(p, mode);
      return { write: s => fs.writeSync(fd, String(s)), close: () => fs.closeSync(fd), lock: () => lockOk };
    },
  });
  const [st, , out] = m.transmission_response(method, "/api/v1/transmission/ack", cfg.origin, {
    view_path: cfg.view, acks_path: cfg.acks, control_dir: cfg.ctrl, now,
  });
  return { status: st.split(" ")[0], body: JSON.parse(out) };
}

const okBody = JSON.stringify({ csrf: cfg.csrf, op: "ack", key: "0123456789abcdef:3" });
const badOrigin = call("POST", okBody, { HTTP_ORIGIN: "http://evil.invalid" }, cfg.now);
const badCsrf = call("POST", JSON.stringify({ csrf: "f".repeat(32), op: "ack", key: "0123456789abcdef:3" }), {}, cfg.now);
const badType = call("POST", okBody, { CONTENT_TYPE: "text/plain" }, cfg.now);
const bigBody = call("POST", okBody, { CONTENT_LENGTH: "300" }, cfg.now);
const badKey = call("POST", JSON.stringify({ csrf: cfg.csrf, op: "ack", key: "not-a-key" }), {}, cfg.now);
const badOp = call("POST", JSON.stringify({ csrf: cfg.csrf, op: "delete", key: "0123456789abcdef:3" }), {}, cfg.now);
const busy = call("POST", okBody, {}, cfg.now, false);

// Successful ack
const ack1 = call("POST", okBody, {}, cfg.now);
// Idempotent repeat within 1s skips write & returns 200
const ack1_dup = call("POST", okBody, {}, cfg.now + 1);
// Different key within 1s hits 429 rate limit
const rateLim = call("POST", JSON.stringify({ csrf: cfg.csrf, op: "ack", key: "fedcba9876543210:2" }), {}, cfg.now + 1);
// After 2s succeeds
const ack2 = call("POST", JSON.stringify({ csrf: cfg.csrf, op: "ack", key: "fedcba9876543210:2" }), {}, cfg.now + 2);
// Unack after 2s succeeds
const unack1 = call("POST", JSON.stringify({ csrf: cfg.csrf, op: "unack", key: "0123456789abcdef:3" }), {}, cfg.now + 5);

// Controls disabled -> 405
fs.unlinkSync(cfg.ctrl + "/enabled");
const disabled = call("POST", okBody, {}, cfg.now + 10);
fs.writeFileSync(cfg.ctrl + "/enabled", "1\n");

// 64-entry eviction prefers inactive oldest key over active key
const full = {};
for (let i = 0; i < 64; i++) {
  const k = i === 0 ? "fedcba9876543210:2" : (String(i).padStart(16, "a") + ":2");
  full[k] = { ts: cfg.now - 1000 + i };
}
fs.writeFileSync(cfg.acks, JSON.stringify({ v: 1, acks: full }));
const evict = call("POST", okBody, {}, cfg.now + 20);
const stored = JSON.parse(fs.readFileSync(cfg.acks, "utf8"));

console.log(JSON.stringify({
  codes: {
    badOrigin: badOrigin.status, badCsrf: badCsrf.status, badType: badType.status,
    bigBody: bigBody.status, badKey: badKey.status, badOp: badOp.status,
    busy: busy.status, ack1: ack1.status, ack1_dup: ack1_dup.status,
    rateLim: rateLim.status, ack2: ack2.status, unack1: unack1.status,
    disabled: disabled.status, evict: evict.status,
  },
  ack1_counts: [ack1.body.unacked_failed, ack1.body.acked_failed],
  ack2_counts: [ack2.body.unacked_failed, ack2.body.acked_failed],
  unack1_counts: [unack1.body.unacked_failed, unack1.body.acked_failed],
  stored_count: Object.keys(stored.acks).length,
  kept_active: "fedcba9876543210:2" in stored.acks,
  dropped_inactive_oldest: !(String(1).padStart(16, "a") + ":2" in stored.acks),
  added_new: "0123456789abcdef:3" in stored.acks,
}));
""",
        {"view": str(view_path), "acks": str(acks_path), "ctrl": str(ctrl), "now": NOW, "origin": ORIGIN, "csrf": CSRF},
    )
    assert res["codes"] == {
        "badOrigin": "403", "badCsrf": "403", "badType": "415", "bigBody": "413",
        "badKey": "400", "badOp": "400", "busy": "429",
        "ack1": "200", "ack1_dup": "200", "rateLim": "429",
        "ack2": "200", "unack1": "200", "disabled": "405", "evict": "200",
    }
    assert res["ack1_counts"] == [1, 1]
    assert res["ack2_counts"] == [0, 2]
    assert res["unack1_counts"] == [1, 1]
    assert res["stored_count"] == 64 and res["kept_active"] and res["dropped_inactive_oldest"] and res["added_new"]


def test_backend_fixture_transmission_routes_and_ui_safety():
    ov = backend.Overview(lambda: NOW)
    ov.set_tx_failures(_sample_view())
    user, pw = "admin", secrets.token_hex(12)
    auth = "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()
    srv = HTTPServer(("127.0.0.1", 0), backend.handler_for(ov, user, pw, fixture=True))
    port = srv.server_port
    t = Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        conn = HTTPConnection("127.0.0.1", port, timeout=3)
        hdrs = {"Host": f"127.0.0.1:{port}", "Authorization": auth}
        conn.request("GET", "/api/v1/control/session", headers=hdrs)
        csrf = json.loads(conn.getresponse().read())["csrf"]
        conn.request("GET", "/api/v1/transmission/failures", headers=hdrs)
        r_get = conn.getresponse()
        assert r_get.status == 200
        doc = json.loads(r_get.read())
        assert doc["state"] == "fresh" and doc["unacked_failed"] == 2
        body = json.dumps({"csrf": csrf, "op": "ack", "key": "0123456789abcdef:3"}).encode()
        conn.request("POST", "/api/v1/transmission/ack", body=body, headers={
            **hdrs, "Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json",
            "Content-Length": str(len(body)),
        })
        r_post = conn.getresponse()
        assert r_post.status == 200
        doc2 = json.loads(r_post.read())
        assert doc2["unacked_failed"] == 1 and doc2["acked_failed"] == 1
        conn.close()
    finally:
        srv.shutdown()
        srv.server_close()

    views_js = (ROOT / "integrations/dashboard/dashboard-views.js").read_text(encoding="utf-8")
    html = (ROOT / "integrations/dashboard/index.html").read_text(encoding="utf-8")
    assert "innerHTML" not in views_js
    assert 'rel="noopener noreferrer"' in html and "transmission-web-link" in html
