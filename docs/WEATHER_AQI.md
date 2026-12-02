# Set up weather, outdoor AQI, and forecasts

The optional Python publisher fetches weather and outdoor air-quality estimates from Open-Meteo, then sends them through your local MQTT broker to the Connected firmware or dashboard. The CGDN1 measures indoor conditions locally. It continues indoor monitoring when the publisher is off or the data expires.

## Quick start

1. Set up the Connected firmware and broker. Copy [the weather example](../examples/weather.example.json) to a private location outside the repository.
2. Set `enabled` to `true`. Enter latitude, longitude, and broker connection details. Choose the `weather`, `aqi`, and `forecast` flags under `modules`. Forecast can run independently of the current-weather feed.
3. Run one fetch and publish cycle from the repository root with the Python dependencies installed.

   ```text
   python tools/cgdn1_weather_publish.py --config PATH_TO_LOCAL_CONFIG --once
   ```

4. If you use the [dashboard](DASHBOARD.md), enable the same feeds in its config. When the broker and topics match, Weather or Overview should show provider data and timestamps. The default topics are `home/outdoor/weather`, `home/outdoor/aqi`, and `home/outdoor/forecast`. If you change `feed_topics`, match the publisher, firmware substitutions, and dashboard.
5. Remove `--once` to keep the publisher running. The example refresh interval is 20 minutes. The configured range is 15 to 30 minutes.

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

| Surface | Required content/behavior |
|---|---|
| Dashboard weather/forecast view | Visible linked “Weather data by Open-Meteo”, link to CC BY 4.0 and a short normalization/model disclosure beside the data |
| Dashboard air-quality view/cards | Visible “Air-quality data: CAMS via Open-Meteo” with Open-Meteo and CAMS provider acknowledgement links; CC BY 4.0 and modelled-data wording |
| Overview widget | Nearby short linked provider credit when it displays provider data; do not rely only on a separate About page |
| OLED Weather Clock/Forecast/context pages | Legible `Open-Meteo` credit; where AQI is displayed include `CAMS`. Provide a local dashboard Credits link/full-terms view reachable from that context. Show compact local credits URL or an explicit Credits navigation affordance, not a claim that a README alone meets provider requirements |
| OLED ventilation advice driven by provider context | Source indicator such as `CAMS / Open-Meteo`, or source-detail line associated with that advice; preserve reading legibility and central shift margins |
| Public docs/notices | Source and CC BY links, changes/normalization disclosure, CAMS acknowledgement, endpoint terms and coordinates privacy |
| Synthetic preview/fixtures | Mark fixture data synthetic; do not imply real provider provenance for invented readings |

Use [Open-Meteo](https://open-meteo.com/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), [data license](https://open-meteo.com/en/licence), [CAMS attribution guidance](https://open-meteo.com/en/docs/air-quality-api) and [usage terms](https://open-meteo.com/en/terms). Keep a full Credits page including the provider acknowledgement appropriate to the selected AQI dataset/domain. Do not imply provider endorsement. API consumption does not incorporate its AGPL server source.

The OLED must remain readable at 160×128: use the existing small pinned font and short source line, measuring the complete ink bounds across all shifts. If the chosen composition cannot fit data plus readable credit, use an existing page configuration/layout variant or add a small source-detail view without changing persisted page IDs. Do not silently remove credits. Record the credit presentation against the provider's requirements; a link on paper is not proof of compliant final UI.

## Implementation and tests

The [Python publisher](../tools/cgdn1_weather_publish.py) supplies provider data. The dashboard renders its source labels and links to the full credits. Firmware uses compact source labels on the OLED. Use the [publisher tests](../tests/test_weather_publish.py) when changing the feed contract.

Verify null/missing coordinates fail before requests; mock all HTTP/MQTT; no network calls in tests. Cover quota errors, stale/future time, malformed/out-of-range values, forecast payload bounds and disabled modules. Frontend tests assert credits remain visible in desktop/mobile views; OLED render tests assert data and credit at all 25 shifts without clipping. No real location/provider request is needed for preparation. A genuine unresolved selected-provider term can hold that provider adapter specifically, not unrelated Connected features.

The AQI request selects CAMS Global explicitly. The dashboard and embedded Web UI link to the credits for that source. [Credits](CREDITS.md)
