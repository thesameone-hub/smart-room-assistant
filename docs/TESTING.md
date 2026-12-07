# Testing

## Check the exact build

From the repository root with the [locked Python toolchain](../README.md#build-and-flash-the-firmware) active (Python `3.12` + `requirements-lock.txt`), compile all firmware profiles and run the release gates:

```text
python tools/ci_secrets.py
python -m esphome compile cgdn1.yaml
python -m esphome compile cgdn1_trial.yaml
python -m esphome compile cgdn1_prod.yaml
python -m esphome compile cgdn1_prod_mqtt.yaml
python -m pytest -q
```

To run the production profile gates for one target (`standalone` or `connected`):

```text
python -m esphome compile cgdn1_prod.yaml
python -m pytest -q -rs --public-profile standalone tests/test_esphome_image.py tests/test_nvs_protection.py tests/test_public_profiles.py
```

For Connected, compile `cgdn1_prod_mqtt.yaml` and pass `--public-profile connected`. Native C++ unit tests require `g++` or `clang++` on `PATH`; `test_infrastructure_profiles.py` and ucode shim suites require `node`.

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
  **Why screenshot capture is manual (not in blocking CI):** Full-page PNG rendering of 12 routes x 2 viewports is sensitive to system font rasterization and headless GPU/browser updates, adds slow browser setup overhead, and commits binary image artifacts only when documentation is updated; functional DOM/JS regressions are already covered deterministically by Node fixture tests (`tests/test_dashboard_b1.py`, `tests/test_dashboard_shell_v090.py`).

## Scope of verification

Compilation, ELF/linker-map checks (`image <= 0x1E0000`, `<= 8` segments, `IRAM < 0x400A0000`, `<= 24` NVS keys, six linked wrappers), and host/Playwright fixture tests verify build invariants and mocked protocol behavior only. They do **not** establish physical sensor calibration, Panel A `1-bpp` hardware rendering, battery discharge runtime, or live OpenWrt router integration on arbitrary hardware. See [Limitations](LIMITATIONS.md) and [Screenshots](SCREENSHOTS.md).
