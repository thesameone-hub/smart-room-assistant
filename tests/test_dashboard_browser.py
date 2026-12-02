"""Run the nine-view Playwright 0.1.25 test against loopback fixture data."""

import argparse
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser-path", type=Path)
    args = parser.parse_args()
    cli = shutil.which("playwright-cli") or shutil.which("playwright-cli.cmd")
    if not cli or subprocess.check_output([cli, "--version"], text=True).strip() != "0.1.25":
        parser.error("Playwright CLI 0.1.25 is required")
    with socket.socket() as address:
        address.bind(("127.0.0.1", 0))
        port = address.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    user = "dashboard-test"
    password = "fixture-" + uuid.uuid4().hex
    session = "sra-fixture-" + uuid.uuid4().hex[:10]
    with tempfile.TemporaryDirectory(prefix="sra-browser-") as directory:
        scratch = Path(directory)
        private = scratch / "dashboard.json"
        private.write_text(json.dumps({"dashboard": {"username": user, "password": password}}), encoding="utf-8")
        browser = {
            "isolated": True,
            "launchOptions": {"args": ["--disable-background-networking", "--disable-component-update", "--no-first-run"]},
            "contextOptions": {"httpCredentials": {"username": user, "password": password}},
        }
        if args.browser_path:
            browser["launchOptions"]["executablePath"] = str(args.browser_path.resolve(strict=True))
        else:
            browser["browserName"] = "chromium"
        options = {"browser": browser, "network": {"allowedOrigins": [origin]}, "outputDir": "artifacts"}
        config = scratch / "browser.json"
        config.write_text(json.dumps(options), encoding="utf-8")
        script = (ROOT / "tests/fixtures/dashboard-browser.js").read_text(encoding="utf-8")
        (scratch / "verify.js").write_text(script, encoding="utf-8")
        environment = os.environ | {"PWTEST_DAEMON_SESSION_DIR": str(scratch / "sessions")}
        server = subprocess.Popen([
            sys.executable, str(ROOT / "integrations/dashboard/backend.py"),
            "--config", str(private), "--fixture", str(ROOT / "tests/fixtures/dashboard-overview.json"),
            "--port", str(port),
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(30):
                if server.poll() is not None:
                    raise RuntimeError("fixture dashboard did not start")
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
                try:
                    connection.request("GET", "/")
                    if connection.getresponse().status == 401:
                        break
                except OSError:
                    time.sleep(0.1)
                finally:
                    connection.close()
            else:
                raise RuntimeError("fixture dashboard failed its authentication probe")
            base = [cli, f"-s={session}"]
            try:
                subprocess.run([*base, "open", origin + "/", "--config", "browser.json"], cwd=scratch,
                               env=environment, check=True, timeout=45)
                subprocess.run([*base, "run-code", "--filename", "verify.js"], cwd=scratch,
                               env=environment, check=True, timeout=45)
            finally:
                subprocess.run([*base, "close"], cwd=scratch, env=environment, timeout=15)
        finally:
            server.terminate()
            server.wait(timeout=10)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
