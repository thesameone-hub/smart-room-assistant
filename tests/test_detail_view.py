"""Host C++ tests for auto-expiring Centre-tap detail cards (detail_view.h)."""
from __future__ import annotations

from test_v030 import ROOT, compile_cpp

DISPLAY = ROOT / "components/cgdn1_display"

SOURCE = r'''
#include <algorithm>
#include <array>
#include <cassert>
#include <cmath>
#include <cstring>
#include <string>
#include <vector>
#include "detail_view.h"
using namespace esphome::cgdn1_display;

static int approx_measure(const char *s) { return static_cast<int>(std::strlen(s)) * 7; }

int main() {
  // Exact approved detail-card page set (6 sensors, Air Assistant, Forecast, Network).
  assert(!page_has_detail_view(CLOCK_PAGE));
  assert(page_has_detail_view(ASSISTANT_PAGE));
  for (int p = PM1_PAGE; p <= RH_PAGE; ++p) assert(page_has_detail_view(p));
  assert(!page_has_detail_view(INFO_PAGE));
  assert(page_has_detail_view(FORECAST_PAGE));
  assert(!page_has_detail_view(DOWNLOADS_PAGE));
  assert(!page_has_detail_view(NAS_PAGE));
  assert(!page_has_detail_view(BACKUP_PAGE));
  assert(page_has_detail_view(NETWORK_PAGE));
  assert(!page_has_detail_view(OUTLOOK_PAGE));
  assert(!page_has_detail_view(VENTILATION_PAGE));
  assert(!page_has_detail_view(ACTION_PAGE));
  assert(!page_has_detail_view(PRODUCTIVITY_PAGE));
  assert(!page_has_detail_view(PAGE_COUNT));

  // Toggle open, second centre tap closes, auto-expiry at 9 s (including 32-bit rollover).
  DetailViewState dv;
  assert(!dv.toggle(CLOCK_PAGE, 1000));
  assert(!dv.toggle(DOWNLOADS_PAGE, 1000));
  assert(!dv.active(1000));

  const uint32_t t0 = 0xFFFFF000u;  // ~4 s before 32-bit wrap
  assert(dv.toggle(CO2_PAGE, t0));
  assert(dv.active_for(CO2_PAGE, t0 + 8999u));
  assert(!dv.active_for(PM25_PAGE, t0 + 1000u));
  assert(dv.remaining(t0 + 4500u) > 0.45f && dv.remaining(t0 + 4500u) < 0.55f);
  assert(!dv.active_for(CO2_PAGE, t0 + DETAIL_VIEW_MS));
  assert(dv.remaining(t0 + DETAIL_VIEW_MS) == 0.0f);

  // Second centre tap closes immediately.
  assert(dv.toggle(NETWORK_PAGE, 5000));
  assert(dv.active_for(NETWORK_PAGE, 6000));
  assert(dv.toggle(NETWORK_PAGE, 6500));
  assert(!dv.active_for(NETWORK_PAGE, 6500));

  // Bounds verification under every +-2 px pixel shift inside [0, 160) x [0, 128).
  for (int sx = -2; sx <= 2; ++sx) {
    for (int sy = -2; sy <= 2; ++sy) {
      auto check_px = [&](int x, int y) {
        assert(x + sx >= 0 && x + sx < 160);
        assert(y + sy >= 0 && y + sy < 128);
      };
      std::vector<std::string> printed;
      auto print = [&](int x, int y, int align, int /*role*/, const char *txt) {
        if (txt && txt[0]) printed.emplace_back(txt);
        const int w = approx_measure(txt);
        const int x0 = align == 1 ? x - w : (align == 2 ? x - w / 2 : x);
        const int x1 = x0 + w;
        assert(x0 + sx >= 0 && x1 + sx <= 160);
        assert(y + sy >= 0 && y + 14 + sy <= 128);
        if (y < 110) assert(y + 14 + sy <= 121);
      };
      auto hline = [&](int x, int y, int w) {
        assert(x + sx >= 0 && x + w + sx <= 160);
        assert(y + sy >= 0 && y + sy < 128);
      };
      auto fill_rect = [&](int x, int y, int w, int h) {
        assert(x + sx >= 0 && x + w + sx <= 160);
        assert(y + sy >= 0 && y + h + sy <= 128);
      };

      // Detail card with long strings (truncation must stay strictly in bounds).
      char l1[64]{}, l2[64]{};
      wrap_two_lines("Outdoor PM2.5 is high. Consider filtered fresh air where available to address CO2.",
                     152, l1, sizeof(l1), l2, sizeof(l2), approx_measure);
      assert(approx_measure(l1) <= 152 && approx_measure(l2) <= 152);
      DetailRow rows[4]{
          {"Limits", "CO2 1000 / PM 25"},
          {"Very Long Label That Must Ellipsize Cleanly", "PM 142 / 31C"},
          {l1, ""},
          {l2, ""},
      };
      printed.clear();
      draw_detail_card("ADVICE DETAIL", "ALERT", rows, 4, 0.75f, approx_measure, print, hline, fill_rect, nullptr);
      assert(std::find(printed.begin(), printed.end(), "CAMS/Open-Meteo") == printed.end());
      printed.clear();
      draw_detail_card("ADVICE DETAIL", "ALERT", rows, 4, 0.75f, approx_measure, print, hline, fill_rect, "CAMS/Open-Meteo");
      assert(std::find(printed.begin(), printed.end(), "CAMS/Open-Meteo") != printed.end());

      // Shared sensor detail with sparkline (CO2) and without sparkline (Temp & PM10).
      HistorySpark sp;
      for (int i = 0; i < 6; ++i) sp.add(1000 + i * 900000u, 650.0f + i * 60.0f);
      const auto vals = sp.values();
      SensorDetailData co2_d;
      co2_d.page = CO2_PAGE; co2_d.trend = "Rising"; co2_d.d15 = 65; co2_d.rate = 4.2f;
      co2_d.high = 1000; co2_d.hyst = 100; co2_d.spark = &vals; co2_d.spark_sum = sp.summary();
      draw_sensor_detail(co2_d, 0.5f, approx_measure, print, hline, fill_rect, check_px);

      // Temp detail shows Open-Meteo only when outdoor_mqtt is true.
      SensorDetailData temp_d;
      temp_d.page = TEMP_PAGE; temp_d.trend = "Stable"; temp_d.d15 = 0.2f; temp_d.d30 = 0.4f;
      temp_d.low = 17; temp_d.high = 29; temp_d.hyst = 1; temp_d.raw_val = 26.1f; temp_d.comp_or_off = -2.6f;
      temp_d.outdoor_val = 19.5f;
      printed.clear();
      draw_sensor_detail(temp_d, 0.9f, approx_measure, print, hline, fill_rect, check_px);
      assert(std::find(printed.begin(), printed.end(), "Open-Meteo") == printed.end());
      temp_d.outdoor_mqtt = true;
      printed.clear();
      draw_sensor_detail(temp_d, 0.9f, approx_measure, print, hline, fill_rect, check_px);
      assert(std::find(printed.begin(), printed.end(), "Open-Meteo") != printed.end());

      SensorDetailData pm10_d;
      pm10_d.page = PM10_PAGE; pm10_d.trend = "Rising"; pm10_d.d5 = 3; pm10_d.d15 = 8; pm10_d.d30 = 12;
      pm10_d.rate = 0.5f; pm10_d.high = 50; pm10_d.hyst = 10; pm10_d.age_s = 12; pm10_d.conf = "high";
      draw_sensor_detail(pm10_d, 0.2f, approx_measure, print, hline, fill_rect, check_px);
    }
  }
  return 0;
}
'''


def test_detail_view_state_and_bounds(tmp_path):
    compile_cpp(tmp_path, SOURCE, DISPLAY)


def test_no_private_identifiers_in_detail_view():
    prod = (ROOT / "cgdn1_prod.yaml").read_text(encoding="utf-8")
    start = prod.index("id(detail_view).active_for(k, now)")
    end = prod.index("if (k == ASSISTANT_PAGE)", start + 600)
    block = prod[start:end]
    assert "wifi_ssid" not in block and "SSID" not in block
