"""Exercise runtime widget navigation independently of durable built-in page preferences."""
from test_v030 import ROOT, compile_cpp


def test_widget_pages(tmp_path):
    compile_cpp(tmp_path, r"""
#include <cassert>
#include "smart_pages.h"
using namespace esphome::cgdn1_display;

int main() {
  SmartNavigation nav;
  SmartSettings prefs;
  nav.refresh(prefs, {}, 1);
  const auto record = smart_wire::encode(prefs);
  const auto original = nav.runtime_pages();
  WidgetPage page;
  assert(!widget_page("Desk", 4, "abcde", 8, true, true, false, page));
  assert(!widget_page("Desk", 4, "2", 8, true, true, false, page));
  assert(widget_page("Desk", 4, "01", 8, true, true, false, page) && widget_index('z') == 25 && widget_index('1') == 27);
  assert(!widget_page("Desk", 4, "abc", 8, false, true, false, page));
  assert(widget_page("Desk", 4, "afgh", 0, true, true, true, page));
  assert(nav.configure_widget_page(18,page));
  assert(nav.configure_widget_page(18,page) && nav.custom_revision() == 1);
  assert(nav.runtime_pages().ids[0] == 18 && nav.runtime_home() == 18);
  assert(nav.runtime_rotation() & (1u << 18));
  assert(widget_page("Timers", 1, "mn", 8, true, false, true, page));
  assert(nav.configure_widget_page(19,page) && nav.runtime_home() == 19 && !nav.widget(18).home);
  auto pages = nav.runtime_pages();
  assert(pages.size == original.size + 2 && pages.ids[pages.size-2] == 19 && pages.ids[pages.size-1] == INFO_PAGE);
  assert(nav.configure_widget_page(19,{}) && nav.configure_widget_page(18,{}));
  assert(nav.runtime_pages().ids == original.ids && nav.runtime_home() == nav.effective().home_page);
  assert(smart_wire::encode(prefs).bytes == record.bytes);

  const char *cells[] = {"a","ab","cd","abc","abcd","abc"};
  for (int layout=0; layout<6; ++layout) {
    assert(widget_page("Long display heading",layout,cells[layout],8,true,false,false,page));
    auto measure = [](const std::string &s) { return int(s.size()*7); };
    int drawn = 0;
    draw_widgets(page,measure,[&](int x,int y,const char *str,bool) {
      const int w = measure(str);
      assert(x-w/2-2 >= 2 && x+(w+1)/2+2 <= 158 && y-2 >= 2 && y+14+2 <= 126);
      ++drawn;
    },[](char) { return std::make_pair("Long widget label","Long widget value for measurement"); });
    assert(drawn == 1+2*int(std::string(cells[layout]).size()));
  }
}
""", ROOT / "components/cgdn1_display")

def test_history_sparkline(tmp_path):
    frames = compile_cpp(tmp_path, r"""
#include <cassert>
#include <cmath>
#include <iostream>
#include <set>
#include "widget_pages.h"
#include "ui_fonts.h"
using namespace esphome::cgdn1_display;
int main() {
  HistorySpark ring;
  assert(ring.peak() == HistorySpark::GAP);
  uint32_t t = 0xFFFFFFFFu - 2 * HistorySpark::SLOT_MS;  // crosses the millis() wrap
  for (int slot = 0; slot < 30; ++slot) {
    for (int s = 0; s < 3; ++s) ring.add(t + s * 5000, slot == 20 ? NAN : 500.0f + slot * 20);
    t += HistorySpark::SLOT_MS;
  }
  auto v = ring.values();
  assert(v[23] == 1080 && v[0] == 620 && v[14] == HistorySpark::GAP && ring.peak() == 1080);
  assert(ring.summary().low == 620 && ring.summary().high == 1080 && ring.summary().mean > 800);
  ring.add(t + 48u * HistorySpark::SLOT_MS, NAN);  // a long outage clears the window
  assert(ring.peak() == HistorySpark::GAP);
  int drawn = 0;
  draw_sparkline(ring.values(), 8, 40, 100, 12, 100, [&](int, int) { ++drawn; });
  assert(drawn == 0);

  const auto &font = FONT_INTER_BODY_SM;
  auto measure = [&](const std::string &s) { return measure_bitmap_text(font, s); };
  const char *sources[]{"y", "yz", "zy", "yzf", "fyzh", "yzf"};
  HistorySpark full;
  for (int slot = 0; slot < 24; ++slot) full.add(slot * HistorySpark::SLOT_MS, slot % 2 ? 40000.0f : 400.0f);
  for (int layout = 0; layout < 6; ++layout) {
    WidgetPage p;
    assert(widget_page("History", layout, sources[layout], 8, true, true, false, p));
    std::set<int> text, line;
    draw_widgets(p, measure, [&](int x, int y, const char *s, bool) {
      draw_bitmap_text_gray(font, x, y, 2, s, [&](int ix, int iy, uint8_t) { text.insert(160 * iy + ix); }, 15);
    }, [](char) { return std::make_pair("PM2.5 6h", "max 40000"); }, [&](char, WidgetCell box) {
      assert(box.x >= 4 && box.x + box.width <= 156 && box.y >= 4 && box.y + box.height <= 124);
      draw_sparkline(full.values(), box.x, box.y, box.width, box.height, 100, [&](int x, int y) {
        assert(x >= box.x && x < box.x + box.width && y >= box.y && y < box.y + box.height);
        line.insert(160 * y + x);
      });
    }, [](int, int) {});
    assert(!line.empty());
    for (int px : line) assert(!text.count(px));  // sparklines never overlap their labels
    std::cout << layout << "\n";
  }
}
""", ROOT / "components/cgdn1_display")
    assert len(frames.splitlines()) == 6


def test_widget_bitmap_frames(tmp_path):
    frames = compile_cpp(tmp_path, r"""
#include <cassert>
#include <iostream>
#include <set>
#include "widget_pages.h"
#include "ui_fonts.h"
using namespace esphome::cgdn1_display;
int main() {
  const auto &font = FONT_INTER_BODY_SM;
  auto measure = [&](const std::string &s) { return measure_bitmap_text(font,s); };
  const char *sources[]{"a","gh","fc","mno","ftuh","agh"};
  for (int layout=0;layout<6;++layout) for (int dim=0;dim<2;++dim) {
    WidgetPage p;
    assert(widget_page("ABCDEFGHIJKLMNOPQRST",layout,sources[layout],8,true,true,false,p));
    std::array<uint8_t,160*128> pixels{};
    std::set<int> prior;
    auto print = [&](int x,int y,const char *s,bool primary) {
      std::set<int> ink;
      draw_bitmap_text_gray(font,x,y,2,s,[&](int ix,int iy,uint8_t lum) {
        assert(ix>=4 && ix<156 && iy>=4 && iy<124);
        int index=160*iy+ix;
        assert(!prior.count(index));
        ink.insert(index);
        pixels[index]=std::max(pixels[index],lum);
      },dim ? 4 : primary ? 15 : 10);
      prior.insert(ink.begin(),ink.end());
    };
    draw_widgets(p,measure,print,[](char c) {
      return std::make_pair("Longest allowed label",c=='a' ? "11:59 PM" : "Unavailable");
    });
    assert(!prior.empty());
    for(auto px:pixels) std::cout << "0123456789abcdef"[px];
    std::cout << '\n';
  }
  for (int layout = 0; layout < 6; ++layout) {
    WidgetPage wp;
    assert(widget_page("Outdoor", layout, layout == 0 ? "q" : (layout == 3 ? "apq" : "pq"), 8, true, true, false, wp));
    for (int mqtt = 0; mqtt < 2; ++mqtt) {
      std::set<int> prior;
      std::string seen;
      int tag_pixels = 0;
      auto print = [&](int x, int y, const char *s, bool) {
        seen += s; seen += '|';
        std::set<int> ink;
        draw_bitmap_text_gray(font, x, y, 2, s, [&](int ix, int iy, uint8_t) {
          assert(ix >= 4 && ix < 156 && iy >= 4 && iy < 119);
          int index = 160 * iy + ix;
          assert(!prior.count(index));
          ink.insert(index);
        }, 15);
        prior.insert(ink.begin(), ink.end());
      };
      draw_widgets(wp, measure, print, [](char c) {
        return std::make_pair(c == 'q' ? "Outdoor AQI" : "Outdoor temp", c == 'p' ? "22.1 C" : "48");
      }, [](char, WidgetCell) {}, [&](int x, int y) {
        // Small tag of the three-row layout: inside the shift margin and clear of every text pixel.
        assert(x >= 4 && x < 156 && y >= 4 && y < 119);
        assert(!prior.count(160 * y + x) && !prior.count(160 * (y - 1) + x));
        ++tag_pixels;
      }, mqtt == 1);
      assert((seen.find("CAMS/Open-Meteo") != std::string::npos) == (mqtt == 1 && layout != 3));
      assert((tag_pixels > 0) == (mqtt == 1 && layout == 3));
    }
  }
}
""", ROOT / "components/cgdn1_display")
    images = frames.splitlines()
    assert len(images) == 12 and all(len(frame) == 160 * 128 for frame in images)
    assert all(images[i] != images[i + 1] for i in range(0, len(images), 2))
