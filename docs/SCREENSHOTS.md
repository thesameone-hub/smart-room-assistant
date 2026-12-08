# Screenshots & visual gallery (`v1.0.0-rc3`)

Device photographs and dashboard screenshots are separated below and clearly distinguish **private-build hardware photos and sanitized real browser captures** from **synthetic-data captures**.

Weather data by [Open-Meteo.com](https://open-meteo.com/); air quality from CAMS via Open-Meteo, CC BY 4.0 ([Credits](CREDITS.md)). The device photographs and sanitized live captures predate the credit lines now shown on the OLED and in the dashboard. The synthetic captures and OLED renders include them.

## Device photographs (maintainer's private `CGDN1` build)

> **Important note:** These photographs were taken on the maintainer's private hardware build running `v1.0.0-rc3` on Panel B `CGDN1` hardware (cropped cleanly with EXIF metadata stripped). Because the maintainer's private build uses different icon/sensor artwork and environment defaults than this public repository, these photos illustrate hardware appearance on that private build and **do not verify the artwork or build output of this public source tree**.

| Screen | Capture | Notes |
| --- | --- | --- |
| Home Clock | ![Clock screen on maintainer's private CGDN1 build](screenshots/device/clock.jpg) | 4-bpp grayscale typography, indoor temp/RH/PM2.5 beside `Out model` PM2.5 and green status LED |
| Air Assistant | ![Air Assistant CO2 alert on maintainer's private CGDN1 build](screenshots/device/air-assistant.jpg) | High CO2 advisory (`1096 ppm`), amber LED, contextual tap hint |
| CO2 Sensor | ![CO2 sensor screen on maintainer's private CGDN1 build](screenshots/device/co2-sensor.jpg) | Large readable numeral (`1096 ppm · Falling`), amber status LED |
| Ventilation | ![Ventilation screen on maintainer's private CGDN1 build](screenshots/device/ventilation.jpg) | Indoor PM2.5 vs. outdoor PM2.5 (`Model estimate`) and CO2 context |
| Forecast | ![4-hour forecast on maintainer's private CGDN1 build](screenshots/device/forecast.jpg) | High/Low summary and 4-hour temperature + precipitation rows |
| Stopwatch | ![Running stopwatch on maintainer's private CGDN1 build](screenshots/device/stopwatch.jpg) | Running stopwatch with the `Centre: Pause` hint |
| Push Notification | ![Push notification test on maintainer's private CGDN1 build](screenshots/device/notification.jpg) | Custom persistent notification (`test for github / Hello, world.`) with blue status LED |

## Real dashboard captures (sanitized live session, real room readings)

Captured from the live `1.0.0-rc3` browser dashboard showing **real room readings** from the maintainer's monitor (outdoor readings modeled by Open-Meteo / CAMS), cropped to remove trailing whitespace (`<= 1600` px wide, zero PNG metadata):

- **Home — Now:** ![Real dashboard Home Now capture](screenshots/dashboard/home-now.png)
- **Home — Insights:** ![Real dashboard Insights capture](screenshots/dashboard/home-insights.png)
- **Home — Weather:** ![Real dashboard Weather capture](screenshots/dashboard/home-weather.png) *(Outdoor readings modeled by Open-Meteo / CAMS)*
- **Activity & Notification Composer:** ![Real dashboard Activity capture](screenshots/dashboard/activity.png) *(Staged `test for github / Hello, world.` preview; local timezone identifier redacted with solid box)*
- **Display & OLED Preview:** ![Real dashboard Display capture](screenshots/dashboard/display.png) *(Preview canvas uses synthetic `192.0.2.50`)*
- **Lighting:** ![Real dashboard Lighting capture](screenshots/dashboard/lighting.png)
- **Settings:** ![Real dashboard Settings capture](screenshots/dashboard/settings.png)

*Excluded real captures:* The live `System health` and `Screens` captures are omitted because they displayed personal network topology and storage details, and the live `History` capture because it showed several days of room activity. Those views are covered instead by the synthetic capture tool below.

## Computer-generated OLED renders

![Computer-generated renders of the OLED provider credits](screenshots/oled-renders/provider-credits.png)

Produced by the host render tests from sample values. They show layout only and are not hardware verification.

## Synthetic demonstration captures

Every value below is invented demonstration data produced by `tools/capture_screenshots.py`. No device, broker or Router was involved.

### Home

<img src="screenshots/dashboard-demo/home-desktop.png" alt="Home, desktop view with synthetic data" width="640"> <img src="screenshots/dashboard-demo/home-mobile.png" alt="Home, mobile view with synthetic data" width="200">

### Insights

<img src="screenshots/dashboard-demo/insights-desktop.png" alt="Insights, desktop view with synthetic data" width="640"> <img src="screenshots/dashboard-demo/insights-mobile.png" alt="Insights, mobile view with synthetic data" width="200">

### History and charts

<img src="screenshots/dashboard-demo/history-desktop.png" alt="History and charts, desktop view with synthetic data" width="640"> <img src="screenshots/dashboard-demo/history-mobile.png" alt="History and charts, mobile view with synthetic data" width="200">

### Activity and focus

<img src="screenshots/dashboard-demo/activity-desktop.png" alt="Activity and focus, desktop view with synthetic data" width="640"> <img src="screenshots/dashboard-demo/activity-mobile.png" alt="Activity and focus, mobile view with synthetic data" width="200">

### Custom notification composer

<img src="screenshots/dashboard-demo/notification-composer-desktop.png" alt="Custom notification composer, desktop view with synthetic data" width="640"> <img src="screenshots/dashboard-demo/notification-composer-mobile.png" alt="Custom notification composer, mobile view with synthetic data" width="200">

### Screens and smart dismissal

<img src="screenshots/dashboard-demo/screens-desktop.png" alt="Screens and smart dismissal, desktop view with synthetic data" width="640"> <img src="screenshots/dashboard-demo/screens-mobile.png" alt="Screens and smart dismissal, mobile view with synthetic data" width="200">

### Custom OLED screen designer

<img src="screenshots/dashboard-demo/custom-screen-desktop.png" alt="Custom OLED screen designer, desktop view with synthetic data" width="640"> <img src="screenshots/dashboard-demo/custom-screen-mobile.png" alt="Custom OLED screen designer, mobile view with synthetic data" width="200">

### Display and OLED protection

<img src="screenshots/dashboard-demo/display-desktop.png" alt="Display and OLED protection, desktop view with synthetic data" width="640"> <img src="screenshots/dashboard-demo/display-mobile.png" alt="Display and OLED protection, mobile view with synthetic data" width="200">

### Lighting

<img src="screenshots/dashboard-demo/lighting-desktop.png" alt="Lighting, desktop view with synthetic data" width="640"> <img src="screenshots/dashboard-demo/lighting-mobile.png" alt="Lighting, mobile view with synthetic data" width="200">

### System health

<img src="screenshots/dashboard-demo/system-desktop.png" alt="System health, desktop view with synthetic data" width="640"> <img src="screenshots/dashboard-demo/system-mobile.png" alt="System health, mobile view with synthetic data" width="200">

### Download failure details

<img src="screenshots/dashboard-demo/download-failures-desktop.png" alt="Download failure details, desktop view with synthetic data" width="640"> <img src="screenshots/dashboard-demo/download-failures-mobile.png" alt="Download failure details, mobile view with synthetic data" width="200">

### Settings

<img src="screenshots/dashboard-demo/settings-desktop.png" alt="Settings, desktop view with synthetic data" width="640"> <img src="screenshots/dashboard-demo/settings-mobile.png" alt="Settings, mobile view with synthetic data" width="200">

## Generating synthetic demo captures

To generate clean, deterministic **synthetic-data** desktop (`1280px`) and mobile (`390px`) PNGs for all 12 views — including `System health`, `Screens` (dismissed/snoozed badges), `Custom screen` designer, `Notification composer`, and `Download failure details` — use the local screenshot tool with Playwright CLI `0.1.25`:

```text
python tools/capture_screenshots.py
```

By default this writes 24 PNG files (`<view>-desktop.png` and `<view>-mobile.png` for `home`, `insights`, `history`, `activity`, `notification-composer`, `screens`, `custom-screen`, `display`, `lighting`, `system`, `download-failures`, `settings`) to `docs/screenshots/dashboard-demo/` using mocked `/api/**` routes, a fixed `UTC` browser timezone / `en-US` locale, and a frozen timestamp (`2026-12-07T10:15:00Z`). Pass `--browser-path` to point at an existing Chromium executable or `--output-dir` to choose another destination.

*(See [Testing](TESTING.md) for why Playwright screenshot capture is intentionally kept manual rather than part of blocking CI.)*
