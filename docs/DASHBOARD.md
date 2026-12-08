# Set up the local dashboard

The browser dashboard runs in two host modes sharing a unified frontend (`integrations/dashboard/`) and bounded operation allowlist.

Two host modes exist:

1. **Python host (`integrations/dashboard/backend.py`):** Loopback-only (`127.0.0.1:8768`) HTTP Basic Auth server with a failed-login rate limiter (`5` failures per `300 s` window per address). Serves live MQTT telemetry **read-only** (`GET`/`HEAD` telemetry, charts, insights); interactive POST actions work only in `--fixture` demo mode. V0.4's control gateway covered a much smaller operation set than `v1.0.0-rc3`'s expanded controls (profiles, threshold rules, custom layouts, page timing/pinning, productivity, notifications, history management, download acks), and live MQTT control is not restored in `backend.py` in this release.
2. **OpenWrt router CGI (`integrations/dashboard/router/http.uc` + `control.uc`, experimental):** Runs under `uhttpd` on an OpenWrt router with HTTPS and server-side session authentication, and implements the full live MQTT control contract within the `/24` LAN subnet.

To explore the UI with sample data first, start with the [browser demo](../README.md#try-the-dashboard-demo-no-device-needed).

## Connect with Python host (`backend.py`)

1. Run the Connected firmware (`cgdn1_prod_mqtt.yaml`) and have a working local MQTT broker. Install dependencies from `requirements.txt`.
2. Copy [the dashboard example](../examples/dashboard.example.json) to a private location outside the repository. Set `dashboard.username` and `dashboard.password` (at least `16` characters), and fill in `mqtt.broker`, `mqtt.port`, and scoped broker credentials (see [broker ACL example](../integrations/dashboard/mosquitto-dashboard.acl.example)). Note that `backend.py` binds `127.0.0.1` only (ignoring `bind`, `tls_cert`, `tls_key`, `base_url`, and `device_namespace` fields) and reads the default `cgdn1/...` namespace.
3. Start the dashboard from the repository root:

   ```text
   python integrations/dashboard/backend.py --config PATH_TO_PRIVATE_CONFIG
   ```

4. Open `http://127.0.0.1:8768` on the host and sign in. Check indoor readings on **Home**, outdoor context on **Weather**, and connectivity on **System health**.

## OpenWrt experimental CGI (`integrations/dashboard/router/`)

The OpenWrt scripts (`router/http.uc`, `control.uc`, `collect.uc`, `collector.sh`, `cgdn1-dashboard.init`, `set_password.sh`) are tailored to one OpenWrt layout (`uhttpd`, `ucode`, `ucode-mod-digest`, `/usr/share/cgdn1-dashboard`, `/etc/cgdn1-*`). **There is no automated installer.** Review every path, ACL, and network assumption before deploying on another router.

### Prerequisites and manual installation

1. **Install required router packages:** `uhttpd`, `ucode`, `ucode-mod-fs`, `ucode-mod-digest`, a `uhttpd` TLS library (such as `libustream-mbedtls`), and `mosquitto` broker plus clients (`mosquitto_sub`, `mosquitto_pub`).
2. **Create two service accounts and groups** (OpenWrt's own helper functions, run as `root`):

   ```sh
   . /lib/functions.sh
   for account in cgdn1-dashboard cgdn1-dashfeed; do
       gid=$(group_add_next "$account")
       user_exists "$account" || user_add "$account" "" "$gid"
   done
   ```

   `cgdn1-dashboard` runs `uhttpd` / CGI; `cgdn1-dashfeed` runs the collector (`collector.sh`).
3. **Verify router network assumptions (`cgdn1-dashboard.init`):** The service refuses to start unless `/tmp` is `tmpfs` and the OpenWrt `lan` interface is `up` on `l3_device` `br-lan` with an IPv4 `/24` address.
4. **Copy web assets and router scripts.** First copy `integrations/dashboard/` from your checkout to `/tmp/cgdn1-src` on the router. Files must have Unix (LF) line endings; a Windows checkout with automatic CRLF conversion will not run. Only the CGI script goes under `www/`, the web server's document root, so that every request passes the login check.

   ```sh
   SRC=/tmp/cgdn1-src
   APP=/usr/share/cgdn1-dashboard
   mkdir -p "$APP/router" "$APP/www/cgi-bin"
   cp "$SRC"/*.html "$SRC"/*.js "$SRC"/style.css "$SRC"/icons.svg "$APP/"
   cp "$SRC"/router/*.uc "$SRC"/router/*.sh "$APP/router/"
   cp "$SRC"/router/dashboard.cgi "$APP/www/cgi-bin/dashboard"
   cp "$SRC"/router/cgdn1-dashboard.init /etc/init.d/cgdn1-dashboard
   chmod 0755 "$APP" "$APP/router" "$APP/www" "$APP/www/cgi-bin"
   chmod 0644 "$APP"/*.html "$APP"/*.js "$APP"/style.css "$APP"/icons.svg "$APP"/router/*.uc
   chmod 0755 "$APP"/router/*.sh "$APP/www/cgi-bin/dashboard" /etc/init.d/cgdn1-dashboard
   ```
5. **Create TLS certificate and private key (on a PC):** OpenWrt typically lacks `openssl` by default, so generate a PEM certificate and key on a PC (or issue one from a local CA) with Subject Alternative Names matching your router's LAN IP or local hostname, then import the certificate or CA into your browser/OS trust store:

   ```sh
   openssl req -x509 -newkey rsa:2048 -sha256 -days 825 -nodes \
     -keyout tls.key -out tls.crt \
     -subj "/CN=cgdn1-dashboard.local" \
     -addext "subjectAltName=IP:192.0.2.1,DNS:cgdn1-dashboard.local"
   ```

   *(Replace `192.0.2.1` and `cgdn1-dashboard.local` with your router's LAN IP and hostname.)* Copy `tls.crt` and `tls.key` to `/tmp/cgdn1-src` on the router, then install them so `uhttpd` running as `cgdn1-dashboard` can read them while other unprivileged accounts cannot:

   ```sh
   mkdir -p /etc/cgdn1-dashboard
   chmod 0755 /etc/cgdn1-dashboard
   mv /tmp/cgdn1-src/tls.crt /tmp/cgdn1-src/tls.key /etc/cgdn1-dashboard/
   chown root:cgdn1-dashboard /etc/cgdn1-dashboard/tls.crt /etc/cgdn1-dashboard/tls.key
   chmod 0640 /etc/cgdn1-dashboard/tls.crt /etc/cgdn1-dashboard/tls.key
   ```

   Keep `/etc/cgdn1-dashboard` mode `0755` so the `cgdn1-dashfeed` collector user can read its files there (`mosquitto_sub` config, `forecast-enabled`, `infra-enabled`, and `history.json`). Never use `0600` on `tls.key`, or `uhttpd` running as `cgdn1-dashboard` cannot read it.
6. **Create operator credentials (`set_password.sh`):** Run `set_password.sh` over SSH as `root` (pass `-u USERNAME` to change from `admin`; passwords must be `12`–`128` printable characters, no defaults):

   ```sh
   sh /usr/share/cgdn1-dashboard/router/set_password.sh
   ```

   This writes `/etc/cgdn1-dashboard/auth.json` atomically (`root:cgdn1-dashboard`, mode `0640`) with a salted iterated SHA-256 hash and clears active sessions.
7. **Configure MQTT clients and control.** The scripts talk to a broker on the router itself (`127.0.0.1`). A client config file holds one option per line, for example `-u <broker-user>` and `-P <broker-password>`.
   - Read-only monitoring: put the collector's credentials in `/etc/cgdn1-dashboard/mosquitto_sub`, readable by `cgdn1-dashfeed` (for example `root:cgdn1-dashfeed`, mode `0640`). Optionally create `/etc/cgdn1-dashboard/forecast-enabled` or `/etc/cgdn1-dashboard/infra-enabled`.
   - Live control (optional; leave it off until you want it): create `/etc/cgdn1-dashboard-control/` with `mosquitto_pub` and `mosquitto_sub` client configs readable by `cgdn1-dashboard`, then create `/etc/cgdn1-dashboard-control/enabled`.
   - Productivity scheduling (optional): `/etc/cgdn1-productivity/enabled` (containing `1`) and `/etc/cgdn1-productivity/mqtt/mosquitto_pub`, owned by `cgdn1-dashboard`.
   - Merge the broker ACL rules you need (see `router/history.acl`, `router/productivity.acl` and `integrations/dashboard/mosquitto-dashboard.acl.example`). The service creates its other directories itself.
8. **Enable and start the service:**

   ```sh
   /etc/init.d/cgdn1-dashboard enable
   /etc/init.d/cgdn1-dashboard start
   ```

   Open `https://<router-lan-ip>:8089/` in your browser and sign in. Never expose port `8089` to the internet.

### Removal

Back up `/etc/cgdn1-history`, `/etc/cgdn1-productivity` and `/etc/cgdn1-dashboard-state` first if you want to keep report settings, schedules, saved presets or download acknowledgements. Then, as `root`:

```sh
/etc/init.d/cgdn1-dashboard stop
/etc/init.d/cgdn1-dashboard disable
rm -f /etc/init.d/cgdn1-dashboard
rm -rf /usr/share/cgdn1-dashboard /tmp/cgdn1-dashboard /tmp/cgdn1-dashboard-control /tmp/cgdn1-history-restore /tmp/cgdn1-src
rm -rf /etc/cgdn1-dashboard /etc/cgdn1-dashboard-control /etc/cgdn1-dashboard-state /etc/cgdn1-history /etc/cgdn1-productivity
sed -i -e '/^cgdn1-dashboard:/d' -e '/^cgdn1-dashfeed:/d' /etc/passwd /etc/group /etc/shadow
```

Remove the broker accounts and ACL lines you added, and delete the certificate from your browser or OS trust store. Packages and any history archive on a USB drive are left in place.

### Authentication behavior and recovery

- **Sessions and rate limiting:** Login sets an `HttpOnly; SameSite=Strict; Secure` `cgdn1_session` cookie backed by RAM files in `/tmp/cgdn1-dashboard-control/sessions/` (`0700`, max `8` active sessions, `12 h` absolute and `1 h` idle lifetime; an open polling tab keeps the session alive). Failed logins trigger per-IP (`5` failures in `5` minutes) and global (`30` failures in `5` minutes across all clients) rate limits returning `429 Retry-After`.
- **Warning on global lockout:** Because the global `30`-failure cap covers all client addresses combined, repeated automated failures can temporarily lock out legitimate logins for up to `5` minutes until the window expires, the rate-limit file is removed, or `cgdn1-dashboard` restarts.
- **Recovery commands (over SSH as `root`):**

  ```sh
  # Reset operator password and immediately clear all active sessions:
  sh /usr/share/cgdn1-dashboard/router/set_password.sh

  # Clear active login rate-limit lockouts immediately:
  rm -f /tmp/cgdn1-dashboard-control/auth-ratelimit.json

  # Invalidate all active browser sessions immediately:
  rm -f /tmp/cgdn1-dashboard-control/sessions/*
  ```

### CLI display-settings snapshot tool (`tools/cgdn1_display_settings.py`)

`tools/cgdn1_display_settings.py` (documented for upgrade snapshots and rollback staging in [OLED Page Manager](OLED_PAGE_MANAGER.md)) authenticates against the Router dashboard using environment variables:

- `CGDN1_DASHBOARD_USER`: operator username
- `CGDN1_DASHBOARD_PASSWORD`: operator password
- `CGDN1_DASHBOARD_CA`: optional path to a PEM CA or self-signed certificate bundle for HTTPS verification

When `CGDN1_DASHBOARD_PASSWORD` (or password argument) is set, the tool refuses plain `http://` origins for non-loopback hosts (`dashboard credentials require an https origin`), signs in over `POST /api/v1/auth/login`, runs the capture probe with the session cookie and CSRF token, and logs out afterward.

## Control contract and validation

The OpenWrt control gateway (`router/control.uc`) requires a valid authenticated session plus same-`/24` subnet, `Host`, `Origin` and `Referer` checks (`uhttpd` does not pass `Sec-Fetch-Site` to CGI scripts, so cross-site protection rests on these and the `SameSite=Strict` cookie), accepts only an allowlist of operations with bounded fields, enforces the `512`-byte MQTT payload limit, and processes one command at a time (a second request gets `429 busy`). Maintenance operations (`calibrate_co2`, reboot, Safe Mode, OTA slot switch, `factory_reset`) are intentionally excluded from dashboard control and remain restricted to the authenticated embedded device Web UI or native OTA.

Offline tests cover Python HTTP Basic Auth/route checks, OpenWrt `control.uc` allowlists via Node, and native OpenWrt auth/session/TLS/rate-limit fixtures. See [Testing](TESTING.md).
