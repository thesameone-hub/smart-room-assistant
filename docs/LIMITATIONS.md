# Known limitations and issues (`v1.0.0-rc3`)

This summary lists open limitations, regressions since `v0.4.0`, unverified paths, and architectural constraints for the `v1.0.0-rc3` public pre-release.

## Firmware & hardware

- **Stock installation unqualified:** Initial flashing directly from stock Qingping firmware (`4.8.5` or other stock versions) into Smart Room Assistant has not been completed/qualified in this project ([Stock installation status](STOCK_INSTALLATION.md)). Existing compatible ESPHome builds should update via native OTA.
- **No automatic bootloader rollback:** The retained stock partition table and bootloader do not support ESP-IDF app rollback. An interrupted or faulty OTA leaves no automated slot revert ([OTA and recovery](OTA_AND_RECOVERY.md)).
- **Panel A (`1-bpp`) unverified on hardware:** Panel B (`4-bpp` grayscale CH1120) is the primary hardware path; the Panel A `1-bpp` software transform is checked in host tests only and lacks physical Panel A verification.
- **Volatile customization & sessions:** To avoid NVS wear beyond the 24-key budget, active timers, stopwatch, focus cycles, custom layouts (`IDs 18–19`), per-page dwell/pin settings, LED palettes, and automation rules live in RAM and clear when the device reboots. Reapply saved Router presets manually where used.
- **NVS headroom & interruption risk:** Offline ESP-IDF 5.5.6 rehearsal showed rare storage corruption if power is cut mid-NVS write across legacy preference transitions. Keep free NVS entries healthy (`>= 88`) and keep an external backup of settings.
- **OLED burn-in mitigation is partial:** Pixel shifting (normally ±2 px; see [pixel movement](OLED_PIXEL_MOVEMENT.md)), inactivity dimming, and display sleep lower phosphor wear but cannot prevent burn-in indefinitely on static content.
- **Unmeasured battery & power edges:** Exact battery runtime across profiles, ADC accuracy under Wi-Fi TX bursts, brownout behavior when `low_battery_cutoff: false`, unplugged battery icon edge cases, and MQTT Last Will / power-loss recovery timing still need controlled hardware bench measurement ([Offline and battery](OFFLINE_AND_BATTERY.md)).
- **Unconfirmed `rc3` behaviors on hardware:** On the maintainer's private `rc3` observation (`2026-12-07`), multi-day stability observation remains open, and these behaviors were not individually confirmed: notification returning 5 min after snooze, persistent notification dimming after 6 min, scheduled notification delivery, long-running protection at 5/15/30 min without clipping, quiet hours during night window, dismissed page self-resurfacing, Open Transmission link, downloads failure details/acknowledgement/resurfacing (no real failure during deployment), and unchecked `rc2` items (LED priorities, USB/battery transitions, night dimming, sleep, clock sync). Physical observations on the maintainer's private build do not establish verification of this public source build.

## Dashboard & router regressions since `v0.4.0`

- **Python dashboard (`backend.py`) is read-only on live MQTT data:** In public `v0.4.0`, `backend.py` included a live MQTT `ControlGateway` as well as TLS and non-loopback listener options. In `v1.0.0-rc3`, `backend.py` enforces `127.0.0.1` loopback with HTTP Basic Auth and is strictly read-only on live MQTT data (interactive POST controls work only in `--fixture` demo mode).
- **OpenWrt Router gateway (`router/http.uc`) has no login:** In public `v0.4.0`, `router/http.uc` required `REMOTE_USER` authentication plus HTTPS/origin checks. In `v1.0.0-rc3`, `router/http.uc` + `router/control.uc` has no HTTP username/password login — any device on the same `/24` LAN subnet that passes origin/CSRF checks can control the monitor through it. Never expose it outside a trusted LAN without an authenticating HTTPS reverse proxy.

## Disabled & experimental features

- **Disabled features (NOT production verified):**
  - Calendar ICS/event sync (`integrations/calendar`)
  - Automatic customization restoration on device boot
  - Daily morning briefing
- **Experimental OpenWrt router adapter:** `integrations/dashboard/router/*` and `integrations/{backup,nas,network,transmission}/*.uc` assume the maintainer's OpenWrt layout (`uhttpd`, `ucode`, local user/group layout, four named router slots, `/mnt` mount conventions). Syntax and mock logic are checked in host tests, not across generic routers. (`integrations/weather/cgdn1-weather.sh` invokes a separate router forecast helper script that is not included in `integrations/weather/`.)

## Data providers & security boundaries

- **Outdoor AQI is modeled data:** PM2.5, PM10, and US AQI come from CAMS Global forecasts via Open-Meteo, not a local outdoor sensor ([Credits](CREDITS.md)). Free Open-Meteo terms restrict commercial use; review terms before enabling.
- **OLED on-device data credits:** Due to 160x128 OLED row space limits, `Out model` / `US AQI model` / `PM2.5 model` (Clock) and `Model estimate (µg/m³)` (Ventilation) appear on-screen, while Forecast and Air Assistant / Outlook pages omit provider strings to avoid shifting rc3 layout rows; full Open-Meteo/CAMS attribution lives in the browser dashboard and docs.
- **Plaintext LAN protocols:** Native MQTT (`1883`) and the ESPHome embedded Digest Web UI do not use TLS on the device ([SECURITY.md](../SECURITY.md)).

## Router weather script is incomplete

`integrations/weather/cgdn1-weather.sh` calls `/usr/libexec/cgdn1-forecast.uc` for the hourly weather forecast. That helper is not part of this repository, so the Router weather path cannot publish the forecast as shipped. Use `tools/cgdn1_weather_publish.py` for weather, air quality and forecast.
