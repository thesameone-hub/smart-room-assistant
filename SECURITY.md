# Security policy

## Supported versions

| Version | Security fixes |
|---|---|
| `main` and the latest `v1.0.0` release candidate (currently `v1.0.0-rc3`, pre-release) | Yes, as best effort |
| `v0.4.0-preview` and earlier | No; update to the latest candidate |

This is a source-only, pre-release hobby project. There are no prebuilt binaries, no response-time guarantee and no
bug bounty. Fixes are published as source changes.

## Reporting a vulnerability

Report privately through GitHub: open the repository's **Security** tab and choose **Report a vulnerability**
([private report form](https://github.com/thesameone-hub/smart-room-assistant/security/advisories/new)). Do not open a
public issue for a suspected vulnerability. Include the affected version or commit, the component (firmware, Python
host or Router dashboard) and steps to reproduce with synthetic data.

## Handling sensitive data

Never publish credentials, coordinates, personalized firmware, flash/NVS backups, TLS private keys, or identifiable infrastructure logs. Public CI has no personal credentials/source checkout or hardware connectivity.

## Security boundaries

- **Device protocols:** Embedded Web UI requires configured HTTP Digest auth; Native API encryption (`api_key`) and OTA auth stay enabled. Plain MQTT (`:1883`) and HTTP Digest (`:80`) are not confidential transport; keep them on trusted local network segments and never expose the device or broker directly to WAN.
- **Python host (`integrations/dashboard/backend.py`):** Binds `127.0.0.1` loopback only with HTTP Basic Auth and a failed-login limiter; live MQTT mode is strictly read-only (`GET`/`HEAD` telemetry and charts).
- **OpenWrt Router dashboard (`integrations/dashboard/router/`):** Requires operator-provisioned credentials via `set_password.sh` (minimum `12` characters, salted iterated SHA-256 in `/etc/cgdn1-dashboard/auth.json`, requires `ucode-mod-digest`) and HTTPS on port `8089` (`/etc/cgdn1-dashboard/tls.crt` and `tls.key`); plain HTTP is permitted on loopback only. Sessions are RAM-only with `HttpOnly; SameSite=Strict; Secure` cookies (`12 h` absolute, `1 h` idle expiry) and login rate limiting (`5` per `5` minutes per address plus a global cap). Rerunning `set_password.sh` over SSH recovers access and signs out all active sessions. Same-`/24`, `Host`, `Origin`, and CSRF checks do not replace authentication. Never expose port `8089` to the internet.
- **Allowlisted control:** Maintenance, firmware upload, CO2 calibration, reboot, Safe Mode, slot switching, arbitrary MQTT publish, and shell execution are rejected server-side by the dashboard control contract.

Preserve flash/NVS guards; early invalid firmware may have no wireless recovery. Weather is opt-in and transmits location. Static tests do not establish complete deployed security; runtime evidence must be stated separately.
