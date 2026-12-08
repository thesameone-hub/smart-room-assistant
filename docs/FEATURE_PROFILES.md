# Feature profiles

| I want to… | Start with | What you need |
| --- | --- | --- |
| See what the dashboard looks like | [Browser demo](../README.md#try-the-dashboard-demo-no-device-needed) | A computer and browser. The demo uses sample data. |
| Read indoor air quality and connect Home Assistant | **Standalone** (`cgdn1_prod.yaml`) | A compatible monitor, 2.4 GHz Wi-Fi, and optional Home Assistant ([Home Assistant setup](HOME_ASSISTANT.md)). |
| Add the local browser dashboard, history archive, or outdoor weather/AQI | **Connected** (`cgdn1_prod_mqtt.yaml`) | Use `cgdn1_prod_mqtt.yaml` with an MQTT broker (keeps Home Assistant native API active too). |
| Show my downloads, NAS, backups, or network status | **Experimental Infrastructure** | Use the Connected firmware and broker. Run only the collector you need for a service you already operate. |

Start with [installation](INSTALLATION.md) for firmware, [Home Assistant setup](HOME_ASSISTANT.md) for ESPHome native API integration, [dashboard setup](DASHBOARD.md) for local browser views and Page Manager, [weather setup](WEATHER_AQI.md) for external feeds, or [infrastructure setup](INFRASTRUCTURE.md) for collectors. Infrastructure feeds can run independently of the dashboard and weather publisher.

The Connected dashboard exposes page ordering and visibility rules, clock layouts, lighting, and message composition. The enabled feeds determine which data-dependent pages have current readings. Missing or expired data appears unavailable or is hidden by the page rules. Configure one monitor per MQTT namespace (`cgdn1` by default). The experimental network collector supports up to four user-selected targets.

The Python dashboard (`backend.py`) uses HTTP Basic Auth with a failed-login limiter on loopback (`127.0.0.1`) and serves live MQTT read-only; the experimental OpenWrt CGI gateway (`router/http.uc`) requires operator credentials (`set_password.sh`) and HTTPS on port `8089` alongside same-`/24` LAN, `Host`, `Origin`, and CSRF checks ([Dashboard setup](DASHBOARD.md)). Use the authenticated embedded device Web UI or native OTA for calibration, restart, and firmware updates.
