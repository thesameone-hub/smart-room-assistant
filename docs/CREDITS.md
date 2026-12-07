# Weather and air-quality credits

Weather data by [Open-Meteo](https://open-meteo.com/), under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Values may be normalized or rounded for the firmware MQTT contract and display. Outdoor air quality consists of modeled estimates, not local outdoor sensors.

Air-quality data uses the [CAMS Global atmospheric composition forecast](https://open-meteo.com/en/docs/air-quality-api) via Open-Meteo. Contains modified Copernicus Atmosphere Monitoring Service information. The publisher requests the CAMS Global domain explicitly.

## Where attribution appears

- **Browser dashboard:** The Overview and Weather views credit Open-Meteo and CAMS (CC BY 4.0) with direct links to the local [weather-credits.html](../integrations/dashboard/weather-credits.html) page.
- **Documentation and notices:** [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md), [README.md](../README.md), and this file carry full Open-Meteo, CAMS Global, and CC BY 4.0 attribution.
- **160x128 OLED display:** To preserve the compact rc3 160x128 OLED row layout without shifting or overlapping readings, full provider strings (`Open-Meteo` / `CAMS`) are not drawn on the small OLED screen. Clock labels modeled fields with `Out model`, `US AQI model`, or `PM2.5 model`, and the Ventilation page displays `Model estimate (µg/m³)`; Forecast and Air Assistant / Outlook pages rely on the dashboard credits and documentation above rather than shrinking or reflowing rc3 rows.

[Open-Meteo license](https://open-meteo.com/en/licence) and [usage terms](https://open-meteo.com/en/terms) apply separately from this repository's software licenses; free API tier restrictions (such as non-commercial use) are governed by the provider's terms. Coordinates are supplied by the user and sent only to the enabled publisher.
