# Optional weather, AQI and forecast implementation

Retain these Connected modules. Attribution/licensing is a concrete implementation requirement, not a deferral reason. Base on `tools/cgdn1_weather_publish.py`, existing v1 context/forecast contracts, frontend weather views and synthetic fixtures. Add no paid service requirement. A user can disable all provider modules while keeping dashboard/MQTT operation.

## Configuration and provider behavior

Coordinates belong in an external local config file with restricted permissions, not source, firmware substitutions, sample home locations or logs. Require explicit latitude/longitude and opt-in enablement. Template values are null/placeholders and must fail validation until replaced. Accept broker host/port/credentials and configured context topics; preserve private-network restrictions intentionally or generalize through validated host options without exposing WAN listeners. Never log full query URLs, credentials or coordinate-bearing responses. Explain that requests send location and network metadata to the provider.

Use HTTPS provider requests, bounded response/payload sizes, timeouts, validated finite ranges, exponential bounded retry and no tight retry loops. Retain normal publish cadence within current provider limits; 15–30 minute context polling is a reasonable existing bound, not an exemption from endpoint quotas. Respect 429/backoff and cache/avoid duplicate fetches. Optional endpoint selection must be explicit and validated; never silently switch to a paid endpoint. Free API terms restrict noncommercial use; users needing other terms may configure their own lawful service arrangement, without making it a project dependency.

Normalize weather/AQI and forecast to existing contracts, retain timestamps/TTL/source metadata and reject future/stale/malformed values. Generate the existing bounded forecast horizon; do not expand firmware history or payloads. AQI is modelled outdoor data and must never be described as a local sensor measurement. Indoor advice must fall back cleanly if context/time/provider is unavailable.

## Exact credit requirements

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

## Exact changes and tests

Modify `tools/cgdn1_weather_publish.py`, `tests/test_weather_publish.py`, frontend `index.html`, `preview.js`, `style.css`, `cgdn1_prod.yaml` context rendering, `weather_clock.h`, `forecast_layout.h`, and provider-related advice presentation only as needed for source labels. Add `examples/weather.example.json`, `docs/WEATHER_AQI.md` and `docs/CREDITS.md`.

Verify null/missing coordinates fail before requests; mock all HTTP/MQTT; no network calls in tests. Cover quota errors, stale/future time, malformed/out-of-range values, forecast payload bounds and disabled modules. Frontend tests assert credits remain visible in desktop/mobile views; OLED render tests assert data and credit at all 25 shifts without clipping. No real location/provider request is needed for preparation. A genuine unresolved selected-provider term can hold that provider adapter specifically, not unrelated Connected features.

The AQI request selects CAMS Global explicitly. The dashboard and embedded Web UI link to the credits for that source. [Credits](CREDITS.md)
