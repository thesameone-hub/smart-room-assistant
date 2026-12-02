# Changelog

This file records public source milestones. See [GitHub releases](https://github.com/thesameone-hub/smart-room-assistant/releases) for tagged downloads and the [roadmap](ROADMAP.md) for upcoming work.

## 0.4.0 developer preview

- **Standalone:** Indoor CO₂, PM1.0, PM2.5, PM10, temperature and humidity, with local advice, original OLED artwork, touch and status LED controls, and an authenticated embedded web interface.
- **Connected:** Optional MQTT, an authenticated local Python dashboard, Page Manager, clock and lighting settings, notifications, and optional Open-Meteo weather, outdoor AQI and forecasts.
- **Experimental infrastructure:** Individually enabled collectors for downloads, NAS storage, backup status and network health.
- **Build and testing:** The V0.4 source export passed both production builds, the Trial compile, 463 selected tests and desktop and mobile dashboard fixtures. Physical and stock-install limits are listed in [Testing](docs/TESTING.md) and [Hardware compatibility](docs/HARDWARE_COMPATIBILITY.md).
- **Distribution:** Source only. The update path is for an existing compatible ESPHome installation. A first install from factory firmware into this project remains unqualified. See [Installation](docs/INSTALLATION.md) and [Recovery](docs/OTA_AND_RECOVERY.md).

The README gallery also shows **V0.5.0 development** screenshots and device photos. Those features are tracked separately in the [roadmap](ROADMAP.md#v05-environmental-insights).
