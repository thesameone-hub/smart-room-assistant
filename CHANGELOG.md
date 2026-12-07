# Changelog

This file records public source milestones. See [the `v1.0.0-rc3` release note](releases/v1.0.0-rc3.md) and [the roadmap](ROADMAP.md) for current release-candidate scope and stability criteria.

## 1.0.0-rc3 pre-release

- **Intelligence & automation (`v0.5` / `v0.7`):** Added on-device CO2 and PM2.5 trend rates, threshold ETA warnings, outdoor-aware ventilation guidance, manual action tracking, room profiles, and an 8-slot plain-data rule engine (zero rules/disabled by default).
- **OLED appearance, font profiles & custom screens (`v0.5.1`–`v0.9`):** Added 4-bpp grayscale bitmap typography (`Inter`, `Atkinson Hyperlegible Next`, `IBM Plex Mono`) with 1-bpp fallback, `±4` px pixel shifting, per-page dwell/pinning, custom widget layouts (`IDs 18–19`), Clock summary footers, and page dismissal/snooze (`Restore dismissed screens`).
- **Productivity suite (`v0.6`):** Added three countdown timers, a millisecond stopwatch (with split laps), focus cycles, and optional connected scheduled reminders/visual alarms.
- **History & reporting (`v0.8`):** Added rolling 24-hour RAM trends, optional half-hour/day OpenWrt archive persistence (`ram`/`awake`/`daily`), daily and overnight reports, CSV/JSON exports, and category deletion.
- **Dashboard shell & hardening (`v0.9`–`v1.0.0-rc3`):** Unified 8-destination navigation (`Home`, `History`, `Activity`, `Screens`, `Display`, `Lighting`, `System health`, `Settings`), offline/battery power-hold & cutoff refinements, and Transmission failed-download inspection & acknowledgement UI.
- **Disabled / experimental items:** Calendar sync (`integrations/calendar`), automatic customization restore, and daily briefing remain disabled and unverified. Live MQTT control moves to the experimental OpenWrt `router/control.uc` gateway while `backend.py` serves loopback Basic Auth read-only telemetry and fixture demos.

## 0.4.0 developer preview

- **Standalone:** Indoor CO2, PM1.0, PM2.5, PM10, temperature, and humidity, with local advice, original OLED artwork, touch and status LED controls, and an authenticated embedded web interface.
- **Connected:** Optional MQTT, an authenticated local Python dashboard, Page Manager, clock and lighting settings, notifications, and optional Open-Meteo weather, outdoor AQI, and forecasts.
- **Experimental infrastructure:** Individually enabled collectors for downloads, NAS storage, backup status, and network health.
- **Distribution:** Source only; native OTA update path for existing compatible ESPHome installations (`Hardware compatibility`: [docs/HARDWARE_COMPATIBILITY.md](docs/HARDWARE_COMPATIBILITY.md)).
