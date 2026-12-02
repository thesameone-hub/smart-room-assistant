# Testing

## Check the exact build

From the repository root with the [locked Python environment](../README.md#1-prepare-the-build-tools) active, compile your selected production profile and run its checks. The example is for Standalone.

```text
python -m esphome compile cgdn1_prod.yaml
python -m pytest -q -rs --public-profile standalone tests/test_esphome_image.py tests/test_nvs_protection.py tests/test_public_profiles.py
```

For Connected or Infrastructure, compile `cgdn1_prod_mqtt.yaml` and select `--public-profile connected`. Use the same checkout for building and testing. The fixtures check the OTA application, ELF, map, partition table, and SDK configuration from that build. The native NVS tests require a C++ compiler on your PATH. Resolve any skipped required check before treating the build as ready for OTA.

## Run broader checks

See [public CI](../.github/workflows/ci.yml) for the complete test selection, locked Python version, and Chromium fixture setup. Run `python tools/check_public_docs.py` from a Git checkout to check local Markdown links.

## Coverage and evidence

Use locked tools, ephemeral synthetic secrets and mocked HTTP/MQTT/API. Build exact exported standalone/MQTT profiles; required image/link/NVS checks must not skip missing outputs. Enforce 4MB/DIO/80MHz, image≤1966080B, ≤8 segments, IRAM<0x400A0000, keys≤24 and six linked guards.

Test original assets/all25 shifts, both software panel transforms, page/persistence/control behavior, actual Python dashboard control mode, auth/CSRF/origin/maintenance denials, provider credits/coordinates/freshness, and selected experimental adapters. Browser fixtures cover desktop/mobile all nine views. No provider request or personal infrastructure/device access.

Compilation/software tests are separate from physical/security acceptance. No firmware/ELF/map/config/credential caches are release artifacts. Export twice, compare hashes, review new bytes/history and preserve clean independent Git objects.

The selected public suite exercises synthetic legacy preference migration. The archived-revision test is an optional private regression with access to its historical sources. The CI workflow builds both production profiles before the selected image/link/NVS gates. Use the installed Playwright CLI 0.1.25 with `python tests/test_dashboard_browser.py` for the local dashboard fixture.
