# Feature profiles

| I want to… | Start with | What you need |
| --- | --- | --- |
| See what the dashboard looks like | [Browser demo](../README.md#try-the-dashboard-without-a-device) | A computer and browser. The demo uses sample data. |
| Read indoor air quality and use the device screen or local web controls | **Standalone** | A compatible monitor and local Wi-Fi for browser access or updates. Use `cgdn1_prod.yaml`. |
| Add a local browser dashboard, outdoor context, or forecast | **Connected** | Use `cgdn1_prod_mqtt.yaml` with an MQTT broker. Run the optional dashboard and weather publisher on a Python host. |
| Show my downloads, NAS, backups, or network status | **Experimental Infrastructure** | Use the Connected firmware and broker. Run only the collector you need for a service you already operate. |

Start with [installation](INSTALLATION.md) for firmware, [dashboard setup](DASHBOARD.md) for local controls and Page Manager, [weather setup](WEATHER_AQI.md) for external feeds, or [infrastructure setup](INFRASTRUCTURE.md) for collectors. Home Assistant and OpenWrt are optional. Infrastructure feeds can run independently of the dashboard and weather publisher.

The Connected dashboard exposes page ordering and visibility rules, clock layouts, lighting, and message composition. The enabled feeds determine which data-dependent pages have current readings. Missing or expired data appears unavailable or is hidden by the page rules. Configure one monitor per MQTT namespace. The experimental network collector supports up to four user-selected targets.

The dedicated dashboard requires authentication. Use the authenticated device interface or the applicable native OTA path for maintenance such as calibration, restart, and firmware updates.
