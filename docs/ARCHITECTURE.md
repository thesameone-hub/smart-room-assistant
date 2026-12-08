# Architecture

Standalone firmware (`cgdn1_prod.yaml`) reads indoor sensors, compensates temperature and humidity, evaluates local advice, and renders the 160x128 OLED. It also manages touch, LED, power, clock, and display preferences. The embedded device Web UI (HTTP Digest Auth, `:80`) and encrypted ESPHome native API (`:6053`) are available on the local network.

```mermaid
flowchart LR
    Device["CGDN1 firmware"]
    Embedded["Embedded Web UI (Digest Auth)"]
    HA["Home Assistant (Encrypted Native API)"]
    Broker["MQTT broker (Connected)"]
    PyDash["Python dashboard (backend.py, Loopback Basic Auth)"]
    RouterDash["OpenWrt Router dashboard (Experimental, HTTPS Session Login)"]
    Publishers["Weather and infrastructure publishers"]
    Device --- Embedded
    Device <-->|"Noise API (:6053)"| HA
    Device <-->|"Telemetry and bounded controls"| Broker
    Broker <--> PyDash
    Broker <--> RouterDash
    Publishers -->|"Optional data feeds"| Broker
```

## How Connected works

- The Connected build (`cgdn1_prod_mqtt.yaml` + `packages/prod_mqtt.yaml`) adds an MQTT adapter to the same firmware. It publishes indoor telemetry and status, receives allowed controls (`<= 512 B` JSON), and returns a device result for each request.
- `integrations/dashboard/backend.py` provides a loopback (`127.0.0.1:8768`) HTTP Basic Auth host dashboard with a failed-login limiter; it is read-only over live MQTT telemetry and supports interactive controls only in `--fixture` demo mode.
- The experimental OpenWrt adapter (`integrations/dashboard/router/http.uc` + `control.uc`) shares the frontend and enforces server-side HTTPS session authentication (`set_password.sh` -> `/etc/cgdn1-dashboard/auth.json`, `/etc/cgdn1-dashboard/tls.crt` + `tls.key`, port `8089`), rate-limited login, and same-`/24` LAN, `Host`, `Origin`, and CSRF checks alongside its bounded operation allowlist.
- Optional weather and infrastructure publishers supply outdoor context (`home/outdoor/*`) and host status (`home/infra/*`). Firmware and dashboard treat missing or expired feeds as unavailable.
- The embedded Web UI serves device diagnostics and permitted maintenance directly. Native OTA uses the existing bootloader and partition layout. See [Dashboard](DASHBOARD.md), [Configuration](CONFIGURATION.md), and [Recovery](OTA_AND_RECOVERY.md).

## Design constraints

Keep OLED page IDs compatible with saved settings (`18` built-in pages `0..17` plus `2` volatile custom slots `18..19`). Centralized protection (`OledProtectionEngine`) applies to the shared framebuffer and panel transforms. The control contract preserves request/result correlation, bounds and expiry, and reconnects without replaying earlier writes.

The public builds preserve the original partitions and bootloader and include NVS and factory-data guards (`cgdn1_boot`) plus RTC-backed Safe Mode. Build checks enforce an image limit of `0x1E0000` bytes, at most `8` segments, an IRAM limit below `0x400A0000`, and at most `24` restored NVS preference keys. See [Testing](TESTING.md) for the commands and the limits of the evidence.
