# Troubleshooting

## Build and toolchain problems

| Symptom | Likely cause & fix |
| --- | --- |
| `secrets.yaml not found` during `esphome config` | Copy `secrets.example.yaml` to `secrets.yaml` and fill in your credentials. For local compile/CI checks only, `python tools/ci_secrets.py` writes synthetic values without overwriting existing files. |
| Missing bundled font error in `cgdn1.yaml` or tests | Ensure `assets/fonts/RobotoCondensed-{700,900}.ttf` and `assets/fonts/{inter,atkinson,ibm_plex_mono}/*` are present intact from the checkout. |
| `test_esphome_image.py` or `test_nvs_protection.py` fails on skipped/missing ELF | Compile all expected profiles first (`cgdn1_trial.yaml`, `cgdn1.yaml`, `cgdn1_prod.yaml`, `cgdn1_prod_mqtt.yaml`) in the same checkout before running `pytest`. |
| Linker error or IRAM/size gate failure | Do not add heavy ESPHome components (`bluetooth_proxy`, `update`) or extra restored globals (`restore_value: true` / `RESTORE_*` limit is `<= 24` keys). |

## Firmware & hardware behavior

| Symptom | Likely cause & fix |
| --- | --- |
| Outdoor readings or forecast missing (`--°` / `WAIT`) | Outdoor weather, AQI, and forecast are optional MQTT feeds and expire cleanly when stale (`> 2 h`). Verify broker connection and that your weather publisher (`tools/cgdn1_weather_publish.py` or Router script) is running. |
| Insights outdoor 12h AQI bars absent | The generic `tools/cgdn1_weather_publish.py` script does not publish `home/outdoor/aqi_forecast`; only the experimental OpenWrt `cgdn1-weather.sh` + `cgdn1-aqi-forecast.uc` pair emits `aqi_forecast`. |
| Device stuck or unreachable after bad change | Rebooting reaches **RTC-backed Safe Mode** if startup runs far enough, or fallback AP if Wi-Fi fails. If early boot fails, native OTA/bootloader cannot auto-rollback ([Recovery guide](OTA_AND_RECOVERY.md)). |
| Custom screens or automation rules reset after power loss | Custom screens (`IDs 18–19`), dwell/pin overrides, Clock footer, touch taps, LED palettes/effects, room profiles, automation rules, and active timers are volatile RAM state on ESP32 to stay within NVS flash wear limits. Reapply saved presets from the dashboard after reboot. |
| Battery drains quickly on portable use | Adjust sleep/dim timeouts in Display Settings; verify USB-C power for continuous Wi-Fi/MQTT operation ([Offline and battery](OFFLINE_AND_BATTERY.md)). |

## Dashboard & host integrations

| Symptom | Likely cause & fix |
| --- | --- |
| Browser shows `Sample data. Controls are not connected.` | `integrations/dashboard/backend.py --fixture ...` runs in static demo mode with mocked/fixture data and disables live MQTT mutations. |
| Live `backend.py` returns `405` when changing settings | `backend.py` is read-only over live MQTT (`GET`/`HEAD` telemetry and charts). Interactive MQTT device control (`control/set`) lives in the experimental OpenWrt router adapter (`integrations/dashboard/router/control.uc`). |
| OpenWrt dashboard page on port `8089` does not open | Without `/etc/cgdn1-dashboard/tls.crt`, `tls.key` and `auth.json` (created via `set_password.sh`, which needs `ucode-mod-digest`) only the web server stays down and the system log says `web server not started`; collection, history and reminders keep running. Add the files, then restart `cgdn1-dashboard`. |
| Locked out of OpenWrt dashboard or forgot password | Run `integrations/dashboard/router/set_password.sh` over SSH on the router to set a new password (minimum `12` characters); this also invalidates all active RAM sessions. |
| OpenWrt dashboard returns `403 Forbidden` or `429` | Use `https://<router-ip>:8089` matching `Host`, originate from the same `/24` LAN subnet with a matching `Origin` and `Referer`, and wait out the `5`-minute login rate limit (`5` attempts per `5` minutes per address plus global cap). |
| `capture_screenshots.py` fails to find `playwright-cli` | Install Playwright CLI `0.1.25` and Chromium, or pass `--browser-path` to an existing Chrome/Chromium binary. |
