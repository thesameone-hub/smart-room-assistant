# Roadmap to V1.0

**Today:** V0.4.0 is the public source-only developer preview. V0.5.0 is a development build shown in the [README gallery](README.md#on-the-device). The version assignments below V1.0 are proposed checkpoints for the remaining work. Each ships when its checks pass.

| Version | Status | Focus | What makes it ready |
| --- | --- | --- | --- |
| **V0.4.0** | Public preview | Standalone, optional Connected dashboard and weather, experimental infrastructure | Source builds and fixture evidence published with hardware and install limits |
| **V0.5.0** | In development | Predictive air-quality warnings, outdoor-aware ventilation and manual action tracking | Representative sensor traces, ordinary room events, and exact-export checks |
| **V0.6** | Proposed | First installation from factory firmware, safe updates and recovery | A documented, repeatable stock-to-project route on an exact CGDN1 combination |
| **V0.7** | Proposed | Everyday OLED and dashboard usability, customization and profiles | Physical interaction checks, understandable defaults, and settings migration and recovery tests |
| **V0.8** | Proposed | Local history, broader host support, and multi-monitor and infrastructure integration | Tested retention and resource limits, isolated device controls, and verified host and adapter combinations |
| **V0.9** | Proposed release candidate | Freeze the V1 support matrix and rehearse installation, updates and recovery | Clean builds, repeatable physical results, and a candidate tested using the public instructions |
| **V1.0** | Stable target | A documented, supportable local-first monitor for the validated CGDN1 combinations | The [stable release criteria](#v10-stable-release-criteria) are met |

Factory installation and hardware qualification can run in parallel with feature development. Community testers can help by reporting their exact build, hardware and observations as described in [Testing](docs/TESTING.md).

## V0.4.0 source preview

- **Standalone** measures indoor CO₂, particle levels, temperature, and humidity. It includes original OLED layouts, local advice, touch and status-light controls, an authenticated device web interface, and encrypted native API access. It works without MQTT or Home Assistant.
- **Connected** adds optional MQTT, an authenticated dashboard on a Python host, Page Manager, and optional modeled weather, outdoor AQI, and forecasts.
- **Infrastructure** offers independently enabled experimental collectors for downloads, storage, backups, and network health.
- The public export passed configuration and production builds for both profiles, a Trial compile, 463 selected tests, and desktop and mobile dashboard fixtures. The maintainer also reported V0.4 deployment and API, browser, and persistence checks on the reference unit. A new public build needs its own checks.

Start with [installation](docs/INSTALLATION.md), [feature profiles](docs/FEATURE_PROFILES.md), or the [dashboard demo](README.md#try-the-dashboard-without-a-device).

## Physical-device validation across releases

Start with the Direct-I2C CGDN1 and Panel B (`lcd_id=1`). Record the source commit, profile, hardware, and the result of each check. See the [hardware matrix](docs/HARDWARE_COMPATIBILITY.md).

| Area | What to verify on the device |
| --- | --- |
| OLED and touch | Readability across pages and brightness levels, page navigation, touch-to-wake, and advisory dismissal. |
| Power and quiet hours | Dim, sleep, and wake behavior, status LED color and alerts, and sensible behavior before the clock synchronizes. |
| Settings and updates | Settings after restart and update, behavior during an interrupted preference save, and recovery paths with known-good images under controlled conditions. |
| Live infrastructure | Real service events, freshness after reconnects, and OpenWrt behavior on the setups explicitly tested. |

Publish results with the evidence type identified as build, fixture, or physical device. See [testing](docs/TESTING.md) and [recovery limits](docs/OTA_AND_RECOVERY.md).

## V0.5 environmental insights

- **Trends and short-horizon warnings.** Show recent sensor history, flag a possible threshold crossing when the trend supports it, and test how warnings behave with noisy, sparse, or stale readings.
- **Outdoor-aware ventilation.** Combine indoor measurements with modeled outdoor PM and weather when those feeds are fresh. Keep indoor guidance available when the feed or clock is unavailable. Show the source and communicate uncertainty.
- **Manual action tracking.** Let users record opening a window or starting a purifier and compare the readings before and after. The user operates the equipment.
- **OLED and dashboard.** Validate the Outlook, Ventilation, and Action pages shown in the development photos. Check agreement between the device and dashboard, including when a feed expires or the connection drops.
- **Release checks.** Measure false and missed warnings on representative traces, test ordinary room events on hardware, confirm memory and MQTT payload limits, and verify settings migration and update behavior on the exported build.

## V0.6 proposed first installation and recovery

1. Pin the exact model, board, panel, factory firmware, and installer version for a candidate route. An existing maintained installer can qualify if its migration to Smart Room Assistant is demonstrated.
2. Check that the route preserves the expected partition layout and factory data. Identify what can be backed up, when each recovery option applies, and which failures may require physical access.
3. Demonstrate the full journey from stock through first boot and a subsequent authenticated OTA update. Verify the sensors, OLED, touch, Wi-Fi, settings, and recovery limits on that combination.
4. Publish beginner steps, compatibility and stop conditions, and a sanitized run record. Until that evidence exists, owners on factory firmware can try the dashboard demo while compatible existing ESPHome installations use the developer-preview update route.

See [stock installation status](docs/STOCK_INSTALLATION.md) for the candidate routes and evidence.

## V0.7 proposed everyday usability

- Finish physical checks for OLED readability, touch navigation and wake, quiet hours, dim and sleep, and status lighting. Confirm updates preserve preferences and validate how interrupted writes recover.
- Refine clock and page layouts, Page Manager, alerts, and the first-run dashboard experience. Keep ordinary on-device controls useful in Standalone.
- Explore reusable display and notification profiles for everyday or focus use. Validate export/import, defaults, and settings migration before expanding what gets stored.

## V0.8 proposed local history and integrations

- Explore local historical charts that help readers compare room conditions and the outcomes of manual actions. Define retention, storage, export, and deletion behavior before committing to a storage implementation.
- Test multiple monitors with separate MQTT namespaces, device selection, per-device status, and isolated writes. The current setup assumes one monitor per namespace.
- Verify supported Python hosts and optional OpenWrt adapters with real service events, restarts, stale feeds and reconnection. Keep downloads, storage, backups and network monitors independently enabled.
- Qualify additional hardware or panels individually where test units are available. Publish pass and failure results in the [hardware matrix](docs/HARDWARE_COMPATIBILITY.md).

## V0.9 proposed release candidate

Freeze supported hardware and profiles and rerun builds, image and settings checks, browser tests, and physical tests on the exact candidate. Ask testers to follow the public build, first-install and update instructions from a clean start. Document failed boots, interrupted updates and missing services alongside successful runs. Resolve release-blocking data loss, security, installation and recovery issues before stabilization.

## V1.0 stable release criteria

- A stock owner on at least one explicitly documented hardware and firmware combination can complete the first install and a later supported update using the published guide.
- Standalone sensing, OLED, touch, LED, sleep and authenticated local controls pass the physical checklist. Supported Connected features have reproducible live and offline results.
- Compatibility, update and recovery limits are documented and match the test matrix. Recovery is demonstrated for the failure scenarios the guide claims to cover.
- A tagged source release has reproducible build instructions, checks and attribution. The compatibility matrix marks other panels, board revisions and firmware combinations by their actual evidence.
- Features still awaiting qualification can keep their experimental status. Optional services remain optional for indoor monitoring.

See [Contributing](CONTRIBUTING.md) for testing and feature reports.
