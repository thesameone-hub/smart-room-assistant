# Offline Behaviour & Battery Operation — Smart Room Assistant (CGDN1)

This document records device-level behaviour when Wi-Fi, the MQTT broker, the companion OpenWrt Router, or Home Assistant are unavailable, together with battery monitoring and low-battery behaviour. Every statement below is grounded in `cgdn1_prod.yaml`, `packages/prod_mqtt.yaml`, `components/cgdn1_boot/`, `components/cgdn1_display/`, `components/cgdn1_led/`, `components/cgdn1_notify/`, and `components/cgdn1_mqtt/`. Items requiring physical hardware measurement or live soak observation are explicitly marked **UNVERIFIED**.

---

## 1. Condition Matrix

| Condition | Display Behaviour | RGB LED | Notifications | Data Loss / Recovery |
|---|---|---|---|---|
| **Wi-Fi unavailable / disconnected** (`cgdn1_prod.yaml:98-106, 1610-1629, 3296-3309, 4101-4105`) | Boot splash shows `"starting..."` / `"connecting Wi-Fi"` for up to `15 s`, then renders normal local pages. System Info shows `IP: --`, `MQTT: Offline`, `Wi-Fi: Offline`. Clock/night schedule/freshness depend on SNTP `wall_clock`: if never synced since boot (`!clock.is_valid()`), wall-time features cannot evaluate; if synced earlier, ESP32 RTC continues (**RTC drift UNVERIFIED**). Fallback AP (`"${name} Fallback"`, Captive Portal) opens after `ap_timeout: 1min`. | Unaffected (`led_controller.h` uses local sensor/advisor/OTA/notify state only). | Local advisor popups (`advisor.h` -> `notify_q`) continue normally. Manual `net_status_popup` shows `"WiFi disconnected — Fallback AP: ..."` for `12 s`. Remote API/Web/MQTT pushes cannot arrive. | Local sensors, `tcomp`, `trends.h` (32-sample RAM ring), `advisor.h`, and NVS `PagePreferences` continue. **Important:** `wifi.reboot_timeout` is unset in `cgdn1_prod.yaml`, so ESPHome's default `15min` Wi-Fi reboot applies; a reboot clears RAM trends, 6h sparklines, `history_log`, and volatile V0.7 customizations. |
| **MQTT broker unavailable (Wi-Fi up)** (`packages/prod_mqtt.yaml:17-35, 674-742`; `cgdn1_prod.yaml:1447-1501, 1820, 4098`) | `mqtt.reboot_timeout: 0s`, `wait_for_connection: false` — device never reboots. System Info shows `MQTT: Local`. After `180 s` (`mqtt_outage`) following a prior connection, Network page attention (`context.infra_attention[3]`) activates and `infra_known[0..3]` clear. Cached outdoor weather/AQI/forecast expire after `CONTEXT_AGE = 7200 s` (`contracts.h:13`), hiding outdoor clock fields and setting `VentilationEngine` to `UNAVAILABLE`. | Unaffected (local indoor AQI/advisor/notify). | Local advisor popups continue. Inbound `cgdn1/notify/push` cannot arrive; `cgdn1/notify/response` outcomes are skipped while `!broker->is_connected()` (`cgdn1_prod.yaml:1820`). | `cgdn1/telemetry/{summary,intel,history}` publishing is skipped while disconnected (`prod_mqtt.yaml:675`). On reconnect, `birth_message` (`"state":"online"`, QoS 1 retained) republishes, retained topics re-deliver, and `history_log` replays its 16-entry RAM ring (deduplicated by `boot` + `sequence`). Last Will (`"state":"offline"`) on hard power loss: **UNVERIFIED** (`KI-13`). |
| **Router unavailable (e.g., daily 04:00 AM reboot)** (`docs/OPENWRT_INTEGRATION.md`, `docs/HISTORY.md`) | If Wi-Fi AP stays up: identical to MQTT broker unavailable. If Wi-Fi drops with Router: identical to Wi-Fi unavailable (Fallback AP at `1 min`; ESPHome default `15 min` Wi-Fi reboot if outage exceeds `15 min`). | Unaffected. | Same as MQTT / Wi-Fi row above; Router companion alerts (Transmission/NAS/Backup/Network) pause until Router collectors restart. | Router `/tmp` caches and unsaved RAM history clear on reboot; disk archive restores when drive spins up under `awake`/`daily` policy (`docs/HISTORY.md`). Whole-router `04:00` reboot cycle on physical hardware: **UNVERIFIED** (`KI-13`, `KI-15`, `KI-17`). |
| **Home Assistant unavailable (Wi-Fi up)** (`cgdn1_prod.yaml:160-161`) | `api.reboot_timeout: 0s`. SNTP clock, local Digest Web UI (`port: 80`, `local: true`), OLED, advisor, and MQTT operate normally with zero degradation. | Unaffected. | Local advisor popups and MQTT notifications continue; only HA Native API `notify_push` / `set_outdoor_context` calls are absent. | Zero local data loss; HA misses only un-polled real-time entity state transitions during the disconnect. |
| **On battery — normal (`> 15%`, `>= 3300 mV`)** (`cgdn1_prod.yaml:573-630, 725, 3169-3192, 4106-4107`) | System Info shows `Battery <V> (<%)`. Clock page battery icon is hidden on USB and shown on battery per `battery_icon` preference (**physical unplugged icon UNVERIFIED**, `KI-03`). `tcomp` receives `usb=false`, `vbat_mv`, `ichg_ma`, `batt_pct` every `1 s`. | Unaffected (follows configured LED mode). | Unaffected. | Normal operation. Battery runtime, Wi-Fi TX voltage sag, and OLED active/dim/sleep current draw: **UNVERIFIED**. |
| **On battery — low (`<= 15%` or `< 3300 mV`)** (`cgdn1_prod.yaml:88, 1435-1439`; `cgdn1_boot.cpp:305-327`; `battery_guard.h`) | When `!usb_power && battery_level <= 15%`, `context.info_sig` sets the `bat_low` bit (`cgdn1_prod.yaml:1437-1438`), enabling System Info attention if Smart Page attention is active. No dedicated low-battery OLED popup exists. | No dedicated low-battery LED override. | No dedicated low-battery OLED notification card. After `3` consecutive `60 s` readings `< 3300 mV` (`> 2500 mV` floor), `cgdn1_boot` logs `ESP_LOGW` (`Action::WARN_ONLY`). | **`low_battery_cutoff: false`** in `cgdn1_prod.yaml:88` — firmware does **not** cut power; hardware BMS/brownout eventually drops power (exact cutoff voltage & graceful NVS flush before brownout: **UNVERIFIED**). Unflushed `PagePreferences` (up to `5 min` window) and all RAM buffers are lost on sudden power drop. |
| **Battery idle auto-off (`battery_auto_off_min > 0`)** (`cgdn1_prod.yaml:2299, 3169-3181`; `battery_auto_off.h`; `cgdn1_boot.cpp:352-372`) | Disabled by default (`0`). **Code defect:** when `should_auto_power_off()` returns `true`, `cgdn1_prod.yaml:3180` calls `id(boot).power_off_long_press()`, which rejects the call at `cgdn1_boot.cpp:359` (`if (gpio_get_level(BUTTON_PIN) != 0) return;`) because the rear button is not held. Device remains powered on. | Remains active (power-off aborted). | Logs `"long press ignored: GPIO36 no longer reads pressed"`; no UI popup. | No power-off occurs until fixed with a dedicated non-button power-off entry point. |

---

## 2. Battery Subsystem Details (Code-Proven)

- **Sensing (`cgdn1_prod.yaml:573-630, 725`):**
  - `battery_voltage`: ADC `GPIO39`, `12db` attenuation, 8-sample average, `60 s` interval, `multiply: 2.0`. Calls `id(boot).check_battery_voltage(x)`.
  - `battery_level`: 101-point stock mV-to-% lookup table (`4200 mV` -> `100%`, `3308 mV` -> `7%`, `<= 2900 mV` -> `0%`).
  - `charge_current`: ADC `GPIO35`, `2.5db` attenuation, 8 samples, `60 s` interval.
  - `usb_power`: `GPIO34` active-low (`gpio_get_level(GPIO_NUM_34) == 0` in `cgdn1_boot.cpp:108`).
- **Low-battery guard (`battery_guard.h`, `cgdn1_boot.cpp:305-327`):**
  - Thresholds: `NO_READING_FLOOR_MV = 2500`, `STARTUP_MIN_MV = 3400`, `SHUTDOWN_MV = 3300`, `CONSECUTIVE_LOW_REQUIRED = 3`.
  - `should_refuse_startup()` is defined and host-tested in `battery_guard.h:25-31` but is **not invoked** in `cgdn1_boot.cpp`.
  - When `low_battery_cutoff: true` (non-trial), `PowerOff::LOW_BATT_RAIL_OFF` drops `GPIO13`, waits `300 ms` (`RAIL_SETTLE_MS`), aborts if USB is connected, then releases `GPIO23` hold and drives `GPIO23` low.
- **Power-hold latch (`cgdn1_boot.cpp:73-77`):** Constructor priority `101` drives `GPIO23`, `GPIO13`, and `GPIO18` HIGH before ESPHome setup.

---

## 3. Items Requiring Hardware Measurement (**UNVERIFIED**)

- Full-charge battery runtime under active/dim/sleep OLED profiles and Wi-Fi/MQTT traffic.
- Battery ADC accuracy and voltage sag during Wi-Fi TX bursts.
- Actual BMS / ESP32 brownout cutoff voltage when `low_battery_cutoff: false`.
- Physical OLED unplugged battery icon rendering (`KI-03`).
- ESP32 RTC clock drift during extended Wi-Fi/SNTP outages.
- MQTT Last Will (`"state":"offline"`) delivery on sudden power loss and scheduled host router reboot recovery.
