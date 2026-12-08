"""Generate OLED forecast previews using the production layout and icons."""
import os
import shutil
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from test_v030 import ROOT, compile_cpp


def test_forecast_layout(tmp_path):
    font_file = ROOT / "assets/fonts/RobotoCondensed-700.ttf"
    assert font_file.is_file(), "missing bundled OLED font"
    font = ImageFont.truetype(str(font_file), 14, layout_engine=ImageFont.Layout.BASIC)
    shutil.copytree(ROOT / "components/cgdn1_display", tmp_path / "esphome/components/cgdn1_display")
    widths = ", ".join(str(round(font.getlength(chr(c)))) for c in range(32, 127))
    result = compile_cpp(tmp_path, r'''
#include <iostream>
#include "esphome/components/cgdn1_display/forecast_layout.h"
using namespace esphome::cgdn1_display;
int main() {
  const int widths[] = {''' + widths + r'''};
  const auto measure = [&](const std::string &text) {
    int width = 0;
    for (unsigned char c : text) {
      if (c >= 32 && c < 127) width += widths[c - 32];
      if (c == 0xB0) width += 5;
    }
    return width;
  };
  const auto print = [](int x, int y, bool center, const char *text) {
    std::cout << "t|" << x << '|' << y << '|' << center << '|' << text << '\n';
  };
  const auto plot = [](int x, int y) { std::cout << "p|" << x << '|' << y << '\n'; };
  const std::array<ForecastRow, 4> rows{{
    {"23:30", -40, 0, true, 100}, {"00:30", 60, 61, true, 98},
    {"01:30", 3, 71, true, -1}, {"02:30", -3, 95, false, 0},
  }};
  draw_forecast(rows, -40, 0, true, true, 60, -40, measure, print, plot);
  std::cout << "end\n";
  draw_forecast(rows, NAN, -1, false, false, 0, 0, measure, print, plot);
  std::cout << "end\n";
  draw_forecast({}, NAN, -1, false, false, 0, 0, measure, print, plot);
  std::cout << "end\n";
  print(80, SYSTEM_INFO_TITLE_Y, true, "SYSTEM INFO");
  const char *left[] = {"CGDN1 v0.3.7", "ESPHome 2026.10.2", "192.0.2.10",
                        "Bat 4.23V 100%", "NVS avail 120", "Uptime"};
  const char *right[] = {"IDF 5.5", "", "-100 dBm", "USB", "E:0 W:0", "999d 23h"};
  for (int i = 0; i < 6; ++i) {
    const auto row = layout_two_col(left[i], right[i], 160, 4, 6, measure);
    print(row.left_x, system_info_row_y(i), false, row.left.c_str());
    if (!row.right.empty()) print(row.right_x - row.right_w, system_info_row_y(i), false, row.right.c_str());
  }
  std::cout << "end\n";
  draw_forecast(rows, NAN, -1, false, false, 0, 0, measure, print, plot, "NEXT +5-8H", "Open-Meteo");
}
''', tmp_path)
    cases = result.strip().split("\nend\n")
    assert len(cases) == 5
    assert all(label in cases[0] for label in ("23:30", "00:30", "100%", "H60°", "L-40°"))
    assert "Today" not in cases[1] and "H60°" not in cases[1]
    assert "FORECAST" in cases[0] and "FORECAST" in cases[1]
    # Provider credit travels with forecast data and is absent while there is none.
    assert "Open-Meteo.com" in cases[0] and "Open-Meteo.com" in cases[1] and "Open-Meteo.com" not in cases[2]
    assert "Forecast unavailable" in cases[2] and "WAIT" in cases[2]
    assert "SYSTEM INFO" in cases[3]
    assert "23:30" in cases[1] and "t|6|36|0|23:30" in cases[1]
    assert "NEXT +5-8H" in cases[4] and "Open-Meteo" in cases[4]
    for index, case in enumerate(cases):
        rows = [row.split("|") for row in case.splitlines()]
        for sx in range(-2, 3):
            for sy in range(-2, 3):
                image = Image.new("1", (160, 128))
                draw = ImageDraw.Draw(image)
                boxes = []
                pixels = []
                for kind, x, y, *rest in rows:
                    pos = (int(x) + sx, int(y) + sy)
                    if kind == "p":
                        pixels.append(pos)
                        draw.point(pos, fill=1)
                    else:
                        anchor = "mt" if rest[0] == "1" else "lt"
                        boxes.append(draw.textbbox(pos, rest[1], font=font, anchor=anchor))
                        draw.text(pos, rest[1], fill=1, font=font, anchor=anchor)
                left, top, right, bottom = image.getbbox()
                if index in (0, 1, 4):  # forecast content ends above the page-indicator row even when shifted down
                    assert bottom <= 121
                assert 2 <= left < right <= 158 and 2 <= top < bottom <= 126
                for i, (x0, y0, x1, y1) in enumerate(boxes):
                    assert not any(x0 <= x < x1 and y0 <= y < y1 for x, y in pixels)
                    assert not any(x0 < b2 and b0 < x1 and y0 < b3 and b1 < y1 for b0, b1, b2, b3 in boxes[i + 1:])
                if sx == sy == 0 and index < 4 and (directory := os.getenv("CGDN1_PREVIEW_DIR")):
                    output = Path(directory)
                    output.mkdir(parents=True, exist_ok=True)
                    image.save(output / (f"forecast-{index}.png" if index < 3 else "system-info.png"))
