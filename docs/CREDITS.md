# Weather and air-quality credits

Weather data by [Open-Meteo](https://open-meteo.com/), licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Values may be normalized, filtered, or rounded for the firmware MQTT contract and display. Outdoor air quality consists of modeled estimates, not local outdoor sensors.

Air-quality data uses the [CAMS Global atmospheric composition forecast](https://open-meteo.com/en/docs/air-quality-api#citation) via Open-Meteo. Contains modified Copernicus Atmosphere Monitoring Service information. The publisher requests the `cams_global` domain explicitly (`integrations/weather/cgdn1-weather.sh` and `tools/cgdn1_weather_publish.py`).

## Where attribution appears

- **Browser dashboard:** The Overview and Weather views credit Open-Meteo and CAMS Global (CC BY 4.0) with clickable links to the local [weather-credits.html](../integrations/dashboard/weather-credits.html) page, which links to Open-Meteo, CAMS, CC BY 4.0, and the Open-Meteo API terms.
- **Documentation and notices:** [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md), [README.md](../README.md), and this file carry Open-Meteo, CAMS Global, and CC BY 4.0 attribution.
- **160x128 OLED display:**
  - **Forecast page:** Draws `Open-Meteo.com` at the bottom when forecast rows are present (`components/cgdn1_display/forecast_layout.h`).
  - **Other weather/AQI OLED views:** The centre-tap Forecast detail card, **Clock** (`Out model`, `US AQI model`, `PM2.5 model`), **Ventilation** (`Model estimate (µg/m³)`), and **Outlook** pages do not print `Open-Meteo.com` or `CAMS` due to the 160x128 screen layout.

## License & API terms notes

- **Attribution on a non-clickable 160x128 OLED:** Under [CC BY 4.0 Section 3(a)(2)](https://creativecommons.org/licenses/by/4.0/legalcode), attribution may be provided in any reasonable manner based on the medium, means, and context, including links/URIs where reasonably practicable. Because the 160x128 OLED screen cannot render hyperlinks, this project prints `Open-Meteo.com` on the main Forecast screen and provides full clickable attribution and CAMS wording in the browser dashboard and documentation. However, [Open-Meteo's licence page](https://open-meteo.com/en/licence) is phrased more strictly for visible web/UI links (and [CAMS attribution guidance](https://open-meteo.com/en/docs/air-quality-api#citation) asks for clear CAMS acknowledgement alongside Open-Meteo), so anyone redistributing builds or running commercial deployments should review the provider's current licence and terms.
- **Free API tier terms & quotas:** [Open-Meteo's free API terms](https://open-meteo.com/en/terms) restrict usage to **non-commercial** purposes and apply published free-tier request limits (`< 10,000` calls per day, `< 5,000` calls per hour, `< 600` calls per minute). Commercial deployments must obtain an appropriate Open-Meteo commercial plan or supply another lawful data provider.
- **Coordinates & privacy:** Latitude and longitude are supplied locally by the operator outside the repository and sent only to the enabled weather/AQI endpoint.
