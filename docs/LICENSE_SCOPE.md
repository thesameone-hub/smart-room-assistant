# License scope

Retain the base MIT notice and compatible grants for new material. Bundled fonts and build dependencies keep their own licenses: Roboto Condensed 3.008 is Apache-2.0, while Inter, Atkinson Hyperlegible Next, and IBM Plex Mono (used to generate flash bitmap fonts and preview font assets) are SIL OFL-1.1.

ESPHome's Python tooling and components are MIT, while **ESPHome's C++ runtime is GPLv3** (and ESP-IDF itself is a separate Apache-2.0 upstream dependency). C and C++ firmware source files in this repository (`.c`, `.cpp`, `.h`, `.hpp`, `.tcc`, `.ino`) link against ESPHome's C++ runtime when compiled into firmware, carrying applicable GPLv3 compliance and corresponding-source obligations for distributed linked firmware binaries; Python tooling and non-firmware files remain under their MIT grants. No compiled binaries are shipped in this repository.

API calls do not copy Open-Meteo server source, though Open-Meteo and CAMS Global data attribution (CC BY 4.0) and API usage terms apply separately. Protocol-compatible BLE facts do not establish code copying; the local provisioning utility and token remain excluded. Separate AGPL tooling, if ever distributed, retains its own license obligations; attribution alone cannot relicense it.
