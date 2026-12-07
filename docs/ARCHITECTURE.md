# Architecture

Standalone firmware reads indoor sensors, compensates temperature and humidity, evaluates local advice, and renders the 160×128 OLED. It also manages touch, LED, power, clock, and display preferences. The embedded device Web UI and native ESPHome API are available on the local network.

```mermaid
flowchart LR
    Device["CGDN1 firmware"]
    Embedded["Embedded Web UI"]
    Broker["MQTT broker"]
    Dashboard["Python dashboard"]
    Publishers["Weather and infrastructure publishers"]
    Device --- Embedded
    Device <-->|"Telemetry and bounded controls"| Broker
    Broker <--> Dashboard
    Publishers -->|"Optional data feeds"| Broker
```

## How Connected works

- The Connected build adds an MQTT adapter to the same firmware. It publishes indoor telemetry and status, receives allowed controls, and returns a device result for each request.
- `integrations/dashboard/backend.py` provides a loopback HTTP Basic Auth host dashboard (read-only over live MQTT telemetry; interactive in fixture demo mode). The experimental OpenWrt adapter (`integrations/dashboard/router/http.uc` + `control.uc`) shares the frontend and has its own bounded operation allow-list, over local `/24` LAN + origin/CSRF checks without HTTP login.
- Optional weather and infrastructure publishers supply outdoor context (`home/outdoor/*`) and host status (`home/infra/*`). Firmware and dashboard treat missing or expired feeds as unavailable.
- The embedded Web UI serves device diagnostics and permitted maintenance directly. Native OTA uses the existing bootloader and partition layout. See [Dashboard](DASHBOARD.md), [Configuration](CONFIGURATION.md) and [Recovery](OTA_AND_RECOVERY.md).

## Design constraints

Keep OLED page IDs compatible with saved settings. Centralized protection applies to the shared framebuffer and panel transforms. The control contract preserves request/result correlation, bounds and expiry, and reconnects without replaying earlier writes.

The public builds preserve the original partitions and bootloader and include NVS and factory-data guards plus RTC-backed Safe Mode. Build checks enforce an image limit of 0x1E0000 bytes, at most eight segments, an IRAM limit below 0x400A0000, and at most 24 preference keys. See [Testing](TESTING.md) for the commands and the limits of the evidence.
