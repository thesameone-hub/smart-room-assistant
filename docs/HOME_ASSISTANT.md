# Set up Home Assistant (ESPHome native API)

> Home Assistant is optional. The encrypted ESPHome API is part of both production profiles, but pairing with a Home Assistant instance has not been verified for this release candidate.

Both firmware profiles — **Standalone** (`cgdn1_prod.yaml`) and **Connected** (`cgdn1_prod_mqtt.yaml`, which includes `cgdn1_prod.yaml`) — include ESPHome's encrypted native API (`api:`), though live pairing with a Home Assistant instance has not been verified for this release candidate. You can configure the monitor to connect to Home Assistant over native API, use MQTT alongside or independently, or run without either (`reboot_timeout: 0s` prevents restarts when Home Assistant is offline).

## Prerequisites

- The monitor compiled and running `cgdn1_prod.yaml` or `cgdn1_prod_mqtt.yaml` with a valid 32-byte base64 `api_key` in `secrets.yaml` ([Installation guide](INSTALLATION.md)).
- Home Assistant on the same local network with mDNS reachable (or the monitor's LAN IP address).

## Add the device in Home Assistant

1. Open Home Assistant and go to **Settings -> Devices & services**.
2. If mDNS discovers the device automatically under **Discovered** (default name `Smart Room Assistant` / `cgdn1-prod`), click **Configure**. Otherwise click **Add integration -> ESPHome** and enter the monitor's `.local` hostname or LAN IP (port `6053`).
3. When prompted for the encryption key, paste your `api_key` from `secrets.yaml`.

## Exposed controls & native service actions

Home Assistant receives the indoor air-quality entities, advisor states, and device controls defined in `cgdn1_prod.yaml`. The firmware also registers native ESPHome actions (`esphome.<device_name>_<action>`) for automations:

- **Outdoor weather & AQI context:** `set_outdoor_context` (`outdoor_pm25`, `outdoor_temp`), `set_outdoor_weather` (`outdoor_pm25`, `outdoor_temp`, `weather_code`) — lets Home Assistant automations supply outdoor context even in Standalone mode without running the separate MQTT weather publisher.
- **Notifications:** `notify_push` (`title`, `body`, `ttl_s`, `wake`, `left_label`, `right_label`, `urgent`).
- **Productivity & screen control:** `productivity_control` (`command`), `show_oled_page` (`page`), `restore_oled_pages`.
- **OLED & LED customization:** `configure_pages`, `configure_smart_pages`, `configure_widget_page`, `configure_page_dwell`, `configure_touch_mappings`, `configure_clock`, `configure_clock_summary`, `configure_led_behaviour`, `configure_palette_colour`, `restore_display_blob`.

## Using Home Assistant with MQTT

- **Native API only (Standalone, `cgdn1_prod.yaml`):** No MQTT broker needed. Use Home Assistant cards and automations (`set_outdoor_weather`, `notify_push`) directly.
- **Native API + MQTT (`cgdn1_prod_mqtt.yaml`):** Enables the local browser dashboard, history archive, Weather/AQI MQTT publisher, and optional infrastructure collectors while keeping Home Assistant native API active at the same time.
