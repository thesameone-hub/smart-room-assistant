"""Regression checks for Open-Meteo / CAMS CC BY 4.0 attribution on browser dashboard and OLED."""
from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import subprocess

from test_v030 import compile_cpp

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "integrations" / "dashboard"


class _AttrCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: set[str] = set()
        self.classes: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for key, value in attrs:
            if not value:
                continue
            if key == "id":
                self.ids.add(value)
            elif key == "class":
                self.classes.update(value.split())


EXPECTED_BROWSER_CREDITS: dict[str, bool] = {
    ".recommendation": True,
    "#outdoor-summary": True,
    "#overview-intel-card": True,
    "#history-chart": True,
    "#weather-hero-temp": False,
    "#aqi-readings": True,
    "#comparison": True,
    "#forecast-heading": False,
    "#insights-summary-headline": True,
    "#insights-vent-card": True,
    "#archive-chart": True,
    "#archive-report": True,
    "#archive-patterns": True,
    "#display-oled-caption": True,
    "#app-oled-caption": True,
    "#oled-preview-caption": True,
    "#notify-advisor-card": True,
}


def test_dashboard_credits_mounted_and_valid():
    html = (DASHBOARD / "index.html").read_text(encoding="utf-8")
    parser = _AttrCollector()
    parser.feed(html)

    views_js = (DASHBOARD / "dashboard-views.js").read_text(encoding="utf-8")
    pages_js = (DASHBOARD / "dashboard-pages.js").read_text(encoding="utf-8")

    # Exact Open-Meteo link + CAMS /weather-credits.html helper present and Node-safe.
    assert "https://open-meteo.com/" in views_js
    assert 'a.target = "_blank"' in views_js
    assert 'a.rel = "noopener noreferrer"' in views_js
    assert "Weather data by Open-Meteo.com" in views_js
    assert "/weather-credits.html" in views_js
    assert "CAMS" in views_js
    assert 'typeof document !== "undefined"' in views_js

    # Every static selector exists in index.html and is registered in mountCredits with matching CAMS flag.
    for selector, wants_cams in EXPECTED_BROWSER_CREDITS.items():
        if selector.startswith("#"):
            assert selector[1:] in parser.ids, f"missing {selector} in index.html"
        elif selector.startswith("."):
            assert selector[1:] in parser.classes, f"missing {selector} in index.html"
        pair = f'["{selector}", {1 if wants_cams else 0}'
        assert pair in views_js, f"missing credit entry {pair} in dashboard-views.js"

    # Dynamic widget designer preview also receives AQI/weather credit.
    assert "addCredit(credit, true)" in pages_js
    assert "credit.hidden = !/[pq]/.test(fields().widgets);" in pages_js

    # Dedicated license/credits page remains present and linked.
    credits_html = (DASHBOARD / "weather-credits.html").read_text(encoding="utf-8")
    assert "Open-Meteo" in credits_html and "CAMS" in credits_html
    assert "https://creativecommons.org/licenses/by/4.0/" in credits_html

    # Optional Node check: dashboard-views.js loads without a document and exports the helper.
    if node := shutil.which("node"):
        proc = subprocess.run(
            [node, "-e", f'global.window = {{}}; require({str(DASHBOARD / "dashboard-views.js")!r}); if (typeof window.Cgdn1Views.addCredit !== "function") process.exit(2);'],
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stderr


def test_advice_credit_follows_outdoor_use(tmp_path):
    for name in ("cgdn1_advisor", "cgdn1_display"):
        shutil.copytree(ROOT / "components" / name, tmp_path / "esphome/components" / name)
    compile_cpp(tmp_path, r"""
#include <cassert>
#include "esphome/components/cgdn1_display/assistant_copy.h"
using namespace cgdn1_advisor;
using esphome::cgdn1_display::advice_uses_outdoor;
int main() {
  for (auto code : {AdviceCode::CO2_HIGH, AdviceCode::PM25_HIGH_OPEN_WINDOW,
                    AdviceCode::CONFLICT_BOTH_PM, AdviceCode::VENT_OPPORTUNITY}) {
    assert(advice_uses_outdoor(code, OutdoorAir::FAVORABLE));
    assert(!advice_uses_outdoor(code, OutdoorAir::UNKNOWN));
  }
  for (auto code : {AdviceCode::ALL_GOOD, AdviceCode::TEMP_HIGH, AdviceCode::HUMI_LOW,
                    AdviceCode::PRED_CO2_APPROACHING, AdviceCode::ACTION_IN_PROGRESS})
    assert(!advice_uses_outdoor(code, OutdoorAir::HIGH_PM));
}
""", tmp_path)


def test_oled_credits_are_mqtt_only_and_mirrored_in_preview():
    prod = (ROOT / "cgdn1_prod.yaml").read_text(encoding="utf-8")

    # HA set_outdoor_* actions must never stamp provider credits.
    ha_start = prod.index("action: set_outdoor_weather")
    ha_end = prod.index("\n\n", ha_start)
    ha_block = prod[ha_start:ha_end]
    assert "Open-Meteo" not in ha_block and "CAMS" not in ha_block

    # Clock MQTT flag is set only inside USE_MQTT weather lookup.
    assert re.search(r"#ifdef USE_MQTT[\s\S]{0,400}weather_mqtt\s*=\s*true;", prod)
    assert "readings.weather_mqtt = weather_mqtt;" in prod and "readings.air_mqtt = air_mqtt;" in prod
    # Temp detail MQTT flag is set only inside USE_MQTT weather lookup.
    assert re.search(r"#ifdef USE_MQTT[\s\S]{0,400}sd\.outdoor_mqtt\s*=\s*true;", prod)
    # Air Assistant detail uses separate adv_mqtt_air / adv_mqtt_weather flags inside USE_MQTT.
    assert "adv_mqtt_air" in prod and "adv_mqtt_weather" in prod
    # The Assistant page, its pop-ups and the PM2.5 card are credited only for publisher air data.
    assert re.search(r"bool outdoor_credit = false;\s*#ifdef USE_MQTT\s*if \(advice_uses_outdoor", prod)
    assert prod.count("m.source = esphome::cgdn1_display::TAG_CAMS_OPEN_METEO;") == 2
    assert "sd.outdoor_val = a.pm25; sd.outdoor_mqtt = true;" in prod
    assert not re.search(r"set_outdoor_\w+[\s\S]{0,600}outdoor_mqtt", prod)
    mqtt = (ROOT / "packages" / "prod_mqtt.yaml").read_text(encoding="utf-8")
    assert "if (in.forecast.fresh) message.source = esphome::cgdn1_display::TAG_OPEN_METEO;" in mqtt

    # Preview mirrors the OLED credits.
    preview_js = (DASHBOARD / "oled-preview.js").read_text(encoding="utf-8")
    assert 'footer = "Open-Meteo"' in preview_js
    assert '"CAMS/Open-Meteo"' in preview_js
    assert '"Open-Meteo.com"' in preview_js
    # The preview carries the same small-tag glyphs as the firmware.
    header = (ROOT / "components/cgdn1_display/provider_tag.h").read_text(encoding="utf-8")
    firmware = {c: [int(v, 16) for v in rows.split(",")]
                for c, rows in re.findall(r"\{'(.)', \{([^}]+)\}\}", header)}
    table = preview_js[preview_js.index("const TAG_GLYPHS"):preview_js.index("const tagWidth")]
    preview = {c: [int(v) for v in rows.split(",")]
               for c, rows in re.findall(r'"?([A-Z/-])"?: \[([\d,]+)\]', table)}
    assert len(firmware) == 11 and preview == firmware
