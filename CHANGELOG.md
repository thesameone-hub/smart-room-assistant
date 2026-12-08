# Changelog

This file records public source milestones. See [the `v1.0.0-rc3` release note](releases/v1.0.0-rc3.md) and [the roadmap](ROADMAP.md) for current release-candidate scope and stability criteria.

## 1.0.0-rc3 pre-release

- **Intelligence & automation:** Added on-device CO2 and PM2.5 trend rates, threshold ETA warnings, outdoor-aware ventilation guidance, manual action tracking, 8 room profile slots, and an 8-slot rule engine (zero rules / disabled by default).
- Router dashboard: the sign-in card is centred instead of squeezed into the sidebar column, and missing TLS or password files now stop only the web server, not collection, history or reminders.
- **OLED appearance, font profiles & forecast credit:** Added 4-bpp grayscale bitmap typography (`Inter`, `Atkinson Hyperlegible Next`, `IBM Plex Mono`) with 1-bpp fallback, 18 built-in pages plus 2 custom widget layouts, per-page timing/pinning, Clock summary footers, smart page dismissal and 5-minute snooze, adaptive pixel shifting, and Open-Meteo / CAMS credits on OLED screens showing publisher data (normal text or a small tag) and next to outdoor data in the dashboard.
- **Productivity suite:** Added three countdown timers, a lap stopwatch, focus cycles, and optional connected scheduled reminders/visual alarms.
- **History & reporting:** Added rolling 24-hour RAM trends, optional half-hour/day OpenWrt archive persistence (`ram`, `awake`, or `daily`), daily and overnight reports, CSV/JSON exports, and category deletion. (Note: in `packages/prod_mqtt.yaml`, device-side `telemetry/history` publishing for `rule` and `profile` events currently sits inside the disabled-by-default `daily_briefing_hour` check.)
- **Dashboard shell & authentication:** Consolidated navigation into 8 destinations (`Home`, `History`, `Activity`, `Screens`, `Display`, `Lighting`, `System health`, `Settings`) and added Transmission failed-download acknowledgement. `v0.4.0`'s Router gateway relied on web-server authentication over HTTPS; this release's experimental gateway has its own sign-in page, server-side sessions, logout and login rate limiting over HTTPS (`port 8089`, `set_password.sh`). `backend.py` keeps loopback HTTP Basic Auth, adds a failed-login limiter, and is now read-only on live MQTT because the control surface is much larger than `v0.4.0`'s.
- **Router script fixes:** Added the forecast helper (`integrations/weather/cgdn1-forecast.uc`, installed as `/usr/libexec/cgdn1-forecast.uc`) that `cgdn1-weather.sh` calls, and fixed the backup, NAS, network and Transmission collectors so they run under native `ucode` (broker settings were used before being declared; the network collector did not read them at all).
- **Setup and security policy:** Router install steps are now runnable commands with a removal procedure; `SECURITY.md` states supported versions and private vulnerability reporting.
- **Disabled, defective, & experimental items:** Calendar sync (`integrations/calendar/`), automatic boot restoration (`restore.uc` / `restore.sh`), and daily briefings remain disabled and unverified. Battery idle auto-off could never power the device off, so it is disabled and its setting is hidden (known defect); `low_battery_cutoff` remains `false`; Panel A mode, Home Assistant pairing, and generic OpenWrt routers remain unverified on hardware.

## 0.4.0 developer preview

- **Standalone:** Indoor CO2, PM1.0, PM2.5, PM10, temperature, and humidity, with local advice, original OLED artwork, touch and status LED controls, and an authenticated embedded web interface.
- **Connected:** Optional MQTT, an authenticated local Python dashboard, Page Manager, clock and lighting settings, notifications, and optional Open-Meteo weather, outdoor AQI, and forecasts.
- **Experimental infrastructure:** Individually enabled collectors for downloads, NAS storage, backup status, and network health.
- **Distribution:** Source only; native OTA update path for existing compatible ESPHome installations ([Hardware compatibility](docs/HARDWARE_COMPATIBILITY.md)).
