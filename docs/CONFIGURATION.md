# Configuration reference

Choose the [firmware profile](FEATURE_PROFILES.md) first. Copy [secrets.example.yaml](../secrets.example.yaml) to `secrets.yaml` beside the firmware YAML. Keep that file and built firmware private. Dashboard, weather, and infrastructure JSON files belong outside the source tree.

## Firmware

| Setting | What to enter |
| --- | --- |
| `wifi_ssid`, `wifi_password` | The monitor’s 2.4 GHz Wi-Fi network and password. |
| `api_key` | A unique 32-byte base64 encryption key for Home Assistant ([Home Assistant setup](HOME_ASSISTANT.md)). See [README credentials](../README.md#build-and-flash-the-firmware). |
| `ota_password`, `ap_password` | Separate passwords for native OTA and the fallback Wi-Fi access point. |
| `web_username`, `web_password` | Credentials for the monitor’s built-in Web UI. |
| `mqtt_broker`, `mqtt_username`, `mqtt_password` | Connected only. Use a local broker and a scoped account. |
| `timezone` | Substitution in `cgdn1_prod.yaml`. Defaults to UTC. Set it for local clock and night hours. |
| `mqtt_device_namespace` | Substitution for the Connected device topic prefix, default `cgdn1`. Match it on the dashboard. |
| `dashboard_url` | Optional local dashboard URL for the device’s Page Manager link. |

## Optional host services

| Example | Fields to configure |
| --- | --- |
| [Dashboard](../examples/dashboard.example.json) | Set `dashboard.username` and `dashboard.password`, then `mqtt.broker`, `mqtt.port`, broker credentials, and `mqtt.device_namespace`. The loopback host binds `127.0.0.1:8768` (`backend.py`) and serves read-only live MQTT telemetry plus fixture mode; full MQTT control runs in the experimental OpenWrt adapter (`integrations/dashboard/router/`). See [Dashboard](DASHBOARD.md). |
| [Weather](../examples/weather.example.json) | Set `enabled`, `latitude`, `longitude`, and broker fields. Choose `modules.weather`, `modules.aqi`, and `modules.forecast`. `interval_seconds` defaults to 1200. The provider receives the coordinates you enter. See [Weather and AQI](WEATHER_AQI.md). |
| [Infrastructure](../examples/infrastructure.example.json) | Set `enabled`, the broker fields, and the chosen flag in `modules`. Configure only its matching block under `collectors`. See [Infrastructure](INFRASTRUCTURE.md) for prerequisites and startup commands. |

Use separate dashboard, broker and device credentials. Plain MQTT and embedded Digest HTTP have no transport encryption. See the [security policy](../SECURITY.md). Indoor readings continue when optional feeds or valid time are unavailable.
