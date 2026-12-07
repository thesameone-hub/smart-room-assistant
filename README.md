# Smart Room Assistant (`v1.0.0-rc3`)

**Smart Room Assistant** turns the **Qingping Air Monitor Lite (`CGDN1`)** into a local-first indoor air quality assistant with a customizable 160x128 OLED screen, room recommendations, productivity timers, historical reports, Home Assistant native API and MQTT support, and an optional local browser dashboard.

> **Pre-release & public-vs-private notice:** `v1.0.0-rc3` is a **source-only release candidate** under active observation, not a final `v1.0` release. This public repository also differs from the build the maintainer runs privately (it substitutes independently created sensor artwork and replacement UI icons, generic `UTC` / `cgdn1` defaults, and updated data credits), so observations on the maintainer's private unit do **not** verify this public build.

> **Security & dashboard regressions since public `v0.4.0`:**
> - **Python host (`backend.py`) is read-only on live data:** Unlike public `v0.4.0` (which had a live MQTT control gateway plus TLS/non-loopback options), `v1.0.0-rc3` locks `backend.py` to `127.0.0.1` with HTTP Basic Auth and serves live MQTT telemetry read-only (interactive POST controls work only in `--fixture` demo mode).
> - **OpenWrt Router CGI (`router/http.uc`) has no HTTP login:** Unlike public `v0.4.0` (which required `REMOTE_USER` authentication and HTTPS), the experimental `rc3` router gateway has **no user login** — anyone on the same `/24` LAN subnet who passes origin/CSRF checks can control the device through it. Never expose it outside a trusted LAN without an authenticating HTTPS reverse proxy ([SECURITY.md](SECURITY.md)).

![Clock screen on the maintainer's private CGDN1 build (artwork differs from public source)](docs/screenshots/device/clock.jpg)

## Features

- **Indoor air quality monitoring:** Reads CO2, PM1.0, PM2.5, PM10, temperature, and humidity directly from the monitor's sensors with status LED feedback.
- **Recommendations & trend outlook:** Calculates CO2 and PM2.5 rate-of-change and threshold ETAs, tracks manual ventilation/purifier actions, and gives outdoor-aware ventilation advice.
- **Custom OLED screens & fonts:** Reorder, hide, pin, or adjust dwell times across 18 built-in pages plus 2 custom widget layouts (`IDs 18–19`), with three bundled readable font families (`Inter`, `Atkinson Hyperlegible Next`, `IBM Plex Mono`).
- **Smart dismissal & automatic resurfacing:** Dismiss or snooze alert pages cleanly with touch controls, automatically returning alerts when conditions worsen, or restore everything with one command.
- **Timers, stopwatch & focus cycles:** Run up to three countdown timers, a millisecond stopwatch with split laps, and structured focus/break sessions directly on the monitor.
- **Timed & persistent notifications:** Push short or persistent notifications onto the OLED screen with optional touch action hints, swipe blocking while held, and snooze controls.
- **OLED burn-in protection:** Combines pixel shifting (normally ±2 px, further for some long-running screens), inactivity dimming, and idle display sleep to lower phosphor wear.
- **History & reports:** Keeps rolling 24-hour trends in RAM, optional half-hour/daily disk archives via OpenWrt, automated daily/overnight reports, and CSV/JSON exports.
- **Browser dashboard customization & live OLED preview:** Tune display settings, build custom OLED layouts with a live simulated OLED canvas, manage LED colors, and trigger actions from the browser.
- **Room profiles & automation rules:** Apply room presets and create up to 8 simple on-device threshold rules (zero rules / disabled by default).
- **Optional NAS, Transmission & network status:** Opt-in monitoring cards and alerts for Transmission downloads, USB NAS storage/temperature, router backups, and up to 4 network/router targets.
- **Home Assistant AND MQTT — local-first:** Works completely standalone with no cloud account, integrates out of the box with **Home Assistant** via ESPHome's encrypted native API ([Home Assistant setup](docs/HOME_ASSISTANT.md)), or adds a local **MQTT** broker for the browser dashboard, weather/AQI feed, and infrastructure collectors.

## Screenshots

> **Attribution note:** Device photos below show the **maintainer's private build**, which uses different OLED icons and sensor artwork than this public source repository. Real dashboard captures show real room readings from the maintainer's monitor (outdoor values modeled by Open-Meteo / CAMS); `display.png` uses synthetic `192.0.2.50`. See [Screenshots](docs/SCREENSHOTS.md) for the full gallery and synthetic screenshot tool.

![Smart Room Assistant browser dashboard Home view showing real room readings, outdoor modeled AQI, air outlook, and daily report](docs/screenshots/dashboard/home-now.png)

| High-CO2 Air Assistant (private build photo) | Persistent OLED Notification (private build photo) |
| --- | --- |
| ![Air Assistant alert on private build](docs/screenshots/device/air-assistant.jpg) | ![Push notification test on private build](docs/screenshots/device/notification.jpg) |

| Dashboard Insights (sanitized live capture) | Dashboard Display & OLED Preview (`192.0.2.50`) |
| --- | --- |
| ![Dashboard Insights view](docs/screenshots/dashboard/home-insights.png) | ![Dashboard Display and OLED preview](docs/screenshots/dashboard/display.png) |

## Installation requirements

- **Supported monitor:** Direct-I2C / Dany-ESP Qingping Air Monitor Lite (`CGDN1`, 4 MB flash, Panel B / `lcd_id1`) **already running a compatible stock-preserving ESPHome build** for native OTA updates. Flashing directly from untouched stock Qingping firmware (`4.8.5` or other stock versions) is still **unqualified** ([Stock installation status](docs/STOCK_INSTALLATION.md)).
- **Network & host:** Local 2.4 GHz Wi-Fi for firmware; Python `3.12+` on Windows/Linux/macOS (`3.12` + [requirements-lock.txt](requirements-lock.txt) with ESPHome `2026.10.2` for compiling firmware; [requirements.txt](requirements.txt) for dashboard/publishers).
- **Optional integrations:**
  - **Home Assistant:** Any Home Assistant instance on the LAN using the ESPHome integration ([Home Assistant setup](docs/HOME_ASSISTANT.md)).
  - **Connected dashboard / weather / infra:** A local MQTT broker (`1883`) alongside `cgdn1_prod_mqtt.yaml`.

## Installation and recovery

### Try the dashboard demo (no device needed)

1. Install dashboard runtime dependencies (`pip install -r requirements.txt` inside a Python `3.12+` virtual environment).
2. Copy [examples/dashboard.example.json](examples/dashboard.example.json) to a private file outside this repository and set your dashboard username/password.
3. Run the fixture server and open `http://127.0.0.1:8768`:
   ```text
   python integrations/dashboard/backend.py --config PATH_TO_PRIVATE_CONFIG --fixture tests/fixtures/dashboard-overview.json
   ```

### Build and flash the firmware

Full instructions are in [Installation](docs/INSTALLATION.md) and [Configuration](docs/CONFIGURATION.md):

1. Install exact firmware build tools (`pip install -r requirements-lock.txt`) and copy [secrets.example.yaml](secrets.example.yaml) to `secrets.yaml` with unique Wi-Fi, API encryption key, OTA, fallback AP, and Web UI credentials (add MQTT credentials for `cgdn1_prod_mqtt.yaml`).
2. Validate and compile `cgdn1_prod.yaml` (**Standalone + Home Assistant API**) or `cgdn1_prod_mqtt.yaml` (**Connected + Home Assistant API + MQTT**):
   ```text
   python -m esphome config cgdn1_prod.yaml
   python -m esphome compile cgdn1_prod.yaml
   ```
3. Run the build/ELF/NVS gates ([Testing](docs/TESTING.md)) before flashing via authenticated native OTA over reliable USB-C power.

### Recovery boundaries

- **No automatic app rollback:** An OTA update overwrites the other application slot, and the retained stock bootloader does not revert automatically if the new image fails. Always keep a known-good `.bin` and settings backup ([OTA and recovery](docs/OTA_AND_RECOVERY.md)).
- **Safe Mode:** An RTC-backed boot counter (zero NVS flash wear) enters wireless recovery Safe Mode after 5 incomplete boots.
- **No direct stock installer yet:** Do not flash untouched stock Qingping units until a qualified first-install path exists ([Stock installation status](docs/STOCK_INSTALLATION.md)).

## Verification status

### Maintainer's private build (`2026-12-07` daily-use observation)

Physical results recorded on the maintainer's **private hardware build** (daily development paused; normal observation open; does not verify this public tree):

- **Passed:** Smart dismissal/snooze and Clock page (tested with other pages than listed; self-resurfacing not separately reported); all 8 Activity steps (auto-open, hold, swipe release, completion, multiple activities, centre-tap pause, dismiss, return); Notifications panel, timed expiry, size validation, persistent notification, swipe blocking, and device + dashboard controls.
- **Not individually confirmed (`rc3`):** Notification returning 5 min after snooze; persistent notification dimming after 6 min; scheduled notification delivery; long-running protection at 5, 15, and 30 min without clipping; quiet hours during the night window; dismissed page returning by itself for a new/worse condition; Open Transmission link; downloads failure details/acknowledgement/resurfacing (no real failure during deployment); and earlier unchecked `rc2` items (LED priorities, USB/battery transitions, night dimming, sleep, clock sync).
- **Stability observation (open since `2026-12-07` ~15:12 local):** Open checks include 24 h without unexplained reboot, 04:00 router restart, Wi-Fi recovery, heap & largest-block trend (minimum free heap `68,688 B` recorded after activity tests), MQTT reliability, collectors, history/reports, and battery behavior.

### Disabled & experimental features

- **Disabled (NOT production verified):** Calendar ICS/event sync (`integrations/calendar`), automatic customization restoration on boot, and daily morning briefing.
- **Experimental:** Panel A (`1-bpp`) display mode (host render tests only) and OpenWrt-specific router scripts (`integrations/dashboard/router/`, `integrations/{backup,nas,network,transmission,weather}/`).

## Current limitations

See [Limitations and known issues](docs/LIMITATIONS.md) and [Troubleshooting](docs/TROUBLESHOOTING.md) for the full list:

- **RAM-only customization & timers:** Active timers, stopwatch, focus state, custom screens, dwell/pin settings, LED palettes, and automation rules clear on reboot to protect NVS flash (`<= 24` preference keys).
- **Burn-in protection limits:** Pixel shifting, dimming, and idle sleep reduce OLED wear but cannot prevent phosphor aging permanently.
- **Modeled outdoor AQI:** Outdoor PM2.5, PM10, and US AQI come from CAMS Global model estimates via Open-Meteo, not a local outdoor sensor, and the free Open-Meteo endpoint prohibits commercial use ([Credits](docs/CREDITS.md)).
- **Plaintext local protocols:** Embedded Web UI (`Digest` auth) and native MQTT (`1883`) carry no TLS on the LAN; keep them on trusted isolated segments or behind a TLS reverse proxy ([SECURITY.md](SECURITY.md)).
- **Weather script difference:** Cross-platform `tools/cgdn1_weather_publish.py` emits weather, AQI, and forecast topics (`aqi_forecast` 12h bars are produced only by `integrations/weather/cgdn1-aqi-forecast.uc`; `integrations/weather/cgdn1-weather.sh` invokes a separate router forecast helper path that is not included in `integrations/weather/`).

## Roadmap

| Milestone | Status | Focus |
| --- | --- | --- |
| **V0.4.0** | Published preview | Standalone monitoring, local web UI, MQTT, weather/AQI, initial infra |
| **V1.0.0-rc3** | Current pre-release | Intelligence, 4-bpp OLED UI & custom pages, productivity, history/reports, hardening |
| **V1.0** | Stable target | Physical public-build verification, battery bench measurements, qualified stock install |

See [ROADMAP.md](ROADMAP.md) and [CHANGELOG.md](CHANGELOG.md) for detailed exit criteria and history.

## Architecture & internal paths

<details>
<summary>Firmware modules, host publishers, and component layout</summary>

```mermaid
flowchart LR
    CGDN1["CGDN1 Firmware (Standalone + HA API, or Connected + MQTT)"]
    HA["Home Assistant (Encrypted ESPHome Native API)"]
    WebUI["Embedded Device Web UI (Digest Auth)"]
    MQTT["Local MQTT Broker (Opt-in Connected)"]
    PyDash["Python Dashboard (backend.py, Loopback Read-Only)"]
    OpenWrt["OpenWrt Router CGI (http.uc / control.uc, Experimental No-Login LAN)"]
    Pubs["Optional Publishers (Weather/AQI & Infra Collectors)"]

    CGDN1 <-->|"Noise API (api:)"| HA
    CGDN1 --- WebUI
    CGDN1 <-->|"Bounded 512 B JSON / QoS 1"| MQTT
    MQTT <--> PyDash
    MQTT <--> OpenWrt
    Pubs -->|"Optional Retained & Event Topics"| MQTT
```

- **Firmware profiles:** `cgdn1_prod.yaml` (Standalone + HA API), `cgdn1_prod_mqtt.yaml` (Connected + HA API + MQTT), `cgdn1_trial.yaml` (read-only verification), `cgdn1.yaml` (legacy Panel A compatibility).
- **C++ ESPHome components (`components/`):** `cgdn1_advisor` (trends/ETA/ventilation/actions/rules), `cgdn1_display` (renderer, 18 built-in + 2 custom pages, page manager, pixel protection), `cgdn1_notify` (timed/persistent alerts & snooze), `cgdn1_boot` (NVS/flash erase wrappers & RTC Safe Mode), `cgdn1_led`, `cgdn1_night`, `cgdn1_touch`, `cgdn1_tcomp`.
- **Generic Python publishers (`tools/`):** `cgdn1_weather_publish.py`, `cgdn1_transmission_publish.py`, `cgdn1_nas_publish.py`, `cgdn1_backup_publish.py`, `cgdn1_network_publish.py` (all validated by `contracts.h`; see [Weather & AQI](docs/WEATHER_AQI.md) and [Infrastructure](docs/INFRASTRUCTURE.md) for Router-only differences).
- **Documentation index:** [Feature profiles](docs/FEATURE_PROFILES.md) · [Hardware compatibility](docs/HARDWARE_COMPATIBILITY.md) · [Dashboard](docs/DASHBOARD.md) · [Home Assistant](docs/HOME_ASSISTANT.md) · [Testing](docs/TESTING.md) · [Screenshots](docs/SCREENSHOTS.md) · [Release note (`v1.0.0-rc3`)](releases/v1.0.0-rc3.md)

</details>

## Credits & licensing

- **Project license:** [MIT](LICENSE) (upstream ESPHome CGDN1 base copyright 2026 Oleksandr Martynenko; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)).
- **Firmware runtime compliance:** ESPHome's C/C++ ESP-IDF runtime is GPLv3; source-only release with no binaries ([docs/LICENSE_SCOPE.md](docs/LICENSE_SCOPE.md)).
- **OLED artwork & fonts:** Independently drawn bitmap assets ([assets/oled/PROVENANCE.md](assets/oled/PROVENANCE.md)) and bundled Apache-2.0 (`Roboto Condensed`) + SIL OFL-1.1 (`Inter`, `Atkinson Hyperlegible Next`, `IBM Plex Mono`) fonts (`assets/fonts/provenance.json`).
- **Weather & air quality data:** Powered by [Open-Meteo](https://open-meteo.com/) and Copernicus Atmosphere Monitoring Service (CAMS) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) ([docs/CREDITS.md](docs/CREDITS.md)).
