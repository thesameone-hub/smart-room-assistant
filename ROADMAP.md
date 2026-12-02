# Roadmap

**Public today:** V0.4 is a source-only developer preview for the Qingping Air Monitor Lite (CGDN1). **In development:** V0.5.0 is pictured in the [README gallery](README.md#on-the-device). The public source and the development build have separate validation records.

| Milestone | Status | What readers can expect |
| --- | --- | --- |
| V0.4 source preview | Available | Build Standalone or Connected firmware, try the browser demo, and explore the optional infrastructure collectors. |
| Physical-device validation | Partial | A hardware test record that shows what passed, on which revision, and what still needs checking. |
| V0.5 environmental insights | Development preview | Short-horizon trends, outdoor-aware ventilation context, and manual action tracking. |
| First installation from factory firmware | Qualification pending | A tested, documented route for one precisely identified hardware and stock-firmware combination. |
| Broader host and device support | Planned | More adapter and host coverage, followed by verified multi-device operation. |

The firmware and installation tracks can progress independently. Dates and wider compatibility depend on the evidence collected for each milestone.

## 1. What shipped in the V0.4 source preview

- **Standalone** measures indoor CO₂, particle levels, temperature, and humidity. It includes original OLED layouts, local advice, touch and status-light controls, an authenticated device web interface, and encrypted native API access. It works without MQTT or Home Assistant.
- **Connected** adds optional MQTT, an authenticated dashboard on a Python host, Page Manager, and optional modeled weather, outdoor AQI, and forecasts.
- **Infrastructure** offers independently enabled experimental collectors for downloads, storage, backups, and network health.
- The public export passed configuration and production builds for both profiles, a Trial compile, 463 selected tests, and desktop and mobile dashboard fixtures. The maintainer also reported V0.4 deployment and API, browser, and persistence checks on the reference unit. A new public build needs its own checks.

Start with [installation](docs/INSTALLATION.md), [feature profiles](docs/FEATURE_PROFILES.md), or the [dashboard demo](README.md#try-the-dashboard-without-a-device).

## 2. Validate the reference hardware and update path

Start with the Direct-I2C CGDN1 and Panel B (`lcd_id=1`). Record the source commit, profile, hardware, and the result of each check. See the [hardware matrix](docs/HARDWARE_COMPATIBILITY.md).

| Area | What to verify on the device |
| --- | --- |
| OLED and touch | Readability across pages and brightness levels, page navigation, touch-to-wake, and advisory dismissal. |
| Power and quiet hours | Dim, sleep, and wake behavior, status LED color and alerts, and sensible behavior before the clock synchronizes. |
| Settings and updates | Settings after restart and update, behavior during an interrupted preference save, and recovery paths with known-good images under controlled conditions. |
| Live infrastructure | Real service events, freshness after reconnects, and OpenWrt behavior on the setups explicitly tested. |

Publish results with the evidence type identified as build, fixture, or physical device. See [testing](docs/TESTING.md) and [recovery limits](docs/OTA_AND_RECOVERY.md).

## 3. Prepare V0.5 environmental insights for a public preview

- **Trends and short-horizon warnings.** Show recent sensor history, flag a possible threshold crossing when the trend supports it, and test how warnings behave with noisy, sparse, or stale readings.
- **Outdoor-aware ventilation.** Combine indoor measurements with modeled outdoor PM and weather when those feeds are fresh. Keep indoor guidance available when the feed or clock is unavailable. Show the source and communicate uncertainty.
- **Manual action tracking.** Let users record opening a window or starting a purifier and compare the readings before and after. The user operates the equipment.
- **OLED and dashboard.** Validate the Outlook, Ventilation, and Action pages shown in the development photos. Check agreement between the device and dashboard, including when a feed expires or the connection drops.
- **Release checks.** Measure false and missed warnings on representative traces, test ordinary room events on hardware, confirm memory and MQTT payload limits, and verify settings migration and update behavior on the exported build.

## 4. Qualify a first installation from factory firmware

1. Pin the exact model, board, panel, factory firmware, and installer version for a candidate route. An existing maintained installer can qualify if its migration to Smart Room Assistant is demonstrated.
2. Check that the route preserves the expected partition layout and factory data. Identify what can be backed up, when each recovery option applies, and which failures may require physical access.
3. Demonstrate the full journey from stock through first boot and a subsequent authenticated OTA update. Verify the sensors, OLED, touch, Wi-Fi, settings, and recovery limits on that combination.
4. Publish beginner steps, compatibility and stop conditions, and a sanitized run record. Until that evidence exists, owners on factory firmware can try the dashboard demo while compatible existing ESPHome installations use the developer-preview update route.

See [stock installation status](docs/STOCK_INSTALLATION.md) for the candidate routes and evidence.

## 5. Broaden support after the first validated combinations

- Test additional hardware and panels individually and publish each result in the compatibility matrix.
- Verify the Python host and experimental OpenWrt adapters in more real deployments, including unavailable services, stale data, and reconnects.
- Test multiple monitors side by side with separate MQTT namespaces, isolated controls, and per-device status. Current guidance assumes one monitor per configured namespace.
- Improve examples, diagnostics, and troubleshooting using reports from people following the public instructions.

See [Contributing](CONTRIBUTING.md) for what to include in a hardware, setup, or feature report.
