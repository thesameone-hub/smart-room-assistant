# Roadmap to V1.0

**Current milestone:** `v1.0.0-rc3` is a public source-only release candidate under active observation ([pre-release notes](releases/v1.0.0-rc3.md)). Remaining stabilization work before tagging final `v1.0.0` centers on repeatable physical device verification, hardware bench measurements, and qualifying a stock-to-project installation path.

| Milestone | Status | Focus | Exit requirement |
| --- | --- | --- | --- |
| **V0.4.0** | Published preview | Standalone, MQTT dashboard, Open-Meteo feeds, experimental infra | Superseded by `v1.0.0-rc3` |
| **V0.5.0–V0.9.x** | Merged in `rc3` | Trends, ventilation/action tracker, 4-bpp bitmap fonts, productivity, history archive, custom layouts/rules, 8-destination UI, battery/offline fixes | Host and fixture tests in place; physical acceptance ongoing |
| **V1.0.0-rc3** | Current candidate | Public release prep, attribution, privacy sanitization, offline/battery fixes, failure acks | Clean build/test/doc gates plus hardware verification of public build |
| **V1.0** | Stable target | Documented, physically verified local-first room assistant | The [stable release criteria](#v10-stable-release-criteria) are met |

## Open validation items before V1.0

1. **Physical verification on exact public build:** Verify sensors, 4-bpp OLED rendering across shifts, touch gestures/dismissal, status LED bands, preferences recovery, and multi-day stability on hardware compiled from the public tree.
2. **Power & battery measurements ([Offline & battery](docs/OFFLINE_AND_BATTERY.md)):** Measure battery discharge runtime, ADC sag under Wi-Fi TX, brownout cutoff thresholds, unplugged battery OLED icon behavior, and MQTT LWT/reconnect timings.
3. **Stock-to-project qualification ([Stock installation status](docs/STOCK_INSTALLATION.md)):** Qualify a repeatable first-install route from stock Qingping firmware on a documented board/panel revision, including backup and recovery steps.
4. **Optional & disabled modules:** Complete physical acceptance or remove/gate disabled items (Calendar sync, automatic boot restoration, daily briefing) and test OpenWrt adapters on clean generic router setups.

## V1.0 stable release criteria

- A user on at least one explicitly documented hardware and stock firmware combination can complete initial installation and a later authenticated OTA update using the published guides.
- Standalone sensing, OLED rendering, touch interactions, LED behavior, sleep/dimming, and authenticated local controls pass physical device acceptance on the exact public release source.
- Compatibility matrices, upgrade warnings, and recovery boundaries match observed tests without overclaiming rollback safety.
- Optional weather attribution (`Open-Meteo` / `CAMS`), font/artwork notices (`THIRD_PARTY_NOTICES.md`), and exact tracked file manifests (`release-files.txt`) pass automated and manual checks.
- Features still awaiting hardware qualification remain clearly labeled experimental or disabled.

See [Contributing](CONTRIBUTING.md) and [Testing](docs/TESTING.md) to help test or report hardware results.
