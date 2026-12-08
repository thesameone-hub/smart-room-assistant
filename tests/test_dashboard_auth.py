"""Authenticate backend dashboard paths and enforce OpenWrt router origin/allowlist boundaries."""

import http.client
from pathlib import Path

import pytest

from test_dashboard_backend import backend

ROOT = Path(__file__).resolve().parents[1]
USER = "dashboard-test"
PASSWORD = "synthetic-dashboard-fixture"
AUTH = "Basic " + backend.base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()


def _open_fixture_server():
    overview = backend.Overview(clock=lambda: 1795990000)
    handler = backend.handler_for(overview, USER, PASSWORD, fixture=True)
    server = http.server.HTTPServer(("127.0.0.1", 0), handler)
    return server


@pytest.mark.parametrize("path", [
    "/", "/preview.js", "/dashboard-views.js", "/dashboard-pages.js", "/oled-preview.js",
    "/icons.svg", "/weather-credits.html", "/api/v1/overview", "/api/v1/history/co2",
    "/api/v1/intel", "/api/v1/control/session", "/api/v1/transmission/failures",
])
def test_auth_required_on_static_api_and_session(path):
    from threading import Thread

    with _open_fixture_server() as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            for method in ("GET", "HEAD"):
                conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                try:
                    conn.request(method, path)
                    assert conn.getresponse().status == 401
                finally:
                    conn.close()
        finally:
            server.shutdown()
            thread.join()


def test_host_origin_and_csrf_enforced_on_fixture_routes():
    import json
    from threading import Thread

    with _open_fixture_server() as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            port = server.server_port

            def req(method, path, body=None, auth=AUTH, **headers):
                hdr = {"Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json"}
                if auth:
                    hdr["Authorization"] = auth
                hdr.update(headers)
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
                try:
                    conn.request(method, path, body=None if body is None else json.dumps(body), headers=hdr)
                    resp = conn.getresponse()
                    return resp.status, resp.read()
                finally:
                    conn.close()

            status, raw = req("GET", "/api/v1/control/session")
            assert status == 200
            token = json.loads(raw)["csrf"]
            msg = {"title": "Test", "body": "Body", "duration": 10, "wake": False, "urgent": False}
            assert req("POST", "/api/v1/control/notification", msg, auth=None, **{"X-CGDN1-CSRF": token})[0] == 401
            assert req("POST", "/api/v1/control/notification", msg, Host="outside.invalid", **{"X-CGDN1-CSRF": token})[0] == 403
            assert req("POST", "/api/v1/control/notification", msg, Origin="http://outside.invalid", **{"X-CGDN1-CSRF": token})[0] == 403
            assert req("POST", "/api/v1/control/notification", msg, **{"X-CGDN1-CSRF": "incorrect"})[0] == 403
            assert req("POST", "/api/v1/control/ota", msg, **{"X-CGDN1-CSRF": token})[0] == 405
            assert req("POST", "/api/v1/control/factory_reset", msg, **{"X-CGDN1-CSRF": token})[0] == 405
        finally:
            server.shutdown()
            thread.join()


def test_python_backend_binds_loopback_only_and_router_enforces_origin():
    backend_src = (ROOT / "integrations/dashboard/backend.py").read_text(encoding="utf-8")
    assert 'HTTPServer(("127.0.0.1", args.port)' in backend_src
    http_uc = (ROOT / "integrations/dashboard/router/http.uc").read_text(encoding="utf-8")
    assert "host != expected_host" in http_uc
    assert "origin != expected_origin" in http_uc
    assert "loopback || secure" in http_uc
    assert "HTTP_SEC_FETCH_SITE" in http_uc
    assert "ip[1] != prefix[1]" in http_uc
    init_sh = (ROOT / "integrations/dashboard/router/cgdn1-dashboard.init").read_text(encoding="utf-8")
    assert '-s "$bind:8089"' in init_sh
    assert "tls.crt" in init_sh and "tls.key" in init_sh and "auth.json" in init_sh
    assert '-p "$bind:8089"' not in init_sh
    control_uc = (ROOT / "integrations/dashboard/router/control.uc").read_text(encoding="utf-8")
    for forbidden in ("calibrate_co2", "factory_reset", "boot_other_slot", "reboot", "restart", "ota", "reset_pages"):
        assert f"    {forbidden}:" not in control_uc


def test_router_auth_uc_session_rate_limit_and_http_gating(tmp_path):
    import json
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("node is required for ucode-shim.cjs")
    shim = ROOT / "tests/fixtures/ucode-shim.cjs"
    auth_uc = ROOT / "integrations/dashboard/router/auth.uc"
    http_uc = ROOT / "integrations/dashboard/router/http.uc"
    script = r"""
const fs = require("node:fs");
const path = require("node:path");
const { load } = require(process.argv[1]);
const authPath = process.argv[2];
const httpPath = process.argv[3];
const dashDir = process.argv[4];
const tmp = process.argv[5];

const etcDir = path.join(tmp, "etc");
const sessDir = path.join(tmp, "sessions");
const rlFile = path.join(tmp, "rl.json");
const rlLock = path.join(tmp, "rl.lock");
fs.mkdirSync(etcDir, { recursive: true });
fs.mkdirSync(sessDir, { recursive: true });
const authFile = path.join(etcDir, "auth.json");

let currentStdin = "";
function makeFs() {
  const mapPath = p => {
    if (p === "/etc/cgdn1-dashboard/auth.json") return authFile;
    if (p.startsWith("/tmp/cgdn1-dashboard-control")) {
      const rel = p.slice("/tmp/cgdn1-dashboard-control".length).replace(/^\/+/, "");
      return rel ? path.join(tmp, rel) : tmp;
    }
    if (p.startsWith("/usr/share/cgdn1-dashboard/")) return path.join(dashDir, p.slice("/usr/share/cgdn1-dashboard/".length));
    return p;
  };
  return {
    stat: p => {
      try {
        const s = fs.statSync(mapPath(p));
        return { size: s.size, mtime: Math.floor(s.mtimeMs / 1000), type: s.isDirectory() ? "directory" : "file", mode: s.mode };
      } catch { return null; }
    },
    mkdir: p => { try { fs.mkdirSync(mapPath(p), { recursive: true }); return true; } catch { return false; } },
    readfile: (p, n) => {
      if (p === "/dev/stdin") return currentStdin.slice(0, n || currentStdin.length);
      try { const t = fs.readFileSync(mapPath(p), "utf8"); return n ? t.slice(0, n) : t; } catch { return null; }
    },
    writefile: (p, b) => { try { fs.writeFileSync(mapPath(p), b); return Buffer.byteLength(b, "utf8"); } catch { return null; } },
    rename: (a, b) => { try { fs.renameSync(mapPath(a), mapPath(b)); return true; } catch { return null; } },
    unlink: p => { try { fs.unlinkSync(mapPath(p)); return true; } catch { return null; } },
    lsdir: p => { try { return fs.readdirSync(mapPath(p)); } catch { return null; } },
    open: (p, m = "r") => {
      if (p === "/dev/urandom") {
        const crypto = require("node:crypto");
        return { read: n => crypto.randomBytes(n).toString("latin1"), write: () => 0, close: () => true, lock: () => true };
      }
      try {
        const fd = fs.openSync(mapPath(p), m);
        return { write: s => fs.writeSync(fd, String(s)), close: () => fs.closeSync(fd), lock: () => true };
      } catch { return null; }
    },
    chmod: () => true,
  };
}

const fsys = makeFs();
const a = load(authPath, fsys);

function runHttp(env, stdinBody = "") {
  currentStdin = stdinBody;
  let out = "";
  const extra = {
    ...fsys,
    auth_login_response: a.auth_login_response,
    auth_logout_response: a.auth_logout_response,
    auth_session_check: a.auth_session_check,
    auth_session_response: a.auth_session_response,
    read_auth_config: a.read_auth_config,
    library_response: () => ["200 OK", "application/json", "{}"],
    control_response: () => ["200 OK", "application/json", "{}"],
    action_response: () => ["200 OK", "application/json", "{}"],
    build_intel_snapshot: () => ({}),
    schedule_response: () => ["200 OK", "application/json", "{}"],
    query: () => ({ rows: [], events: [], retention_days: 15 }),
    retention_days: () => 15,
    load_cuts: () => [],
    PAGE_DAYS: 15,
    history_admin: () => ["200 OK", "application/json", "{}"],
    report_view: () => ({}),
    transmission_response: () => ["200 OK", "application/json", "{}"],
    getenv: k => env[k] ?? null,
    print: s => { out += String(s); },
    exit: () => {},
  };
  load(httpPath, extra);
  const idx = out.indexOf("\r\n\r\n");
  return { head: idx >= 0 ? out.slice(0, idx) : out, body: idx >= 0 ? out.slice(idx + 4) : "" };
}

const baseEnv = {
  SERVER_ADDR: "192.0.2.1", REMOTE_ADDR: "192.0.2.2", SERVER_PORT: "8089",
  HTTP_HOST: "192.0.2.1:8089", HTTPS: "on", REQUEST_METHOD: "GET", PATH_INFO: "/"
};

// 1. Unconfigured auth.json -> 503 on every route.
const unconfRoot = runHttp(baseEnv);
const unconfApi = runHttp({ ...baseEnv, PATH_INFO: "/api/v1/overview" });
if (!unconfRoot.head.includes("Status: 503") || !unconfApi.head.includes("Status: 503")) throw new Error("expected 503 when unconfigured");

// 2. Write valid credential.
const salt = "0123456789abcdef0123456789abcdef";
const pass = "correct-horse-battery-staple";
const iter = 10000;
const hash = a.derive_hash(salt, pass, iter);
fs.writeFileSync(authFile, JSON.stringify({ version: 1, username: "admin", salt, iterations: iter, hash }));

// 3. Plain HTTP off-loopback -> 403.
const plainLan = runHttp({ ...baseEnv, HTTPS: "off" });
if (!plainLan.head.includes("Status: 403")) throw new Error("expected 403 on non-loopback HTTP");

// 4. Unauthenticated gating: / -> login.html, /login.js & /style.css -> 200, others -> 401.
const pubRoot = runHttp(baseEnv);
if (!pubRoot.head.includes("Status: 200") || !pubRoot.body.includes("id=\"login-form\"")) throw new Error("expected login.html on /");
if (!runHttp({ ...baseEnv, PATH_INFO: "/login.js" }).head.includes("Status: 200")) throw new Error("expected 200 on /login.js");
if (!runHttp({ ...baseEnv, PATH_INFO: "/style.css" }).head.includes("Status: 200")) throw new Error("expected 200 on /style.css");
for (const p of ["/index.html", "/preview.js", "/api/v1/overview", "/api/v1/auth/session"]) {
  if (!runHttp({ ...baseEnv, PATH_INFO: p }).head.includes("Status: 401")) throw new Error("expected 401 on " + p);
}

// 5. Wrong creds, uniform error, rate limit 429 on 6th.
const buBody = JSON.stringify({ username: "nobody", password: "wrong-password-1" });
const badUnknown = runHttp({
  ...baseEnv, REQUEST_METHOD: "POST", PATH_INFO: "/api/v1/auth/login",
  HTTP_ORIGIN: "https://192.0.2.1:8089", CONTENT_TYPE: "application/json",
  CONTENT_LENGTH: String(buBody.length)
}, buBody);
const bpBody = JSON.stringify({ username: "admin", password: "wrong-password-1" });
const badPass = runHttp({
  ...baseEnv, REQUEST_METHOD: "POST", PATH_INFO: "/api/v1/auth/login",
  HTTP_ORIGIN: "https://192.0.2.1:8089", CONTENT_TYPE: "application/json",
  CONTENT_LENGTH: String(bpBody.length)
}, bpBody);
if (badUnknown.body !== badPass.body || !badPass.head.includes("Status: 401")) throw new Error("expected uniform 401");
for (let i = 0; i < 3; i++) {
  const b = JSON.stringify({ username: "admin", password: "wrong-password-1" });
  runHttp({ ...baseEnv, REQUEST_METHOD: "POST", PATH_INFO: "/api/v1/auth/login", HTTP_ORIGIN: "https://192.0.2.1:8089", CONTENT_TYPE: "application/json", CONTENT_LENGTH: String(b.length) }, b);
}
const b429 = JSON.stringify({ username: "admin", password: "wrong-password-1" });
const limited = runHttp({
  ...baseEnv, REQUEST_METHOD: "POST", PATH_INFO: "/api/v1/auth/login",
  HTTP_ORIGIN: "https://192.0.2.1:8089", CONTENT_TYPE: "application/json", CONTENT_LENGTH: String(b429.length)
}, b429);
if (!limited.head.includes("Status: 429") || !limited.head.includes("Retry-After:")) throw new Error("expected 429 + Retry-After");

// 6. Good login from another peer -> hashed session file + Secure cookie, authenticated index/session, logout.
const goodBody = JSON.stringify({ username: "admin", password: pass });
const loginRes = runHttp({
  ...baseEnv, REMOTE_ADDR: "192.0.2.99", REQUEST_METHOD: "POST", PATH_INFO: "/api/v1/auth/login",
  HTTP_ORIGIN: "https://192.0.2.1:8089", CONTENT_TYPE: "application/json", CONTENT_LENGTH: String(goodBody.length)
}, goodBody);
if (!loginRes.head.includes("Status: 200") || !loginRes.head.includes("; HttpOnly; SameSite=Strict;") || !loginRes.head.includes("; Secure"))
  throw new Error("expected 200 with hardened Set-Cookie");
const tok = loginRes.head.match(/cgdn1_session=([0-9a-f]{64})/)[1];
if (fs.existsSync(path.join(sessDir, tok))) throw new Error("plaintext token must not exist on disk");

const authedEnv = { ...baseEnv, REMOTE_ADDR: "192.0.2.99", HTTP_COOKIE: "cgdn1_session=" + tok };
if (!runHttp({ ...authedEnv, PATH_INFO: "/api/v1/auth/session" }).body.includes("\"authenticated\":true"))
  throw new Error("expected authenticated session");
if (!runHttp(authedEnv).body.includes("id=\"auth-logout\""))
  throw new Error("expected index.html with logout button");

const logoutRes = runHttp({ ...authedEnv, REQUEST_METHOD: "POST", PATH_INFO: "/api/v1/auth/logout", HTTP_ORIGIN: "https://192.0.2.1:8089" });
if (!logoutRes.head.includes("Status: 200") || !logoutRes.head.includes("Max-Age=0")) throw new Error("expected logout clearing cookie");
if (!runHttp({ ...authedEnv, PATH_INFO: "/api/v1/auth/session" }).head.includes("Status: 401")) throw new Error("expected invalidated session");

console.log("ROUTER_AUTH_SHIM_OK");
"""
    proc = subprocess.run(
        [node, "-e", script, str(shim), str(auth_uc), str(http_uc), str(ROOT / "integrations/dashboard"), str(tmp_path)],
        capture_output=True, text=True, check=True,
    )
    assert "ROUTER_AUTH_SHIM_OK" in proc.stdout
