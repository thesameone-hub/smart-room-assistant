"""Preview the production weather clock rows with the pinned OLED fonts."""
import os
import shutil
from pathlib import Path

import pytest

from test_v030 import ROOT, compile_cpp


def test_weather_clock_rows(tmp_path):
    from PIL import Image, ImageDraw, ImageFont

    font_file = ROOT / "assets/fonts/RobotoCondensed-700.ttf"
    assert font_file.is_file(), "missing bundled OLED font"
    font = ImageFont.truetype(str(font_file), 14)
    components = tmp_path / "esphome/components"
    shutil.copytree(ROOT / "components/cgdn1_display", components / "cgdn1_display")
    widths = ", ".join(str(round(font.getlength(chr(c)))) for c in range(32, 127))
    result = compile_cpp(tmp_path, r'''
#include <iostream>
#include "esphome/components/cgdn1_display/weather_clock.h"
using namespace esphome::cgdn1_display;
int main() {
  const int advances[] = {''' + widths + r'''};
  const auto measure = [&](const std::string &text) {
    int width = 0;
    for (unsigned char c : text) {
      if (c >= 32 && c < 127) width += advances[c - 32];
      if (c == 0xB0) width += 5;  // degree symbol
    }
    return width;
  };
  const auto print = [](int x, int y, bool center, const char *text) {
    std::cout << "t|" << x << '|' << y << '|' << center << '|' << text << '\n';
  };
  const auto plot = [](int x, int y) { std::cout << "p|" << x << '|' << y << "\n"; };
  const auto preview = [&](float temp, int wmo, bool night, float indoor, float outdoor,
                           const char *date = "Wed 30 Nov", bool show_temp = true, bool show_icon = true) {
    draw_clock_weather(date, temp, wmo, night, 160, 4, measure, print, plot, show_temp, show_icon);
    char air[36];
    format_clock_air(air, 850, indoor, outdoor);
    print(80, 107, true, fit_text_width(air, 152, measure).c_str());
    std::cout << "end\n";
  };
  preview(-40, 0, false, 1000, 1000);
  preview(60, 0, true, 128, 14);
  preview(24, -1, false, 8, NAN);
  preview(NAN, 61, false, NAN, 14);
  preview(80, 0, false, 8, -1);
  preview(34, 61, true, 8, -1, "Wednesday 30 November", false, true);
  preview(34, 61, false, 8, -1, "", true, false);
}
''', tmp_path)
    output_dir = os.getenv("CGDN1_PREVIEW_DIR")
    points_by_case = []
    for index, case in enumerate(result.strip().removesuffix("end").strip().split("\nend\n")):
        rows = [row.split("|") for row in case.splitlines()]
        text = [row[4] for row in rows if row[0] == "t"]
        points_by_case.append([(row[1], row[2]) for row in rows if row[0] == "p"])
        assert len(text) == (3 if index < 3 else 2)
        assert text[-1] == (
            "PM2.5 In 1000 Out 1000", "PM2.5 In 128 Out 14", "CO2 850  PM2.5 8",
            "CO2 850  PM2.5 --", "CO2 850  PM2.5 8", "CO2 850  PM2.5 8", "CO2 850  PM2.5 8",
        )[index]
        for sx in range(-2, 3):
            for sy in range(-2, 3):
                image = Image.new("1", (160, 128))
                header_ink = []
                draw = ImageDraw.Draw(image)
                for kind, x, y, *rest in rows:
                    pos = (int(x) + sx, int(y) + sy)
                    if kind == "p":
                        draw.point(pos, fill=1)
                        continue
                    centered, label = rest
                    anchor = "mt" if centered == "1" else "lt"
                    draw.text(pos, label, fill=1, font=font, anchor=anchor)
                    if int(y) == 16:
                        header_ink.append(draw.textbbox(pos, label, font=font, anchor=anchor))
                if len(header_ink) == 2:
                    icon_x = [int(x) + sx for x, _ in points_by_case[-1]]
                    assert header_ink[0][2] < min(icon_x or [header_ink[1][0]])
                    assert max(icon_x or [header_ink[0][2]]) < header_ink[1][0]
                left, top, right, bottom = image.getbbox()
                assert 2 <= left < right <= 158 and 2 <= top < bottom <= 126, (index, sx, sy, image.getbbox(), rows)
                if output_dir and sx == sy == 0:
                    output = Path(output_dir)
                    output.mkdir(parents=True, exist_ok=True)
                    image.save(output / f"weather-clock-rows-{index}.png")
    assert points_by_case[0] and points_by_case[1]
    assert points_by_case[0] != points_by_case[1]
    assert not any(points_by_case[2:5])
    assert points_by_case[5] and not points_by_case[6]


def test_full_clock_styles(tmp_path):
    from PIL import Image, ImageDraw, ImageFont

    files = [ROOT / f"assets/fonts/RobotoCondensed-{weight}.ttf" for weight in (700, 900)]
    assert all(f.exists() for f in files), "missing bundled OLED fonts"
    fonts = [ImageFont.truetype(str(file), size) for file, size in zip(files, (14, 46))]
    shutil.copytree(ROOT / "components/cgdn1_display", tmp_path / "esphome/components/cgdn1_display")
    widths = [", ".join(str(round(font.getlength(chr(c)))) for c in range(32, 127)) for font in fonts]
    frames = compile_cpp(tmp_path, r'''
#include <iostream>
#include "esphome/components/cgdn1_display/weather_clock.h"
using namespace esphome::cgdn1_display;
int main() {
  const int widths[2][95] = {{''' + widths[0] + '},{' + widths[1] + r'''}};
  const auto measure = [&](const std::string &s, unsigned font) {
    int width = 0;
    for (const unsigned char ch : s) {
      if (ch >= 32 && ch <= 126) width += widths[font][ch-32];
      if (ch == 0xb0) width += 5;
    }
    return width;
  };
  const auto print = [](int x, int y, bool center, bool large, const char *text) {
    std::cout << "t|" << x << '|' << y << '|' << center << '|' << large << '|' << text << '\n';
  };
  const auto pixel = [](int x, int y) { std::cout << "p|" << x << '|' << y << '\n'; };
  const auto info = [&](const std::string &s) { return measure(s, 0); };
  const auto big = [&](const std::string &s) { return measure(s, 1); };
  for (int i = 0; i < 8; ++i) {
    PageSettings prefs;
    set_style_defaults(prefs, i % 4);
    prefs.clock_24h = i >= 4;
    prefs.battery_icon = i == 3 ? BATTERY_HIDDEN : i == 5 ? BATTERY_ALWAYS : BATTERY_AUTO;
    if (i == 6) prefs.clock_fields = SHOW_DATE | SHOW_WEATHER_ICON;
    ClockReadings r;
    r.date = "Wednesday, 30 November with a long date";
    r.synced = i != 7;
    r.usb = i != 3;
    r.hour = 23;
    r.minute = 59;
    r.wmo = 0;
    r.aqi = i == 7 ? -1 : 500;
    r.outdoor = i == 4 ? NAN : -40;
    r.modeled_weather = i != 4;
    r.modeled_air = i == 3;
    r.temperature = i == 1 ? NAN : -39.9f;
    r.humidity = 100;
    r.battery = i == 3 ? 12 : 79;
    r.co2 = 40000;
    r.indoor_pm = r.outdoor_pm = 1000;
    draw_clock(prefs, r, 4, info, big, print, pixel);
    if (i != 7) std::cout << "end\n";
  }
}
''', tmp_path).strip().split("\nend\n")
    assert len(frames) == 8
    assert all("11:59" in frame and "|PM" in frame for frame in frames[:4])
    assert all("23:59" in frame for frame in frames[4:7])
    assert "|79%" not in frames[0] and "|79%" in frames[5]
    assert "|12%" in frames[3] and "Outdoor US AQI 500" in frames[3]
    assert "Out -40" not in frames[4] and "Syncing clock" in frames[7]
    assert "Open-Meteo model" in frames[0] and "Open-Meteo / CAMS" in frames[3]
    assert "Open-Meteo" not in frames[4] and "Open-Meteo" not in frames[7]
    for i, frame in enumerate(frames):
        operations = [row.split("|") for row in frame.splitlines()]
        for sx in range(-2, 3):
            for sy in range(-2, 3):
                image = Image.new("1", (160, 128))
                draw = ImageDraw.Draw(image)
                boxes = []
                for kind, x, y, *rest in operations:
                    origin = int(x) + sx, int(y) + sy
                    if kind == "p":
                        assert 2 <= origin[0] < 158 and 2 <= origin[1] < 126
                        draw.point(origin, fill=1)
                    else:
                        center, large, text = rest
                        font = fonts[int(large)]
                        anchor = "mt" if center == "1" else "lt"
                        box = draw.textbbox(origin, text, font=font, anchor=anchor)
                        assert 2 <= box[0] <= box[2] <= 158 and 2 <= box[1] <= box[3] <= 126, (i, text, box)
                        assert not any(box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3] for b in boxes)
                        boxes.append(box)
                        draw.text(origin, text, font=font, anchor=anchor, fill=1)
                if sx == sy == 0 and (directory := os.getenv("CGDN1_PREVIEW_DIR")):
                    output = Path(directory)
                    output.mkdir(parents=True, exist_ok=True)
                    image.save(output / f"clock-full-{i}.png")
