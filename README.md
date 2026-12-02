# Smart Room Assistant

Local-first ESPHome firmware for Qingping Air Monitor Lite CGDN1, with original digital OLED graphics, air-quality advice, customizable pages and local controls.

**Developer preview until the public export and stock-owner installation path are qualified. Source-only: no personalized firmware binaries.** The maintainer reports V0.4 deployment and API/browser/persistence checks; optical/touch/sleep/LED and some organic events remain pending. Modified public builds require their own checks.

| Profile | Capabilities | Dependencies |
|---|---|---|
| Standalone | Indoor sensing/advice, OLED/touch/LED, authenticated embedded controls, encrypted API/native OTA | No MQTT, OpenWrt or Home Assistant required |
| Connected | Optional MQTT, weather/AQI/forecast, dedicated visual dashboard, Page Manager, clock, lighting and messages | User broker; optional ordinary Python host; HA/OpenWrt not required |
| Infrastructure | Individually optional downloads, storage, backups and network feeds/pages | Selected local adapters; experimental; no prescribed network topology |

[Profiles](docs/FEATURE_PROFILES.md) · [Installation](docs/INSTALLATION.md) · [Hardware](docs/HARDWARE_COMPATIBILITY.md) · [Configuration](docs/CONFIGURATION.md) · [Dashboard](docs/DASHBOARD.md) · [Weather/AQI](docs/WEATHER_AQI.md) · [Infrastructure](docs/INFRASTRUCTURE.md).

Panel B/Direct-I2C and the project's recorded stock4.8.5 history are a narrow evidence set. Other panels/stock/hardware are not certified. Existing-compatible-ESPHome updates are the present fallback; independently maintained stock installers have profile-specific evidence, not automatic migration compatibility. [Stock route status](docs/STOCK_INSTALLATION.md).

The stock bootloader has no automatic application rollback. Early failures may have no wireless recovery. Time-dependent features require valid time; indoor sensing remains local. Modelled outdoor AQI is not a local measurement. Independent project, unaffiliated with Qingping.

[Architecture](docs/ARCHITECTURE.md) · [Recovery](docs/OTA_AND_RECOVERY.md) · [Testing](docs/TESTING.md) · [Notices](THIRD_PARTY_NOTICES.md) · [Security](SECURITY.md) · [Contribute](CONTRIBUTING.md) · [Roadmap](ROADMAP.md).
