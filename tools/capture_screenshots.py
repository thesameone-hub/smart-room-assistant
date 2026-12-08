"""Capture deterministic desktop and mobile dashboard screenshots using Playwright CLI 0.1.25.

Serves integrations/dashboard statically on an ephemeral loopback port and runs
tools/screenshot_views.js with frozen timestamps and synthetic /api/** fixtures.
Requires Playwright CLI 0.1.25 and a Chromium binary (neither needed unless running this tool).
"""
from __future__ import annotations

import argparse
from functools import partial
import http.client
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_DIR = ROOT / "integrations" / "dashboard"
VIEWS_SCRIPT = ROOT / "tools" / "screenshot_views.js"
DEFAULT_OUTPUT_DIR = ROOT / "docs" / "screenshots" / "dashboard-demo"


class QuietStaticHandler(SimpleHTTPRequestHandler):
    """Serve integrations/dashboard static files read-only without noisy connection aborts."""

    def log_message(self, format: str, *args) -> None:
        return

    def handle(self) -> None:
        try:
            super().handle()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass


class QuietHTTPServer(ThreadingHTTPServer):
    """Suppress harmless socket disconnect tracebacks during headless browser navigation."""

    def handle_error(self, request, client_address) -> None:
        _, exc, _ = os.sys.exc_info() if hasattr(os, "sys") else __import__("sys").exc_info()
        if isinstance(exc, (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _wait_ready(port: int) -> None:
    for _ in range(40):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        try:
            conn.request("GET", "/")
            if conn.getresponse().status == 200:
                return
        except OSError:
            time.sleep(0.1)
        finally:
            conn.close()
    raise RuntimeError("Static dashboard server did not respond on loopback")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--browser-path",
        type=Path,
        default=None,
        help="Optional path to a Chromium/Chrome executable (defaults to playwright-cli's bundled Chromium).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"Directory for captured PNGs (default: {DEFAULT_OUTPUT_DIR}).",
    )
    parser.add_argument("--port", type=int, default=0, help="Loopback port (0 selects a free port).")
    args = parser.parse_args()

    cli = shutil.which("playwright-cli") or shutil.which("playwright-cli.cmd")
    if not cli:
        parser.error("playwright-cli 0.1.25 is required on PATH")
    version = subprocess.check_output([cli, "--version"], text=True).strip()
    if version != "0.1.25":
        parser.error(f"Playwright CLI 0.1.25 is required (found {version})")
    if not VIEWS_SCRIPT.is_file():
        parser.error(f"Missing screenshot runner script: {VIEWS_SCRIPT}")

    port = args.port or _pick_free_port()
    origin = f"http://127.0.0.1:{port}"
    out_dir = args.output_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    session = "sra-shots-" + uuid.uuid4().hex[:10]

    handler = partial(QuietStaticHandler, directory=str(DASHBOARD_DIR))
    server = QuietHTTPServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
    thread.start()

    try:
        _wait_ready(port)
        with tempfile.TemporaryDirectory(prefix="sra-screenshots-") as tmp:
            scratch = Path(tmp)
            browser: dict[str, object] = {
                "isolated": True,
                "launchOptions": {
                    "args": [
                        "--disable-background-networking",
                        "--disable-component-update",
                        "--no-first-run",
                    ]
                },
                "contextOptions": {
                    "timezoneId": "UTC",
                    "locale": "en-US",
                },
            }
            if args.browser_path:
                browser["launchOptions"]["executablePath"] = str(args.browser_path.resolve(strict=True))  # type: ignore[index]
            else:
                browser["browserName"] = "chromium"

            config_file = scratch / "browser.json"
            config_file.write_text(
                json.dumps({
                    "browser": browser,
                    "network": {"allowedOrigins": [origin]},
                    "outputDir": "artifacts",
                }),
                encoding="utf-8",
            )
            script_copy = scratch / "screenshot_views.js"
            script_copy.write_text(VIEWS_SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")

            env = os.environ | {"PWTEST_DAEMON_SESSION_DIR": str(scratch / "sessions")}
            base = [cli, f"-s={session}"]
            try:
                subprocess.run(
                    [*base, "open", f"{origin}/#overview", "--config", "browser.json"],
                    cwd=scratch,
                    env=env,
                    check=True,
                    timeout=60,
                )
                subprocess.run(
                    [*base, "run-code", "--filename", script_copy.name],
                    cwd=scratch,
                    env=env,
                    check=True,
                    timeout=240,
                )
            finally:
                subprocess.run(
                    [*base, "close"],
                    cwd=scratch,
                    env=env,
                    check=False,
                    timeout=20,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )

            copied = 0
            for candidate_dir in (scratch, scratch / "artifacts"):
                if not candidate_dir.is_dir():
                    continue
                for png in sorted(candidate_dir.glob("*.png")):
                    shutil.copy2(png, out_dir / png.name)
                    copied += 1
            if copied == 0:
                raise RuntimeError("No PNG files were written by screenshot_views.js")
            print(f"Captured {copied} screenshots in {out_dir}")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
