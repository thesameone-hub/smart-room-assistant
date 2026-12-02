# Testing

Use locked tools, ephemeral synthetic secrets and mocked HTTP/MQTT/API. Build exact exported standalone/MQTT profiles; required image/link/NVS checks must not skip missing outputs. Enforce 4MB/DIO/80MHz, image≤1966080B, ≤8 segments, IRAM<0x400A0000, keys≤24 and six linked guards.

Test original assets/all25 shifts, both software panel transforms, page/persistence/control behavior, actual Python dashboard control mode, auth/CSRF/origin/maintenance denials, provider credits/coordinates/freshness, and selected experimental adapters. Browser fixtures cover desktop/mobile all nine views. No provider request or personal infrastructure/device access.

Compilation/software tests are separate from physical/security acceptance. No firmware/ELF/map/config/credential caches are release artifacts. Export twice, compare hashes, review new bytes/history and preserve clean independent Git objects.

The selected public suite exercises synthetic legacy preference migration. The archived-revision test is an optional private regression with access to its historical sources. The CI workflow builds both production profiles before the selected image/link/NVS gates. Use the installed Playwright CLI 0.1.25 with `python tests/test_dashboard_browser.py` for the local dashboard fixture.
