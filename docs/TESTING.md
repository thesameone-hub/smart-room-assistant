# Testing

## Check the exact build

From the repository root with the [locked Python toolchain](../README.md#build-and-flash-the-firmware) active (Python `3.12` + `requirements-lock.txt`), compile all four firmware profiles and run the full test suite:

```text
python tools/ci_secrets.py
python -m esphome compile cgdn1.yaml
python -m esphome compile cgdn1_trial.yaml
python -m esphome compile cgdn1_prod.yaml
python -m esphome compile cgdn1_prod_mqtt.yaml
python -m pytest -q
```

*(Note: `python tools/ci_secrets.py` writes synthetic compile-only values into `secrets.yaml` if missing and exits `1` without overwriting if `secrets.yaml` already exists.)*

To run the production profile gates for one target (`standalone` or `connected`):

```text
python -m esphome compile cgdn1_prod.yaml
python -m pytest -q -rs --public-profile standalone tests/test_esphome_image.py tests/test_nvs_protection.py tests/test_public_profiles.py
```

For Connected, compile `cgdn1_prod_mqtt.yaml` and pass `--public-profile connected`. Native C++ unit tests require `g++` or `clang++` on `PATH`; `test_infrastructure_profiles.py`, `test_collector_v100.py`, and ucode shim suites require `node`.

## Local asset & doc checks

- Regenerate/check original bitmap sensor assets:
  ```text
  python tools/gen_sensor_assets.py --check
  ```
- Verify tracked documentation links (from a Git checkout):
  ```text
  python tools/check_public_docs.py
  ```
  (Pass `--release-list release-files.txt` to check the exact tracked file inventory.)
- Syntax check standalone Python & JS tooling:
  ```text
  python -m py_compile tools/capture_screenshots.py integrations/dashboard/backend.py
  node --check tools/screenshot_views.js
  ```

## Key offline test suites in `tests/`

- **Release, ELF, linker, and NVS safety gates (`test_release_gates.py`, `test_esphome_image.py`, `test_nvs_protection.py`, `test_prod_v01.py`, `test_public_profiles.py`):** Enforce `firmware.ota.bin <= 0x1E0000` bytes, `<= 8` ELF segments, IRAM `< 0x400A0000`, `<= 24` restored NVS preference keys, disabled rollback (`enable_ota_rollback: false`), `api.reboot_timeout: 0s`, `mqtt.reboot_timeout: 0s`, six linked NVS/flash protection wrappers, and `sh -n` syntax on router shell/init scripts.
- **OLED protection, adaptive shift, forecast layout, and page dismissal (`test_oled_protection.py`, `test_oled_adaptive.py`, `test_oled_long_static.py`, `test_v052_grayscale_and_shift.py`, `test_forecast_layout.py`, `test_page_dismissal.py`, `test_page_manager.py`, `test_smart_pages.py`):** Verify pixel-shift bounds, static exposure tiers, forecast `Open-Meteo.com` rendering, and monotone dismissal/resurface/snooze state machines in compiled host C++.
- **Preference persistence & interruption recovery (`test_preferences_v05.py`, `test_display_settings_recovery.py`, `test_idf_preference_recovery.py`):** Rehearse `V1`–`V8` codec roundtrips and simulated ESP-IDF 5.5.6 NVS write interruptions.
- **Dashboard auth, controls, publishers, and MQTT contracts (`test_dashboard_auth.py`, `test_dashboard_backend.py`, `test_dashboard_control.py`, `test_dashboard_b1.py`, `test_dashboard_shell_v090.py`, `test_mqtt_control.py`, `test_mqtt_payload_samples.py`, `test_weather_publish.py`):** Test Python HTTP Basic Auth and login rate limiting, loopback binding, origin/CSRF checks, `512 B` payload caps, `control.uc` allowlists under Node, mocked weather/AQI normalization, and frontend JS behavior.

## Native OpenWrt router fixtures (`tests/fixtures/*.sh`)

All eight native OpenWrt router check scripts rewrite paths inside temporary `/tmp` working directories using synthetic data and never modify production config, brokers, or drives:

- **`tests/fixtures/v100-auth-router.sh`:** Native `ucode` check of Router dashboard auth, sessions, rate limiting, init/TLS guards, and the forecast helper, including a temporary HTTPS listener. Run inside a fresh `/tmp/cgdn1-auth-native.*` directory populated with `./router` (`integrations/dashboard/router`), `./www` (`integrations/dashboard/*.{html,js,css,svg}`), and `./weather` (`integrations/weather`).
- **`tests/fixtures/v100-native-router.sh`:** Native `ucode` check of Transmission failed-set identity (`fid`), the read-only calendar parser, and config export/validate/tamper detection using synthetic data. Run as an ordinary user inside a fresh `/tmp/cgdn1-v100-native.*` directory holding `./router` (`integrations/dashboard/router`), `./transmission` (`integrations/transmission`), `./calendar` (`integrations/calendar`), `./scripts` (`integrations/{backup,nas,network,transmission}`), and `./rpc.json` (`tests/fixtures/transmission-rpc.json`).
- **`tests/fixtures/v100-collector-router.sh`:** Checks shipped `collector.sh` and `collect.uc` against a private loopback `mosquitto` broker (`SOAK` defaults to `840` seconds). Run as `root` inside a fresh `/tmp/cgdn1-a1.*` directory holding `./router`.
- **`tests/fixtures/v100-broker-limit-router.sh`:** Private loopback `mosquitto` broker-limit check (`message_size_limit 512`, `max_packet_size 1024`). Run inside a fresh `/tmp/cgdn1-broker.*` directory holding `./router/control_events.uc` (`integrations/dashboard/router/control_events.uc`) and `./mqtt-worst-case-payloads.txt` (`tests/fixtures/mqtt-worst-case-payloads.txt`).
- **`tests/fixtures/v090-restore-router.sh`:** Native `ucode` check of configuration restoration with a synthetic fake device. Run inside an empty `/tmp/cgdn1-v090-*` directory holding the router sources under `./router`.
- **`tests/fixtures/v080-history-router.sh`:** Native check of the history stack using synthetic data, a RAM stand-in directory with a stub `smartctl`, and a temporary loopback `uhttpd` listener. Run on the router as `root` from an unpacked package passing the router source directory and `index.html` path (`sh checks/v080-history-router.sh ./router ./index.html`).
- **`tests/fixtures/v070-preference-gateway.sh`:** Native preference gateway check. Run inside a private `/tmp/cgdn1-preference.??????` directory populated with the router sources.
- **`tests/fixtures/v060-router-integration.sh`:** Preflight check of `cgdn1-dashfeed` / `cgdn1-dashboard` permission boundaries and mocked init decisions. Run as `root` in a fresh `/tmp/cgdn1-v060-preflight.*` directory containing the packaged router files (requires the two dashboard service users).

## Browser fixture & manual screenshot capture

- Run the automated fixture check against `backend.py`:
  ```text
  python tests/test_dashboard_browser.py
  ```
- Generate deterministic synthetic desktop (`1280px`) and mobile (`390px`) PNGs for all 12 views under `docs/screenshots/dashboard-demo/` using Playwright CLI `0.1.25`:
  ```text
  python tools/capture_screenshots.py
  ```
  *(Pass `--browser-path` if Chromium is not on Playwright's default lookup path.)*
  **Why screenshot capture is manual (not in blocking CI):** Full-page PNG rendering of 12 routes x 2 viewports is sensitive to system font rasterization and headless GPU/browser updates, adds slow browser setup overhead, and commits binary image artifacts only when documentation is updated; functional DOM/JS regressions are covered deterministically by Node fixture tests (`tests/test_dashboard_b1.py`, `tests/test_dashboard_shell_v090.py`).

## Scope of verification

Compilation, ELF/linker-map checks, host C++ unit tests, NVS simulation, and Node/Playwright fixture tests verify build invariants and mocked protocol behavior only. On OpenWrt, Router authentication and the Router scripts' fixtures ran on one OpenWrt `SNAPSHOT` (`aarch64`) router using synthetic data in temporary directories, including a temporary HTTPS listener; no service was installed and `cgdn1-dashboard.init` was not started as a real service. **Physical hardware verification has not been run on binaries compiled from this exported public source tree**, and these checks do **not** establish physical sensor calibration, Panel A `1-bpp` hardware rendering, battery discharge runtime, Home Assistant pairing, or live production Router/device behavior. See [Limitations](LIMITATIONS.md) and [Screenshots](SCREENSHOTS.md).
