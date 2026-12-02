# Configuration

Keep secrets and all deployment configs local/outside Git. Start from the reviewed examples; null/placeholder credentials and coordinates are deliberately invalid until supplied. Generate unique API encryption, OTA/AP and embedded Web credentials. Standalone requires no broker secrets. Default timezone is UTC, locally configurable.

Connected config enables broker, device namespace, dashboard and provider modules individually. Never reuse dashboard/broker admin credentials. Default dashboard bind is loopback/authenticated; network exposure requires configured local TLS. No wildcard CORS or direct browser MQTT credentials. Page Manager/dashboard URL is configurable.

Weather/AQI coordinates are opt-in external publisher config and sent to the provider; do not log query URLs. Infrastructure inventory defaults empty, collectors disabled, no prescribed hosts/mounts/schedules. No personal four-router architecture is required. Copying examples does not install services, modify cron or contact hardware.

Time/context loss must yield honest unavailable/stale states while indoor monitoring continues. Plain MQTT/Digest HTTP are not encrypted transport. See security and module guides before network exposure.

For weather, set the top-level `enabled` flag and configure the individual weather/AQI/forecast flags in `modules`. Supply explicit coordinates and a private broker endpoint. Run `python tools/cgdn1_weather_publish.py --config PATH_TO_LOCAL_CONFIG`. The feature is off in the supplied example.
