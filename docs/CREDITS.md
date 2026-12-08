# Weather and air-quality credits

Weather data by [Open-Meteo](https://open-meteo.com/), licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Values may be normalized, filtered, or rounded for the firmware MQTT contract and display. Outdoor air quality consists of modeled estimates, not local outdoor sensors.

Air-quality data uses the [CAMS Global atmospheric composition forecast](https://open-meteo.com/en/docs/air-quality-api#citation) via Open-Meteo. Contains modified Copernicus Atmosphere Monitoring Service information. The publisher requests the `cams_global` domain explicitly (`integrations/weather/cgdn1-weather.sh` and `tools/cgdn1_weather_publish.py`).

## Where attribution appears

- **Browser dashboard:** Each block that shows outdoor weather, outdoor air quality, forecasts, or advice derived from them carries a clickable `Weather data by Open-Meteo.com` line next to it. Blocks with air-quality values also name CAMS, linked to the local [weather-credits.html](../integrations/dashboard/weather-credits.html) page (CAMS, CC BY 4.0 and API terms).
- **Documentation and notices:** [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md), [README.md](../README.md), and this file carry Open-Meteo, CAMS Global, and CC BY 4.0 attribution.
- **160x128 OLED display:** compact on-screen credits, only for values received from the MQTT publisher. Values pushed through Home Assistant actions are your own data and are never labelled as Open-Meteo or CAMS.

| OLED screen | On-screen credit |
|---|---|
| Forecast page | `Open-Meteo.com` |
| Forecast detail card | `Open-Meteo`, or a `CAMS/Open-Meteo` source row when it shows air quality |
| Clock, outdoor PM2.5 or US AQI | The value label names the model: `Out CAMS`, `PM2.5 CAMS`, `US AQI CAMS` |
| Clock with an empty bottom row and outdoor weather | `Open-Meteo` |
| Ventilation | `CAMS model (µg/m³)` |
| Air Assistant, ventilation-opportunity view and detail card | `CAMS/Open-Meteo` (`Open-Meteo` for weather only) |
| Temperature detail card | `Open-Meteo` |
| Custom widget pages with outdoor widgets | `CAMS/Open-Meteo` or `Open-Meteo` |

**Not credited on screen** (no room without hiding readings or touch hints): the outdoor weather icon and temperature on the Clock when its bottom row is in use (this includes the default Clock, which names only CAMS); the Air Assistant page while it shows its snooze hint; the PM2.5 detail card; and the three-row custom widget layout.

These labels assume the shipped publishers. If you publish another provider's data to the same MQTT topics, change the labels and credits to match.
## License & API terms notes

- **Attribution on a non-clickable 160x128 OLED:** Under [CC BY 4.0 Section 3(a)(2)](https://creativecommons.org/licenses/by/4.0/legalcode), attribution may be provided in any reasonable manner based on the medium, means, and context, including links/URIs where reasonably practicable. Because the 160x128 OLED screen cannot render hyperlinks, this project names the provider on screen where there is room (table above) and provides full clickable attribution and CAMS wording in the browser dashboard and documentation. However, [Open-Meteo's licence page](https://open-meteo.com/en/licence) is phrased more strictly for visible web/UI links (and [CAMS attribution guidance](https://open-meteo.com/en/docs/air-quality-api#citation) asks for clear CAMS acknowledgement alongside Open-Meteo), so anyone redistributing builds or running commercial deployments should review the provider's current licence and terms.
- **Free API tier terms & quotas:** [Open-Meteo's free API terms](https://open-meteo.com/en/terms) restrict usage to **non-commercial** purposes and apply published free-tier request limits (`< 10,000` calls per day, `< 5,000` calls per hour, `< 600` calls per minute). Commercial deployments must obtain an appropriate Open-Meteo commercial plan or supply another lawful data provider.
- **Coordinates & privacy:** Latitude and longitude are supplied locally by the operator outside the repository and sent only to the enabled weather/AQI endpoint.
