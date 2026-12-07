# Set up weather, outdoor AQI, and forecasts

The optional Python publisher fetches weather and outdoor air-quality estimates from Open-Meteo, then sends them through your local MQTT broker to the Connected firmware or dashboard. The CGDN1 measures indoor conditions locally. It continues indoor monitoring when the publisher is off or the data expires.

## Quick start

1. Set up the Connected firmware and broker. Copy [the weather example](../examples/weather.example.json) to a private location outside the repository.
2. Set `enabled` to `true`. Enter latitude, longitude, and broker connection details. Choose `weather`, `aqi`, and `forecast` under `modules`. Forecast can run independently of the current-weather feed.
3. Run one fetch and publish cycle from the repository root:

   ```text
   python tools/cgdn1_weather_publish.py --config PATH_TO_LOCAL_CONFIG --once
   ```

4. Wait for the next refresh cycle (default `1200 s`). Note the generic Python publisher emits `home/outdoor/weather`, `home/outdoor/aqi`, and `home/outdoor/forecast`, while **hourly AQI bars (`home/outdoor/aqi_forecast`)** are produced only by the experimental OpenWrt router script (`integrations/weather/cgdn1-weather.sh` + `integrations/weather/cgdn1-aqi-forecast.uc`). Without `aqi_forecast`, Insights/Ventilation omit the 12h outdoor PM2.5 outlook strip cleanly.

The publisher sends the coordinates you supply to Open-Meteo. Keep them out of shared configs and logs. Outdoor AQI and forecasts are modeled estimates. See [provider credits and terms](CREDITS.md).

## If the data is missing

- **Config rejected:** Check that the file is outside the repository, the coordinates are numeric, and the broker address and credentials are valid.
- **Provider unavailable or quota reached:** Look for the publisher's status message. Leave the normal retry and polling intervals in place.
- **Dashboard shows stale or unavailable:** Confirm the feed is enabled, compare the topic names, and check device time for time-dependent OLED features.

## Publisher requirements for contributors

Coordinates belong in an external local config file with restricted permissions, not source, firmware substitutions, sample home locations or logs. Require explicit latitude/longitude and opt-in enablement. Template values are null/placeholders and must fail validation until replaced. Accept broker host/port/credentials and configured context topics; preserve private-network restrictions intentionally or generalize through validated host options without exposing WAN listeners. Never log full query URLs, credentials or coordinate-bearing responses. Explain that requests send location and network metadata to the provider.

Use HTTPS provider requests, bounded response/payload sizes, timeouts, validated finite ranges, exponential bounded retry and no tight retry loops. Retain normal publish cadence within current provider limits; 15–30 minute context polling is a reasonable existing bound, not an exemption from endpoint quotas. Respect 429/backoff and cache/avoid duplicate fetches. Optional endpoint selection must be explicit and validated; never silently switch to a paid endpoint. Free API terms restrict noncommercial use; users needing other terms may configure their own lawful service arrangement, without making it a project dependency.

Normalize weather/AQI and forecast to existing contracts, retain timestamps/TTL/source metadata and reject future/stale/malformed values. Generate the existing bounded forecast horizon; do not expand firmware history or payloads. AQI is modelled outdoor data and must never be described as a local sensor measurement. Indoor advice must fall back cleanly if context/time/provider is unavailable.

## Attribution requirements

| Surface | Current implementation (`v1.0.0-rc3`) |
|---|---|
| Dashboard Overview & Weather views | Linked Open-Meteo / CAMS Global (CC BY 4.0) notice and link to `/weather-credits.html` |
| Dedicated credits page (`/weather-credits.html`) | Full Open-Meteo, CAMS Global acknowledgement, CC BY 4.0 license, normalization note, and API terms |
| OLED Clock & Ventilation pages | Label modeled estimates on-screen (`Out model`, `US AQI model`, `PM2.5 model`, `Model estimate (µg/m³)`) within the fixed 160x128 geometry |
| OLED Forecast & Air Assistant pages | Fixed rc3 160x128 geometry omits provider names to avoid overlapping or shifting readings; attribution relies on the browser dashboard and docs ([CREDITS.md](CREDITS.md)) |
| Public docs & notices | Full Open-Meteo, CAMS Global, CC BY 4.0, coordinate-privacy, and noncommercial API-term disclosures |
| Synthetic previews & fixtures | Explicitly labelled synthetic |

Use [Open-Meteo](https://open-meteo.com/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), [data license](https://open-meteo.com/en/licence), [CAMS attribution guidance](https://open-meteo.com/en/docs/air-quality-api) and [usage terms](https://open-meteo.com/en/terms). Keep a full Credits page including the provider acknowledgement appropriate to the selected AQI dataset/domain. Do not imply provider endorsement. API consumption does not incorporate its AGPL server source.

The OLED keeps fixed 160x128 rc3 coordinates across all 25 pixel shifts ([CREDITS.md](CREDITS.md)).

## Implementation and tests

The [Python publisher](../tools/cgdn1_weather_publish.py) supplies provider data. The dashboard renders its source labels and links to the full credits. Firmware uses compact source labels on the OLED. Use the [publisher tests](../tests/test_weather_publish.py) when changing the feed contract.

Verify null/missing coordinates fail before requests; mock all HTTP/MQTT; no network calls in tests. Cover quota errors, stale/future time, malformed/out-of-range values, forecast payload bounds and disabled modules. Frontend tests assert credits remain visible in desktop/mobile views; OLED render tests assert data and credit at all 25 shifts without clipping. No real location/provider request is needed for preparation. A genuine unresolved selected-provider term can hold that provider adapter specifically, not unrelated Connected features.

The AQI request selects CAMS Global explicitly. See [Credits](CREDITS.md).
