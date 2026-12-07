# Set up the local dashboard

The browser dashboard runs in two host modes sharing a unified frontend (`integrations/dashboard/`) and bounded operation allowlist.

> **Important regressions since public `v0.4.0`:**
> - **Python host (`backend.py`) is read-only on live MQTT data:** Public `v0.4.0` included a live MQTT `ControlGateway` plus TLS and non-loopback listener options. In `v1.0.0-rc3`, `backend.py` enforces loopback bind (`127.0.0.1`) with HTTP Basic Auth and serves live MQTT data read-only (interactive POST controls work only in `--fixture` demo mode).
> - **OpenWrt Router CGI (`router/http.uc` + `control.uc`) has no HTTP login:** Public `v0.4.0` required `REMOTE_USER` authentication plus HTTPS in `router/http.uc`. In `v1.0.0-rc3`, the experimental OpenWrt gateway has **no user login** — any client on the same `/24` LAN subnet that passes origin/CSRF checks can control the monitor through it. Never expose it outside a trusted private LAN without an authenticating HTTPS reverse proxy ([SECURITY.md](../SECURITY.md)).

Two host modes exist:

1. **Python host (`integrations/dashboard/backend.py`):** Loopback-bound HTTP Basic Auth server (`127.0.0.1:8768`). Read-only over live MQTT (`GET`/`HEAD` telemetry, charts, insights); interactive in `--fixture` demo mode.
2. **OpenWrt router CGI (`integrations/dashboard/router/http.uc` + `control.uc`, experimental):** Runs under `uhttpd` on a local OpenWrt router and provides full MQTT device control (`profile_apply`, `productivity`, display/lighting/settings, notifications, history, downloads ack) within the `/24` LAN subnet.

To explore the UI with sample data first, start with the [browser demo](../README.md#try-the-dashboard-demo-no-device-needed).

## Connect with Python host (`backend.py`)

1. Run the Connected firmware (`cgdn1_prod_mqtt.yaml`) and have a working local MQTT broker. Install dependencies from `requirements.txt`.
2. Copy [the dashboard example](../examples/dashboard.example.json) to a private location outside the repository. Set `dashboard.username` and `dashboard.password` (at least 16 characters), and fill in `mqtt.broker`, `mqtt.port`, and scoped broker credentials (see [broker ACL example](../integrations/dashboard/mosquitto-dashboard.acl.example)).
3. Start the dashboard from the repository root:

   ```text
   python integrations/dashboard/backend.py --config PATH_TO_PRIVATE_CONFIG
   ```

4. Open `http://127.0.0.1:8768` on the host and sign in. Check indoor readings on **Home**, outdoor context on **Weather**, and connectivity on **System health**.

## OpenWrt experimental CGI (`integrations/dashboard/router/`)

The OpenWrt scripts (`router/http.uc`, `control.uc`, `collect.uc`, `collector.sh`, `cgdn1-dashboard.init`) are tailored to the maintainer's OpenWrt layout (`uhttpd`, `ucode`, `/usr/share/cgdn1-dashboard`, `/etc/cgdn1-*`). Review every path, ACL, and network assumption before deploying on another router.

## Control contract & validation

The OpenWrt control gateway (`router/control.uc`) accepts only an allow-list of operations with bounded fields, enforces the 512-byte MQTT payload limit and origin/CSRF checks, and processes one command at a time (a second request gets `429 busy`). These checks are not a login. There is no installer for the Router adapter. Maintenance operations (`calibrate_co2`, reboot, Safe Mode, OTA slot switch, `factory_reset`) are intentionally excluded from dashboard control and remain restricted to the authenticated embedded device Web UI or native OTA.

Offline tests cover Python HTTP Basic Auth/route checks, OpenWrt `control.uc` allowlists via Node, and synthetic desktop/mobile browser behavior. See [Testing](TESTING.md).
