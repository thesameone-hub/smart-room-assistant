# OLED artwork

Digital glyphs, sensor headers/icons, and loader bars are generated/rendered from original pixel-grid recipes for Smart Room Assistant under MIT (`components/cgdn1_display/sensor_assets.h`, `tools/gen_sensor_assets.py`).

Of the 33 icons in `components/cgdn1_display/ui_icons.h` (and synchronized in `integrations/dashboard/oled-preview.js`):
- 28 base UI symbols were independently redrawn from metric, weather, and action meanings using the integer-grid stroke recipes in [icon-provenance.json](icon-provenance.json). No stock raster was used as input, while legacy symbol identifiers are kept for API compatibility.
- 5 rc3 additions (`PARTLY_CLOUDY_NIGHT`, `WAITING`, `UNKNOWN`, `STANDBY`, `FAILURE`) were authored in this project's own development history (in the `V0.5.1` commit and a later OLED rendering fix), and a byte scan across the repository found no stock bitmap data. Geometric stroke recipes for those 5 symbols are documented in [icon-provenance.json](icon-provenance.json).
