# Smart Room Assistant

Turn a **Qingping Air Monitor Lite (CGDN1)** into a local-first room monitor. The device measures indoor air, shows the readings on its OLED screen, and gives practical advice based on trends. It can work on its own or connect to a local browser dashboard.

> **V0.4 developer preview.** This repository contains source code. You build the firmware on your computer. If you’re new to ESPHome or your monitor still runs Qingping’s original firmware, start with the dashboard demo below. A first-time installation from stock into Smart Room Assistant hasn’t been qualified.

[On the device](#on-the-device) · [Dashboard preview](#dashboard-preview) · [Try the demo](#try-the-dashboard-without-a-device) · [Choose a setup](#choose-a-setup) · [Check compatibility](#check-your-monitor) · [Build and install](#build-and-install) · [Recovery](#updates-and-recovery) · [Roadmap](#roadmap-to-v10) · [Acknowledgments](#acknowledgments)

## On the device

These photos show the OLED on a Qingping Air Monitor Lite running the **V0.5.0 development build**.

![Qingping Air Monitor Lite showing the clock, indoor conditions, and PM2.5 comparison](docs/images/device/clock.jpg)

**Clock.** See the time, indoor temperature and humidity, battery level, and an indoor/outdoor PM2.5 comparison.

<details>
<summary>More OLED photos</summary>

| Page | What it shows |
| --- | --- |
| [Air Assistant](docs/images/device/air-assistant.jpg) | An example of an on-device PM2.5 advisory |
| [Weather forecast](docs/images/device/forecast.jpg) | The next four hours of modeled weather |
| [Outlook](docs/images/device/outlook.jpg) | The current CO₂ trend and threshold outlook |
| [Ventilation](docs/images/device/ventilation.jpg) · [Second capture](docs/images/device/ventilation-compact.jpg) | Indoor readings alongside modeled outdoor particulate levels |
| [Action tracker](docs/images/device/action.jpg) | The idle screen for manual ventilation or purifier tracking |
| [Notification](docs/images/device/notification.jpg) | A custom message on the device |
| [Downloads](docs/images/device/downloads.jpg) | Optional download activity |
| [NAS storage](docs/images/device/nas-storage.jpg) | Optional storage usage and health |
| [Backups](docs/images/device/backups.jpg) | Optional backup status |
| [Network](docs/images/device/network.jpg) | Optional local network health |

</details>

## Dashboard preview

These screenshots show the **V0.5.0 development build**. The current public firmware source is the V0.4 developer preview, so some screens and controls shown here are still in development.

![Overview showing indoor readings, outdoor context, advice, and recent trends](docs/images/overview.png)

**Overview.** See indoor readings, outdoor context, and recent trends at a glance.

<details>
<summary>See all dashboard screens and the built-in device Web UI</summary>

| Dashboard screen | What it shows |
| --- | --- |
| [Insights](docs/images/insights.png) | Sensor trends, ventilation guidance, and manual action tracking |
| [Weather](docs/images/weather.png) | Modelled outdoor air quality and forecast data ([Open-Meteo and CAMS credits](docs/CREDITS.md)) |
| [Display](docs/images/display.png) | Live OLED preview, clock, brightness, and display protection |
| [Page Manager](docs/images/page-manager.png) | Page order, visibility rules, and OLED preview |
| [Notifications](docs/images/notifications.png) | Message composer with an OLED preview |
| [Lighting](docs/images/lighting.png) | Status light modes, brightness, and color presets |
| [Settings](docs/images/settings.png) | Air-quality thresholds, schedules, and preferences |
| [Infrastructure](docs/images/infrastructure.png) | Optional downloads, storage, backup, and network monitoring |
| [System](docs/images/system.png) | Diagnostics and links to the device interface |
| [Built-in Web UI](docs/images/embedded-web-ui.png) | Readings and controls served directly by the CGDN1 |

![Page Manager showing OLED layouts and visibility controls](docs/images/page-manager.png)

![Notifications showing the message composer and OLED preview](docs/images/notifications.png)

</details>

## What it does

- **See indoor air at a glance.** View CO₂, PM1.0, PM2.5, PM10, temperature, and humidity. PM readings measure airborne particles by size. The assistant uses recent readings to suggest actions, such as airing out the room when conditions warrant it.
- **Make the display yours.** Choose and arrange OLED pages, adjust the clock and lighting, use touch controls, and set when pages appear. Pixel shifting, dimming, and sleep help limit wear on the OLED.
- **Control the device locally.** The monitor has a built-in browser interface with a login. The optional dedicated dashboard adds a visual Page Manager, display and lighting controls, and a message composer.
- **Add outdoor context or home services when you want them.** Optional weather, forecast, and outdoor air quality can inform advice. Optional home-service feeds can show downloads, storage, backup, and network status.

## Choose a setup

| Setup | What you get | What you need |
| --- | --- | --- |
| **Standalone** | Indoor readings, advice, OLED and touch controls, lighting, and the device’s built-in web interface | The compatible monitor and a computer to build the firmware. Use local Wi-Fi for browser access and wireless updates. |
| **Connected** | Standalone features plus optional weather, outdoor air-quality index (AQI), forecasts, and the dedicated dashboard | A local **MQTT broker**, which passes messages between the monitor and your services. Run the dashboard or weather publisher on a computer that can reach the broker. |
| **Infrastructure** (experimental) | Individual pages or feeds for downloads, NAS storage, backups, and network health | The Connected firmware and a broker, plus the collectors you choose. OpenWrt is an optional host for some adapters. |

**Start with Standalone** if you only want indoor monitoring. Home Assistant is optional. If you already use it, you can connect through the monitor’s encrypted ESPHome API. The clock and scheduled features need a valid time source.

## Try the dashboard without a device

This local demo uses sample readings. You can explore the layout before deciding whether to build firmware. It doesn’t need a monitor, broker, or weather account.

1. Download the source using **Code → Download ZIP** and extract it. Open PowerShell in the extracted folder. You’ll need Python 3.12.
2. Copy `examples/dashboard.example.json` to a folder **outside** the extracted source and name it `sra-demo.json`. Under `dashboard`, set a username and a password of at least 16 characters. Leave the local address and port at their defaults, and leave the MQTT settings alone.
3. Run the following with the path to your copy of the configuration:

```powershell
py -3.12 integrations/dashboard/backend.py --config "C:/path/to/sra-demo.json" --fixture tests/fixtures/dashboard-overview.json
```

Open **http://127.0.0.1:8768** on the same computer and sign in with the credentials you chose. The demo uses synthetic data and doesn’t send commands to a real monitor. Press **Ctrl+C** in PowerShell to stop it.

## Check your monitor

| Your hardware or starting point | What you can do |
| --- | --- |
| **CGDN1 Direct-I²C / Dany-ESP, 4 MB, panel B (`lcd_id=1`), already running compatible ESPHome** | This is the preview’s update starting point. Confirm the hardware, bootloader, partition layout, and recovery plan before updating. |
| **Still running original Qingping firmware** | Use the demo and read the stock-route notes. The project records a narrow stock 4.8.5 history on Direct-I²C / panel B hardware, but the public preview does not provide a qualified stock-to-project installer. |
| **Panel A, unknown revision, or other stock versions** | Panel A has a software driver path and remains experimental. Identify the revision before attempting an update. |
| **Coprocessor/UART variants, other Qingping models, or a modified bootloader or partition layout** | Outside this preview’s supported update path. |

The **USB-C port supplies power only**. A matching product name doesn’t establish that the firmware fits your hardware. See the [hardware matrix](docs/HARDWARE_COMPATIBILITY.md) and [stock installation status](docs/STOCK_INSTALLATION.md) for the evidence behind these limits.

## Build and install

These instructions build the firmware **without uploading anything**. If you’re on stock firmware or can’t confirm compatibility, stop after the build or use the demo.

### 1. Prepare the build tools

On **Windows x64**, install Python 3.12. Download and extract the source with **Code → Download ZIP**, or clone this repository if you use Git. Open PowerShell in the folder containing `cgdn1_prod.yaml`:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-deps -r requirements-lock.txt
.\.venv\Scripts\python.exe -m pip check
```

The lock file is for Windows x64 with Python 3.12. The first build needs internet access to download ESPHome’s compiler and framework. Resolve installation errors before moving on.

### 2. Set up local credentials

```powershell
Copy-Item secrets.example.yaml secrets.yaml
.\.venv\Scripts\python.exe -c "import os, base64; print(base64.b64encode(os.urandom(32)).decode())"
```

Open `secrets.yaml` in a text editor. Enter your **2.4 GHz Wi-Fi** details, put the generated value in `api_key`, and choose separate credentials for wireless updates (OTA), the fallback Wi-Fi access point, and the built-in web interface. Standalone doesn’t use the MQTT fields. For Connected or Infrastructure, enter your broker’s address and credentials too. Keep the secrets file and the resulting firmware private. The compiled image can contain your credentials.

The default time zone is UTC. Set the `timezone` substitution in `cgdn1_prod.yaml` if you want the clock and schedules to use local time.

### 3. Check the configuration and build

```powershell
.\.venv\Scripts\python.exe -m esphome config cgdn1_prod.yaml
.\.venv\Scripts\python.exe -m esphome compile cgdn1_prod.yaml
```

For Connected or Infrastructure, use `cgdn1_prod_mqtt.yaml` in both commands. Each command should succeed before you continue. These commands can help you check the setup even if you don’t have a device.

### 4. Update an existing compatible ESPHome installation

1. Confirm the [hardware and recovery requirements](docs/HARDWARE_COMPATIBILITY.md). Keep a private copy of your known-good firmware, credentials, and settings snapshot.
2. Run the image and firmware safety checks for your exact build. These validate the image, memory and partition limits, and the protections for device settings. Follow [Testing](docs/TESTING.md) and the [installation guide](docs/INSTALLATION.md).
3. Once those checks pass, keep the monitor on stable USB power and use **authenticated native ESPHome OTA** (wireless update) with the matching application image. Use the current device’s OTA credentials. Leave the bootloader and partition table in place.
4. After the device starts, confirm readings and controls before relying on it. Open the monitor’s local IP address in your browser and use the built-in web credentials you configured.

## Add optional services

### Dedicated dashboard

Use the Connected firmware and a working local MQTT broker. Copy [the dashboard example](examples/dashboard.example.json) outside the repo. Fill in the dashboard login and broker settings, and set `mqtt.device_namespace` to match `mqtt_device_namespace` in the firmware. The firmware default is `cgdn1`. Keep the dashboard password separate from broker credentials.

Run `python integrations/dashboard/backend.py --config "C:/path/to/dashboard.json"` from the source folder with the Python dependencies installed. Open **http://127.0.0.1:8768** on the same computer. The default is an authenticated local-only service. Access from another computer requires TLS configuration. Firmware upload, calibration, reboot, and slot changes are outside the dedicated dashboard’s controls. See the [dashboard guide](docs/DASHBOARD.md).

### Weather, AQI, and forecasts

Copy [the weather example](examples/weather.example.json) outside the repo. Set `enabled` to `true`, supply your coordinates and local broker details, and choose the modules you want. Run `python tools/cgdn1_weather_publish.py --config "C:/path/to/weather.json"`. Enable the corresponding modules in the dashboard config if you want to see those feeds there.

The optional publisher sends the coordinates you enter to Open-Meteo. Outdoor AQI is modelled and may differ from conditions at your location. The free endpoint is for noncommercial use. Indoor monitoring works with the publisher off. See [weather setup](docs/WEATHER_AQI.md) and [Open-Meteo and CAMS credits](docs/CREDITS.md).

### Home infrastructure

Add one collector at a time using [the infrastructure example](examples/infrastructure.example.json). Downloads, storage, backups, and network monitoring are independent options. Start with all modules off and configure only the service you already run. Live OpenWrt operation remains unqualified. See [Infrastructure](docs/INFRASTRUCTURE.md).

## Updates and recovery

**The stock bootloader has no automatic application rollback.** A later update can overwrite the remaining stock app. Previous-slot recovery requires a reachable running device and a known-good alternate image. Safe Mode requires the device to get far enough to initialize it. The fallback access point helps with network settings, but it can’t repair a broken firmware image.

In the project’s **simulated** power-interruption tests, 1 of 20 transitions to the V4 preference format left no usable settings record. Physical interruption behavior remains unverified. Save your settings separately before updating. See [OTA and recovery](docs/OTA_AND_RECOVERY.md).

## Roadmap to V1.0

| Version | Focus |
| --- | --- |
| **V0.4.0** | Public source preview for Standalone and optional Connected features |
| **V0.5.0** | Development preview of predictive warnings, ventilation guidance, and manual action tracking |
| **V0.6–V0.7 proposed** | Qualify first installation and recovery, then improve daily OLED and dashboard use, customization and profiles |
| **V0.8–V0.9 proposed** | Local history, better integration and multi-monitor coverage, then a release candidate with a tested support matrix |
| **V1.0 target** | Stable release for explicitly validated hardware with a tested setup, update and recovery path |

See the [full roadmap](ROADMAP.md), [changelog](CHANGELOG.md), and [GitHub releases](https://github.com/thesameone-hub/smart-room-assistant/releases).

## Get help or contribute

For a bug report, include the monitor revision if known, the profile and commit you used, what you expected, and the first relevant error. Remove Wi-Fi details, credentials, coordinates, device addresses, and private logs. For a security issue, follow the [security policy](SECURITY.md).

[Contributing](CONTRIBUTING.md) · [Architecture](docs/ARCHITECTURE.md) · [Third-party notices](THIRD_PARTY_NOTICES.md) · [License scope](docs/LICENSE_SCOPE.md)

## Acknowledgments

- **Oleksandr Martynenko (nemethhh)** provided the ESPHome CGDN1 firmware foundation this project builds on. [Upstream firmware](https://github.com/nemethhh/esphome-qingping-cgdn1)
- **Sasha Marushchak (noxend)** inspired the local browser controls and on-device interface. [CGDN1 firmware reference](https://github.com/noxend/qingping-cgdn1)
- **Vladislav Ivaschenko (ivaschru)** provided a reference for OLED layout ideas, hardware profiles, and a community installer. [Anything to ESPHome](https://github.com/ivaschru/anything-to-esphome)
- **ESPHome contributors**, **Google’s Roboto Condensed team**, and **Open-Meteo and CAMS** provide the build/runtime foundation, typeface and optional outdoor data. [Third-party notices](THIRD_PARTY_NOTICES.md) · [Data credits](docs/CREDITS.md)

Smart Room Assistant is an independent project unaffiliated with Qingping.
