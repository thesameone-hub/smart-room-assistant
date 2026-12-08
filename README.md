# Smart Room Assistant (`v1.0.0-rc3`)

**Smart Room Assistant** turns the **Qingping Air Monitor Lite (`CGDN1`)** into a local-first indoor air quality monitor and room assistant. It runs standalone on the device with a small grayscale OLED screen, touch bar, status LED, and device web page, and can optionally connect to Home Assistant, a local MQTT broker, or a local browser dashboard.

> **Pre-release and source-only notice:** `v1.0.0-rc3` is a source-only pre-release, not a final `v1.0` release or prebuilt firmware binaries. Compared with the maintainer's private build, this public tree swaps in original sensor art, replacement icons, neutral defaults (`UTC` timezone, `cgdn1` MQTT topic prefix), and updated data credits. No binary compiled from this public tree has been tested on physical hardware.

![Smart Room Assistant browser dashboard Home view showing indoor readings, modeled outdoor AQI, air outlook, and daily report](docs/screenshots/dashboard/home-now.png)

*Browser dashboard Home view captured from the maintainer's sanitized live session. Weather data by [Open-Meteo.com](https://open-meteo.com/); modeled air quality from CAMS via Open-Meteo, CC BY 4.0.*

![Clock screen on the maintainer's private CGDN1 build](docs/screenshots/device/clock.jpg)

*Physical device photograph taken on the maintainer's private `CGDN1` build; OLED icons and sensor artwork differ from this public source tree.*

## Features

- **Indoor air monitoring:** Measures CO2, PM1.0, PM2.5, PM10, temperature, and humidity locally with a configurable RGB status LED.
- **Trends, outlook, and ventilation advice:** Estimates how fast CO2 and PM2.5 are rising or falling, tracks ventilation or purifier actions, and suggests when opening a window helps if outdoor context is supplied.
- **Custom OLED screens:** Includes built-in sensor, clock, forecast, outlook, productivity, and optional companion cards plus two custom widget slots, readable fonts, and adjustable page rotation timing.
- **Quiet alerts and snoozing:** Left tap dismisses an alert page until conditions worsen or a new event triggers; right tap snoozes it; centre tap shows a brief detail card on supported screens.
- **Timers, stopwatch, and focus cycles:** Runs three countdown timers, a lap stopwatch, and focus/break sessions directly on the monitor, with optional scheduled reminders when connected.
- **OLED notifications:** Shows timed notices, interactive prompts, or held alerts with touch hints and snooze.
- **Screen burn-in reduction:** Uses subtle pixel movement, inactivity dimming, idle sleep, and static-screen fadeouts to reduce OLED wear.
- **Browser dashboard and history:** Offers an eight-section web UI with a live OLED preview, room profiles, simple threshold rules, daily/overnight reports, and CSV/JSON exports.

### What works where

| Capability | Standalone | Home Assistant | Connected (MQTT) | Python host (`backend.py`) | Router host (OpenWrt, experimental) |
| --- | --- | --- | --- | --- | --- |
| Sensors, LED, touch, OLED screens | Yes | Yes | Yes | Reads live telemetry only | Full UI + telemetry |
| Local advice, trends, timers & focus | Yes | Yes (plus HA actions) | Yes | View only | View + live control |
| Outdoor weather, AQI & forecast | Only via HA actions | Yes (via HA automations) | Yes (via publisher) | Displays feeds (`--fixture` or MQTT) | Displays feeds + optional scripts |
| Browser dashboard device control | Device web UI (`:80`) | Encrypted native API (pairing untested for `rc3`) | Over local MQTT | **No** (read-only live; demo in `--fixture`) | **Yes** (HTTPS + session login) |
| Long-term history & companion cards | No (short RAM sparklines) | No (pairing untested for `rc3`) | Receives companion feeds | 24 h RAM series + demo fixture | Yes (RAM + optional USB archive) |

## Screenshot gallery

Device photos below were taken on the maintainer's private build; `display.png` uses synthetic `192.0.2.50`. See [Screenshots](docs/SCREENSHOTS.md) for all device photos, sanitized live captures, and the synthetic 12-view desktop/mobile gallery.

| Air Assistant (private build photo) | Persistent OLED Notification (private build photo) |
| --- | --- |
| ![Air Assistant alert on private build](docs/screenshots/device/air-assistant.jpg) | ![Push notification on private build](docs/screenshots/device/notification.jpg) |

| Dashboard Insights (sanitized live capture) | Dashboard Display and OLED Preview (`192.0.2.50`) |
| --- | --- |
| ![Dashboard Insights view](docs/screenshots/dashboard/home-insights.png) | ![Dashboard Display and OLED preview](docs/screenshots/dashboard/display.png) |

Outdoor values in these images: [Weather data by Open-Meteo.com](https://open-meteo.com/); air quality from CAMS via Open-Meteo, CC BY 4.0.

## Supported hardware

- **Target device:** Direct-I2C / Dany-ESP **Qingping Air Monitor Lite (`CGDN1`)**, `4 MB` flash, OLED Panel B (`lcd_id=1`), **already running a compatible stock-preserving ESPHome build** for native OTA updates.
- **Untouched stock units:** First-time installation from stock Qingping firmware (`4.8.5` or other stock builds) is still **unqualified** ([Stock installation status](docs/STOCK_INSTALLATION.md)).
- **Panel A & other variants:** Panel A (`lcd_id != 1`) has an experimental software driver tested only in host checks; coprocessor/UART models are unsupported ([Hardware compatibility](docs/HARDWARE_COMPATIBILITY.md)).
- **Host tools:** `2.4 GHz` Wi-Fi; Python `3.12` with [requirements-lock.txt](requirements-lock.txt) (ESPHome `2026.10.2`) to compile firmware, or Python `3.12+` with [requirements.txt](requirements.txt) for host tools and `backend.py`.

## Quick start

### Try the dashboard demo (no device needed)

1. Install dependencies in a Python `3.12+` virtual environment:
   ```text
   python -m pip install -r requirements.txt
   ```
2. Copy [examples/dashboard.example.json](examples/dashboard.example.json) outside this repository and set a username and password (`>= 16` characters).
3. Start the loopback demo server and open `http://127.0.0.1:8768`:
   ```text
   python integrations/dashboard/backend.py --config PATH_TO_PRIVATE_CONFIG --fixture tests/fixtures/dashboard-overview.json
   ```

### Build and flash the firmware

Full instructions are in [Installation](docs/INSTALLATION.md) and [Configuration](docs/CONFIGURATION.md):

1. Install the locked toolchain on Python `3.12`:
   ```text
   python -m pip install --no-deps -r requirements-lock.txt
   ```
2. Copy [secrets.example.yaml](secrets.example.yaml) to `secrets.yaml` and fill in your Wi-Fi, `api_key`, OTA, fallback AP, and Web UI credentials (plus MQTT settings for `cgdn1_prod_mqtt.yaml`). Set `timezone` in `cgdn1_prod.yaml` (defaults to `UTC`).
3. Validate and compile `cgdn1_prod.yaml` (**Standalone + Home Assistant API**) or `cgdn1_prod_mqtt.yaml` (**Connected + Home Assistant API + MQTT**):
   ```text
   python -m esphome config cgdn1_prod.yaml
   python -m esphome compile cgdn1_prod.yaml
   ```
4. Run the offline checks in [Testing](docs/TESTING.md), then keep USB-C power connected and update with authenticated native OTA.

## Installation and recovery

- **Native OTA on compatible ESPHome builds only:** Do not flash untouched stock monitors until a qualified install route exists ([Stock installation status](docs/STOCK_INSTALLATION.md)).
- **No automatic rollback:** The retained bootloader cannot auto-revert a bad flash. Keep a known-good `.bin` and exported settings snapshot before updating ([OTA and recovery](docs/OTA_AND_RECOVERY.md)).
- **Safe Mode and Fallback AP:** Five incomplete boots enter wireless Safe Mode without wearing flash; Fallback AP opens if Wi-Fi fails to connect.

## Optional integrations

- **Home Assistant:** Both profiles expose ESPHome's encrypted native API and service actions; live pairing with Home Assistant has not yet been tested for `v1.0.0-rc3` ([Home Assistant setup](docs/HOME_ASSISTANT.md)).
- **Local MQTT & Python dashboard:** `cgdn1_prod_mqtt.yaml` connects to a local MQTT broker; `backend.py` runs on `127.0.0.1:8768` with HTTP Basic Auth and login rate limiting, serving live MQTT read-only ([Dashboard setup](docs/DASHBOARD.md)).
- **Weather and outdoor AQI:** Run `tools/cgdn1_weather_publish.py` with a private config outside the repository ([Weather & AQI setup](docs/WEATHER_AQI.md)).
- **Experimental OpenWrt Router gateway & collectors:** `integrations/dashboard/router/`, `integrations/weather/`, and `integrations/{backup,nas,network,transmission}/` add full HTTPS session-authenticated control (setup via `set_password.sh`), history archiving, and companion collectors for one OpenWrt layout with no installer ([Dashboard setup](docs/DASHBOARD.md), [Infrastructure](docs/INFRASTRUCTURE.md)).

## Known limitations

See [Limitations and known issues](docs/LIMITATIONS.md) and [Troubleshooting](docs/TROUBLESHOOTING.md) for full details:

- **Public tree not tested on hardware:** Builds and automated checks ran on a PC, and the Router scripts ran on one OpenWrt router with synthetic data. No firmware built from this tree has run on a monitor.
- **No app rollback & stock install unqualified:** A faulty OTA flash cannot auto-revert, and flashing directly from untouched stock firmware is unqualified.
- **Customization and timers reset on reboot:** Custom screens, per-page timing and pinning, clock footers, touch overrides, LED palettes, profiles, threshold rules, and active timers are lost when the monitor restarts. Page order, visibility, display and appearance settings are kept.
- **Incomplete or non-working optional features:** Battery idle auto-off is disabled because it could not power the unit off; device-side rule and profile history events are not sent to the Router unless the disabled-by-default daily briefing triggers; calendar sync and boot auto-restore are also disabled and unverified.
- **Battery, cutoff, and Panel A unverified:** Low-battery hardware cutoff is disabled (`low_battery_cutoff: false`), battery discharge runtime and brownout behavior are unmeasured, and Panel A mode is tested in host transforms only.
- **OLED burn-in and modeled outdoor data:** Pixel shifting and dimming slow wear rather than preventing phosphor aging; outdoor weather/AQI come from Open-Meteo and CAMS Global models (free API prohibits commercial use; [Credits](docs/CREDITS.md)).
- **Plaintext LAN protocols & read-only Python host:** The device's embedded web page and local MQTT do not use TLS on the LAN ([SECURITY.md](SECURITY.md)), and `backend.py` cannot send live control commands without the OpenWrt Router gateway.

## Architecture and licensing

<details>
<summary>Architecture overview, firmware modules, and documentation index</summary>

```mermaid
flowchart LR
    CGDN1["CGDN1 Firmware (Standalone + HA API, or Connected + MQTT)"]
    HA["Home Assistant (Encrypted ESPHome Native API)"]
    WebUI["Embedded Device Web UI (HTTP Digest Auth)"]
    MQTT["Local MQTT Broker (Opt-in Connected)"]
    PyDash["Python Dashboard (backend.py, Loopback Basic Auth, Read-Only Live)"]
    OpenWrt["OpenWrt Router CGI (Experimental, HTTPS Session Login)"]
    Pubs["Optional Publishers (Weather/AQI & Infra Collectors)"]

    CGDN1 <-->|"Noise API (:6053)"| HA
    CGDN1 --- WebUI
    CGDN1 <-->|"Bounded <= 512 B JSON"| MQTT
    MQTT <--> PyDash
    MQTT <--> OpenWrt
    Pubs -->|"Optional Feeds"| MQTT
```

- **Firmware profiles:** `cgdn1_prod.yaml` (Standalone + HA API), `cgdn1_prod_mqtt.yaml` (Connected + HA API + MQTT), `cgdn1_trial.yaml` (read-only verification), `cgdn1.yaml` (legacy Panel A compatibility).
- **C++ ESPHome components (`components/`):** `cgdn1_advisor`, `cgdn1_display`, `cgdn1_notify`, `cgdn1_boot`, `cgdn1_led`, `cgdn1_night`, `cgdn1_touch`, `cgdn1_tcomp`.
- **Python tools (`tools/`):** `cgdn1_weather_publish.py`, `cgdn1_transmission_publish.py`, `cgdn1_nas_publish.py`, `cgdn1_backup_publish.py`, `cgdn1_network_publish.py`, `cgdn1_display_settings.py`, `check_public_docs.py`.
- **Documentation:** [Feature profiles](docs/FEATURE_PROFILES.md) · [Hardware compatibility](docs/HARDWARE_COMPATIBILITY.md) · [Installation](docs/INSTALLATION.md) · [Configuration](docs/CONFIGURATION.md) · [Dashboard](docs/DASHBOARD.md) · [Home Assistant](docs/HOME_ASSISTANT.md) · [Customization](docs/CUSTOMIZATION.md) · [Page dismissal](docs/PAGE_DISMISSAL.md) · [Pixel movement](docs/OLED_PIXEL_MOVEMENT.md) · [Productivity](docs/PRODUCTIVITY.md) · [History](docs/HISTORY.md) · [Offline & battery](docs/OFFLINE_AND_BATTERY.md) · [Testing](docs/TESTING.md) · [Screenshots](docs/SCREENSHOTS.md) · [Release note (`v1.0.0-rc3`)](releases/v1.0.0-rc3.md) · [Changelog](CHANGELOG.md) · [Roadmap](ROADMAP.md)

</details>

- **Project license:** [MIT](LICENSE) (upstream ESPHome CGDN1 base copyright 2026 Oleksandr Martynenko; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)).
- **Firmware runtime compliance:** ESPHome's C++ runtime is GPLv3 (firmware C/C++ source files carry GPLv3 obligations when compiled and distributed as binaries, while Python tooling and other files are MIT; source-only release with no binaries, see [docs/LICENSE_SCOPE.md](docs/LICENSE_SCOPE.md)).
- **OLED artwork & fonts:** Independently drawn bitmap assets ([assets/oled/PROVENANCE.md](assets/oled/PROVENANCE.md)) and bundled Apache-2.0 (`Roboto Condensed`) + SIL OFL-1.1 (`Inter`, `Atkinson Hyperlegible Next`, `IBM Plex Mono`) fonts (`assets/fonts/provenance.json`).
- **Weather & air quality data:** Data by [Open-Meteo](https://open-meteo.com/) and Copernicus Atmosphere Monitoring Service (CAMS) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) ([docs/CREDITS.md](docs/CREDITS.md)).
