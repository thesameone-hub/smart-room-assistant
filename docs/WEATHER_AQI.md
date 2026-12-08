# Set up weather, outdoor AQI, and forecasts

The optional Python publisher fetches weather and outdoor air-quality estimates from Open-Meteo, then sends them through your local MQTT broker to the Connected firmware or dashboard. The CGDN1 measures indoor conditions locally and continues indoor monitoring when the publisher is off or the data expires.

## Quick start

1. Set up the Connected firmware and broker. Copy [the weather example](../examples/weather.example.json) to a private location outside the repository.
2. Set `enabled` to `true`. Enter latitude, longitude, and broker connection details. Choose `weather`, `aqi`, and `forecast` under `modules`. Forecast can run independently of the current-weather feed.
3. Run one fetch and publish cycle from the repository root:

   ```text
   python tools/cgdn1_weather_publish.py --config PATH_TO_LOCAL_CONFIG --once
   ```

4. Wait for the next refresh cycle (default `1200 s`). Note the generic Python publisher emits `home/outdoor/weather`, `home/outdoor/aqi`, and `home/outdoor/forecast`, while **hourly AQI bars (`home/outdoor/aqi_forecast`)** are emitted by the experimental OpenWrt router script (`integrations/weather/cgdn1-weather.sh` + `integrations/weather/cgdn1-aqi-forecast.uc`, alongside `integrations/weather/cgdn1-forecast.uc` installed as `/usr/libexec/cgdn1-forecast.uc`). Without `aqi_forecast`, Insights/Ventilation omit the 12h outdoor PM2.5 outlook strip cleanly.

The publisher sends the coordinates you supply to Open-Meteo. Keep them out of shared configs and logs. Outdoor AQI and forecasts are modeled estimates. See [provider credits and terms](CREDITS.md).

## If the data is missing

- **Config rejected:** Check that the file is outside the repository, the coordinates are numeric, and the broker address and credentials are valid.
- **Provider unavailable or quota reached:** Look for the publisher's status message. Leave the normal retry and polling intervals in place.
- **Dashboard shows stale or unavailable:** Confirm the feed is enabled, compare the topic names, and check device time for time-dependent OLED features.

## Publisher requirements for contributors

Coordinates belong in an external local config file with restricted permissions, not source, firmware substitutions, sample home locations or logs. Require explicit latitude/longitude and opt-in enablement. Template values are null/placeholders and must fail validation until replaced. Accept broker host/port/credentials and configured context topics; preserve private-network restrictions intentionally or generalize through validated host options without exposing WAN listeners. Never log full query URLs, credentials or coordinate-bearing responses. Explain that requests send location and network metadata to the provider.

Use HTTPS provider requests, bounded response/payload sizes, timeouts, validated finite ranges, exponential bounded retry and no tight retry loops. Retain normal publish cadence within current free-tier API limits (`< 10,000` calls/day, `< 5,000` calls/hour, `< 600` calls/minute); 15–30 minute context polling is a reasonable existing bound, not an exemption from endpoint quotas. Respect 429/backoff and cache/avoid duplicate fetches. Optional endpoint selection must be explicit and validated; never silently switch to a paid endpoint. Free API terms prohibit commercial use; users or distributors needing commercial use or different terms must arrange an appropriate commercial plan or service without making it a project dependency.

Normalize weather/AQI and forecast to existing contracts, retain timestamps/TTL/source metadata and reject future/stale/malformed values. Generate the existing bounded forecast horizon; do not expand firmware history or payloads. AQI is modelled outdoor data and must never be described as a local sensor measurement. Indoor advice must fall back cleanly if context/time/provider is unavailable.

## Attribution requirements

| Surface | Current implementation (`v1.0.0-rc3`) |
|---|---|
| Dashboard Overview & Weather views | Linked Open-Meteo / CAMS Global (CC BY 4.0) notice and link to `/weather-credits.html` |
| Dedicated credits page (`/weather-credits.html`) | Full Open-Meteo, CAMS Global acknowledgement, CC BY 4.0 license, normalization note, and API terms |
| OLED Forecast page | Draws `Open-Meteo.com` at the bottom when forecast rows are present (`forecast_layout.h`) |
| OLED Forecast detail card, Clock, Ventilation & Outlook | Label modeled values (`Out model`, `US AQI model`, `PM2.5 model`, `Model estimate (µg/m³)`); do not repeat `Open-Meteo.com` or `CAMS` on the small screen |
| Public docs & notices | Full Open-Meteo, CAMS Global, CC BY 4.0, coordinate-privacy, noncommercial API-term, and free-tier rate-limit disclosures |
| Synthetic previews & fixtures | Explicitly labelled synthetic |

Use [Open-Meteo](https://open-meteo.com/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), [data license](https://open-meteo.com/en/licence), [CAMS attribution guidance](https://open-meteo.com/en/docs/air-quality-api#citation) and [usage terms](https://open-meteo.com/en/terms). On the non-clickable 160x128 OLED, on-screen `Open-Meteo.com` relies on CC BY 4.0 Section 3(a)(2) reasonable-manner attribution backed by full clickable links in the dashboard and docs; review Open-Meteo's stricter clickable-link wording if redistributing or using commercially. Do not imply provider endorsement. API consumption does not incorporate Open-Meteo's AGPL server source.

## Implementation and tests

The [Python publisher](../tools/cgdn1_weather_publish.py) and OpenWrt scripts (`integrations/weather/`) supply provider data. The dashboard renders source labels and links to `/weather-credits.html`. Firmware draws `Open-Meteo.com` on the OLED Forecast screen and uses compact model labels on Clock and Ventilation. Use [publisher tests](../tests/test_weather_publish.py) and `tests/test_forecast_layout.py` when changing the feed contract or forecast screen.

Verify null/missing coordinates fail before requests; mock all HTTP/MQTT; no network calls in tests. Cover quota errors, stale/future time, malformed/out-of-range values, forecast payload bounds and disabled modules. Frontend tests assert credits remain visible in desktop/mobile views; OLED render tests assert data and `Open-Meteo.com` credit across shifts without clipping. See [Credits](CREDITS.md).
