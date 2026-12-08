# Third-party notices

## Foundation and project references

| Project | Role |
| --- | --- |
| [nemethhh/esphome-qingping-cgdn1](https://github.com/nemethhh/esphome-qingping-cgdn1) | Firmware foundation. The full [MIT license](LICENSE) retains the 2026 copyright of Oleksandr Martynenko. |
| [noxend/qingping-cgdn1](https://github.com/noxend/qingping-cgdn1) | Sasha Marushchak's browser controls and device interface informed the design. |
| [ivaschru/anything-to-esphome](https://github.com/ivaschru/anything-to-esphome) | Vladislav Ivaschenko's OLED layouts, hardware profiles, and community installer informed the design and stock-route investigation. See [stock installation status](docs/STOCK_INSTALLATION.md) for the specific compatibility evidence. |
| [bitrate16/qingping](https://github.com/bitrate16/qingping) | Bluetooth protocol research reference under AGPL-3.0. The local provisioning utility and token are excluded from this export. |

The OLED artwork in this repository uses original pixel-grid recipes for the 28 base UI symbols and custom bitmap sensor art, while 5 rc3 status/night symbols remain from the rc3 bitmap table pending independent geometric recipe regeneration. See [artwork provenance](assets/oled/PROVENANCE.md). The third-party project references describe their role and credit their creators.

## Build dependencies, fonts and data

- **ESPHome 2026.10.2** uses MIT for Python and other portions and GPLv3 for ESPHome's C++ runtime (linked by C/C++ firmware sources `.c`, `.cpp`, `.h`, `.hpp`, `.tcc`, `.ino`; ESP-IDF itself is separately licensed under Apache-2.0). See [ESPHome's license](https://github.com/esphome/esphome/blob/2026.10.2/LICENSE), the [dependency lock](requirements-lock.txt), and [license scope](docs/LICENSE_SCOPE.md).
- **Roboto Condensed 3.008**, copyright 2011 Google Inc., is bundled with its [Apache-2.0 license](assets/fonts/Apache-2.0.txt) and [font provenance](assets/fonts/provenance.json).
- **Inter**, Copyright 2020 The Inter Project Authors, is bundled under [SIL Open Font License 1.1](assets/fonts/inter/OFL.txt) to generate `ui_font_data.h` and `oled-fonts.js` via `tools/cgdn1_font_gen.py`.
- **Atkinson Hyperlegible Next**, Copyright 2020-2024 The Atkinson Hyperlegible Next Project Authors, is bundled under [SIL Open Font License 1.1](assets/fonts/atkinson/OFL.txt) for High Readability OLED font generation.
- **IBM Plex Mono**, Copyright (c) 2017 IBM Corp. with Reserved Font Name "Plex", is bundled under [SIL Open Font License 1.1](assets/fonts/ibm_plex_mono/OFL.txt) for monospace diagnostic/numeral OLED font generation.
- **Open-Meteo and CAMS** provide optional modeled weather and outdoor air-quality data. See the [provider credits, terms and normalization notes](docs/CREDITS.md) and the [CC BY 4.0 license](https://creativecommons.org/licenses/by/4.0/).

Qingping identifies the compatible product. This project is independent.
