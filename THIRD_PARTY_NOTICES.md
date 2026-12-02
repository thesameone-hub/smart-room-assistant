# Third-party notices

## Foundation and project references

| Project | Role |
| --- | --- |
| [nemethhh/esphome-qingping-cgdn1](https://github.com/nemethhh/esphome-qingping-cgdn1) | Firmware foundation. The full [MIT license](LICENSE) retains the 2026 copyright of Oleksandr Martynenko. |
| [noxend/qingping-cgdn1](https://github.com/noxend/qingping-cgdn1) | Sasha Marushchak’s browser controls and device interface informed the design. |
| [ivaschru/anything-to-esphome](https://github.com/ivaschru/anything-to-esphome) | Vladislav Ivaschenko’s OLED layouts, hardware profiles, and community installer informed the design and stock-route investigation. See [stock installation status](docs/STOCK_INSTALLATION.md) for the specific compatibility evidence. |
| [bitrate16/qingping](https://github.com/bitrate16/qingping) | Bluetooth protocol research reference under AGPL-3.0. The local provisioning utility and token are excluded from this export. |

The OLED artwork in this repository uses original pixel-grid recipes. See [artwork provenance](assets/oled/PROVENANCE.md). The third-party project references describe their role and credit their creators.

## Build dependencies, fonts and data

- **ESPHome 2026.10.2** uses MIT for Python and other portions and GPLv3 for its C/C++ runtime. See [ESPHome’s license](https://github.com/esphome/esphome/blob/2026.10.2/LICENSE), the [dependency lock](requirements-lock.txt), and [license scope](docs/LICENSE_SCOPE.md).
- **Roboto Condensed 3.008**, copyright 2011 Google Inc., is bundled with its [Apache-2.0 license](assets/fonts/Apache-2.0.txt) and [font provenance](assets/fonts/provenance.json).
- **Open-Meteo and CAMS** provide optional modeled weather and outdoor air-quality data. See the [provider credits, terms and normalization notes](docs/CREDITS.md) and the [CC BY 4.0 license](https://creativecommons.org/licenses/by/4.0/).

Qingping identifies the compatible product. This project is independent.
