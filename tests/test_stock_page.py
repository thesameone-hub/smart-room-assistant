"""Exercise the shared 160×128 digital sensor-page renderer and preview its frames."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DISPLAY_DIR = ROOT / "components" / "cgdn1_display"
KINDS = ["PM25", "PM10", "CO2", "TEMP", "HUMI", "PM1"]

DRIVER = r"""
#include "stock_page.h"
#include <cstdio>
#include <iostream>
#include <set>
#include <sstream>
#include <string>
using namespace esphome::cgdn1_display;

static PageKind kind_of(int k) { return (PageKind) k; }
static int digit_of(const StockIcon *i) {
  for (int d = 0; d < 10; d++) if (HUGE_DIGITS[d] == i) return d;
  return -1;
}

int main() {
  std::string line;
  while (std::getline(std::cin, line)) {
    std::istringstream in(line);
    std::string cmd; in >> cmd;
    if (cmd == "huge") {  // huge value tenths
      int v, t; in >> v >> t;
      HugeNumber h = huge_number(v, t != 0);
      printf("%d %d %d", h.width, h.pen, h.n);
      for (int i = 0; i < h.n; i++) printf(" %d@%d", digit_of(h.parts[i].icon), h.parts[i].x);
      printf("\n");
    } else if (cmd == "value") {  // value kind float
      int k; float f; in >> k >> f;
      printf("%d\n", stock_value(kind_of(k), f));
    } else if (cmd == "make") {  // make kind float|nan uptime
      int k; std::string f; unsigned long up; in >> k >> f >> up;
      StockPage p = make_page(kind_of(k), f == "nan" ? NAN : std::stof(f), (uint32_t) up);
      printf("%d %d %d\n", (int) p.state, p.value, p.loader_frame);
    } else if (cmd == "page" || cmd == "ink") {  // page kind state value frame ox oy
      int k, s, v, fr, ox, oy; in >> k >> s >> v >> fr >> ox >> oy;
      StockPage p{kind_of(k), (PageState) s, v, (uint8_t) fr};
      if (cmd == "ink") {
        Rect r = page_ink(p);
        printf("%d %d %d %d\n", r.x0, r.y0, r.x1, r.y1);
      } else {
        std::set<std::pair<int, int>> px;
        draw_page(p, ox, oy, [&](int x, int y) { px.insert({x, y}); });
        printf("%zu", px.size());
        for (auto &q : px) printf(" %d,%d", q.first, q.second);
        printf("\n");
      }
    } else if (cmd == "bounce") {
      int k, s, v, fr; in >> k >> s >> v >> fr;
      const StockPage p{kind_of(k), (PageState) s, v, (uint8_t) fr};
      const auto range = bounce_range(page_ink(p), 160, 128, 2);
      printf("%d %d %d %d\n", range.min_x, range.max_x, range.min_y, range.max_y);
    } else if (cmd == "dots") {  // dots active [count]
      int a, c = 5; in >> a >> c;
      std::set<std::pair<int, int>> px;
      draw_page_dots(a, c, [&](int x, int y) { px.insert({x, y}); });
      printf("%zu", px.size());
      for (auto &q : px) printf(" %d,%d", q.first, q.second);
      printf("\n");
    }
  }
}
"""


@pytest.fixture(scope="module")
def drv(tmp_path_factory):
    cxx = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
    if not cxx:
        pytest.skip("no C++ compiler on PATH")
    d = tmp_path_factory.mktemp("spage")
    src = d / "drv.cpp"
    src.write_text(DRIVER)
    exe = d / "drv"
    subprocess.run([cxx, "-std=c++17", "-O1", "-Wall", "-Werror", "-I", str(DISPLAY_DIR), str(src), "-o", str(exe)],
                   check=True)
    return exe


def run(exe, lines):
    out = subprocess.run([str(exe)], input="".join(l + "\n" for l in lines), capture_output=True, text=True,
                         check=True).stdout
    return out.splitlines()


def huge(drv, value, tenths=False):
    f = run(drv, [f"huge {value} {int(tenths)}"])[0].split()
    return int(f[0]), int(f[1]), [tuple(int(v) for v in p.split("@")) for p in f[3:]]


def pixels(drv, kind, state, value, frame=0, ox=0, oy=0):
    f = run(drv, [f"page {KINDS.index(kind)} {state} {value} {frame} {ox} {oy}"])[0].split()
    return {tuple(int(v) for v in p.split(",")) for p in f[1:]}


def render(drv, kind, state, value, frame=0, ox=0, oy=0):
    px = pixels(drv, kind, state, value, frame, ox, oy)
    rows = ["".join("#" if (x, y) in px else "." for x in range(160)) for y in range(128)]
    pdir = os.environ.get("CGDN1_PREVIEW_DIR")
    if pdir:
        Path(pdir).mkdir(parents=True, exist_ok=True)
        name = f"{kind}_{state}_{value}_{ox}_{oy}.txt"
        ink = [i for i, r in enumerate(rows) if "#" in r]
        (Path(pdir) / name).write_text("\n".join(rows[ink[0]:ink[-1] + 1]) + "\n" if ink else "")
    return rows


PREVIEW_CASES = [
    ("PM25", 0, 0, 0), ("PM25", 0, 999, 0), ("PM10", 0, 999, 0),
    ("CO2", 0, 412, 0), ("CO2", 0, 9999, 0), ("TEMP", 0, 0, 0),
    ("TEMP", 0, 237, 0), ("TEMP", 0, 500, 0), ("HUMI", 0, 99, 0),
    ("PM1", 0, 999, 0), ("CO2", 1, 0, 0), ("CO2", 1, 0, 1),
    ("CO2", 1, 0, 2), ("CO2", 2, 0, 0),
]


@pytest.mark.parametrize("kind,state,value,frame", PREVIEW_CASES)
def test_sensor_preview_all_shifts(drv, kind, state, value, frame):
    from PIL import Image

    ink = pixels(drv, kind, state, value, frame)
    output = os.getenv("CGDN1_PREVIEW_DIR")
    command = f"bounce {KINDS.index(kind)} {state} {value} {frame}"
    x0, x1, y0, y1 = map(int, run(drv, [command])[0].split())
    for sx in range(-2, 3):
        for sy in range(-2, 3):
            for ox in (x0, x1):
                for oy in (y0, y1):
                    assert all(2 <= x + ox + sx < 158 and 2 <= y + oy + sy < 126 for x, y in ink)
            if output:
                directory = Path(output)
                directory.mkdir(parents=True, exist_ok=True)
                image = Image.new("1", (160, 128))
                for x, y in ink:
                    image.putpixel((x + sx, y + sy), 1)
                image.save(directory / f"sensor-{kind.lower()}-{state}-{value}-{frame}-{sx}-{sy}.png")


@pytest.mark.parametrize(("reading", "tenths", "digits"), [
    (812, False, "812"), (234, True, "234"), (45, False, "45"),
    (12, False, "12"), (1111, False, "1111"), (5, True, "05"),
])
def test_digital_number_spacing(drv, reading, tenths, digits):
    width, pen, parts = huge(drv, reading, tenths)
    assert "".join(str(digit) for digit, _ in parts) == digits
    offsets = [x for _, x in parts]
    assert offsets[0] == (160 - width) // 2
    assert offsets[-1] + 30 == offsets[0] + width
    assert all(right - left >= 34 for left, right in zip(offsets, offsets[1:]))
    if tenths:
        page = pixels(drv, "TEMP", 0, reading)
        assert pen + 4 < offsets[-1]
        assert sum(pen + 4 <= x < offsets[-1] and y < 100 for x, y in page) == 25


def test_stock_value(drv):
    cases = [("PM25", 1234, 999), ("PM25", -3, 0), ("PM25", 12.7, 12), ("PM1", 1234, 999), ("PM1", 8.9, 8),
             ("CO2", 12000, 9999),
             ("TEMP", 23.47, 234), ("TEMP", -1.2, 0), ("TEMP", 55, 500),
             ("HUMI", 45.9, 45), ("HUMI", 100, 99), ("HUMI", -1, 0)]
    out = run(drv, [f"value {KINDS.index(k)} {v}" for k, v, _ in cases])
    assert [int(o) for o in out] == [e for _, _, e in cases]


def test_make_page_states(drv):
    k = KINDS.index("TEMP")
    out = run(drv, [f"make {k} nan 10000", f"make {k} nan 299999", f"make {k} nan 300000",
                    f"make {k} 21.0 5", f"make {k} 21.0 400000"])
    assert out[0].split() == ["1", "0", str((10000 // 420) % 3)] and (10000 // 420) % 3 == 2
    assert out[1].split()[0] == "1"
    assert out[2].split()[0] == "2"
    assert out[3].split()[:2] == ["0", "210"] and out[4].split()[:2] == ["0", "210"]


def bbox(px):
    xs, ys = [x for x, _ in px], [y for _, y in px]
    return [min(xs), min(ys), max(xs) + 1, max(ys) + 1]


@pytest.mark.parametrize("kind,state,value,frame", [("CO2", 0, 812, 0), ("CO2", 0, 8888, 0), ("TEMP", 0, 234, 0),
                                                    ("HUMI", 0, 45, 0), ("PM25", 0, 7, 0), ("CO2", 2, 0, 0),
                                                    ("PM10", 2, 0, 0), ("CO2", 1, 0, 0), ("CO2", 1, 0, 2)])
def test_page_ink_matches_pixels(drv, kind, state, value, frame):
    px = pixels(drv, kind, state, value, frame)
    got = [int(v) for v in run(drv, [f"ink {KINDS.index(kind)} {state} {value} {frame} 0 0"])[0].split()]
    assert got == bbox(px)


def test_ink_4_digit(drv):
    x0, _, x1, _ = [int(v) for v in run(drv, [f"ink {KINDS.index('CO2')} 0 8888 0 0 0"])[0].split()]
    assert x0 >= 6 and x1 <= 154


def test_origin_shift(drv):
    for kind, state, value in [("CO2", 0, 812), ("TEMP", 0, 234), ("HUMI", 0, 45), ("CO2", 2, 0)]:
        a = pixels(drv, kind, state, value)
        b = pixels(drv, kind, state, value, 0, 7, -5)
        assert b == {(x + 7, y - 5) for x, y in a}


def test_previews(drv):
    # Not asserted beyond "renders"; CGDN1_PREVIEW_DIR gets the ASCII frames for human review.
    for kind, value in [("CO2", 812), ("TEMP", 234), ("HUMI", 45)]:
        rows = render(drv, kind, 0, value)
        assert len(rows) == 128 and all(len(r) == 160 for r in rows)


def test_particle_labels_are_distinct_with_shared_number_art(drv):
    pages = [pixels(drv, kind, 0, 812) for kind in ("PM1", "PM25", "PM10")]
    numbers = [{point for point in page if point[1] < 100} for page in pages]
    labels = [frozenset(point for point in page if point[1] >= 100) for page in pages]
    assert numbers[0] == numbers[1] == numbers[2] and numbers[0]
    assert len(set(labels)) == 3 and all(labels)


@pytest.mark.parametrize("count", (1, 5, 7, 14))
def test_indicators_point_to_active_page_at_all_shifts(drv, count):
    for active in range(count):
        coords = run(drv, [f"dots {active} {count}"])[0].split()[1:]
        px = {tuple(map(int, point.split(","))) for point in coords}
        capsule = {x for x, y in px if y == 12}
        assert sum(capsule) / len(capsule) == 80 - 4 * (count - 1) + active * 8
        assert len(px) == 17 + 2 * (count - 1)
        for sx in range(-2, 3):
            for sy in range(-2, 3):
                assert all(2 <= x + sx < 158 and 2 <= y + sy < 126 for x, y in px)
