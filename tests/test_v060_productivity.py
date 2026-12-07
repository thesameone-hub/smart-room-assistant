import os
from pathlib import Path
import shutil
import subprocess

import pytest

from test_v030 import ROOT, compile_cpp


def test_schedule_recurrence_fixture():
    fixture = ROOT / "tests/fixtures/v060-schedule.uc"
    if ucode := shutil.which("ucode"):
        subprocess.run([ucode, str(fixture)], check=True)
        return
    node = shutil.which("node")
    if not node:
        pytest.skip("no ucode or Node fixture runtime")
    # Match the handful of ucode builtins and value-iteration constructs used by
    # the pure calendar module. Native ucode is still required for CGI acceptance.
    source = (ROOT / "integrations/dashboard/router/productivity_schedule.uc").read_text()
    source = source.replace("export function ", "function ").replace("let item in definitions", "let item of definitions")
    source = source.replace("item.kind in [", "contains(item.kind, [").replace("'reminder'])", "'reminder']))")
    source = source.replace("item.repeat in [", "contains(item.repeat, [").replace("'interval'])", "'interval']))")
    script = """
const assert = require('node:assert/strict');
const type = v => Number.isInteger(v) ? 'int' : typeof v === 'boolean' ? 'bool' : v === null ? 'null' : typeof v;
const keys = Object.keys, length = v => v.length, match = (v, re) => re.test(v);
const ord = (v, i) => v.charCodeAt(i), int = Math.trunc, max = Math.max;
const contains = (value, list) => list.includes(value);
const push = (values, value) => values.push(value), sort = (values, cmp) => values.sort(cmp);
const slice = (values, start, end) => values.slice(start, end), print = console.log;
"""
    assertions = fixture.read_text().split("\n", 1)[1]
    subprocess.run([node], input=script + source + assertions, encoding="utf-8", check=True)


def test_sessions_and_occurrences(tmp_path):
    compile_cpp(tmp_path, r'''
#include <cassert>
#include "components/cgdn1_display/productivity.h"

using namespace esphome::cgdn1_productivity;

int main() {
  Engine engine;
  unsigned finished = 0;
  const auto notify = [&](auto, auto, auto, auto, auto) { ++finished; };
  const uint32_t before_wrap = UINT32_MAX - 499;
  assert(engine.start_timer(0, before_wrap, 2000, "Tea"));
  assert(engine.start_timer(1, before_wrap, 3800, "Stretch"));
  assert(!engine.start_timer(3, before_wrap, 5000, "Invalid slot"));
  assert(!engine.start_timer(2, before_wrap, MAX_DURATION + 1, "Invalid duration"));
  assert(engine.start_stopwatch(before_wrap));
  engine.tick(500, 0, notify);
  assert(engine.timers[0].remaining() == 1000 && engine.stopwatch.elapsed == 1000);
  assert(engine.command(engine.timers[0], Action::Pause, 500));
  assert(engine.command(engine.stopwatch, Action::Pause, 500));
  assert(!engine.running() || engine.timers[1].state == State::Running);
  engine.tick(3400, 1700000000, notify);
  assert(engine.stopwatch.elapsed == 1000 && finished == 1);
  // The finished second timer and the paused rest hold no page.
  assert(!engine.running() && engine.active());
  assert(engine.command(engine.timers[0], Action::Extend, 3400, 1000));
  assert(engine.command(engine.timers[0], Action::Resume, 3400));
  assert(engine.command(engine.stopwatch, Action::Resume, 3400));
  engine.tick(5400, 1690000000, notify);
  assert(engine.timers[0].state == State::Complete && engine.stopwatch.elapsed == 3000 && finished == 2);
  assert(engine.command(engine.timers[0], Action::Restart, 5400));
  assert(engine.timers[0].remaining() == 3000);
  assert(engine.command(engine.timers[0], Action::Cancel, 5400));
  assert(engine.command(engine.stopwatch, Action::Reset, 5400));

  FocusSettings settings;
  settings.work = settings.rest = settings.long_rest = 60000;
  settings.cycles = 2;
  settings.environment = Environment::Context;
  assert(engine.start_focus(5400, settings));
  assert(!engine.allow_advisory(false) && engine.allow_advisory(true));
  engine.tick(65400, 0, notify);
  assert(engine.phase == Phase::ShortBreak && engine.focus.state == State::Waiting);
  assert(!engine.allow_advisory(false));
  assert(engine.command(engine.focus, Action::Resume, 65400));
  assert(engine.command(engine.focus, Action::Skip, 65401));
  assert(engine.phase == Phase::Focus && engine.cycle == 2);
  assert(engine.command(engine.focus, Action::Skip, 65402));
  assert(engine.phase == Phase::LongBreak);
  assert(engine.command(engine.focus, Action::Skip, 65403));
  assert(engine.focus.state == State::Complete);
  settings.automatic = true;
  assert(engine.start_focus(65403, settings));
  engine.tick(125403, 0, notify);
  assert(engine.focus.state == State::Running && engine.phase == Phase::ShortBreak);

  Occurrence event;
  assert(copy_text(event.id, "d1-1700000020"));
  assert(copy_text(event.label, "Take a break"));
  assert(!copy_text(event.label, "Over 24 characters will be blocked"));
  event.due = 1700000020;
  event.expires = event.due + EVENT_GRACE;
  assert(!engine.schedule(event, 0));
  assert(engine.schedule(event, event.due - 20));
  assert(engine.schedule(event, event.due - 10));
  unsigned prior = finished;
  engine.tick(125404, 0, notify);
  assert(finished == prior);
  engine.tick(125405, event.due, notify);
  assert(finished == prior + 1 && engine.agenda[0].disposition == Disposition::Active);
  engine.tick(125406, event.due - 3, notify);
  assert(engine.acknowledge(event.id.data(), 125406, true, event.due));
  assert(engine.command(engine.focus, Action::Cancel, 125406));
  engine.tick(425406, event.due + 300, notify);
  assert(finished == prior + 2);
  assert(engine.acknowledge(event.id.data(), 425406, false, event.due + 300));
  assert(!engine.schedule(event, event.expires));
  assert(engine.agenda[0].disposition == Disposition::Dismissed);
  assert(apply_command(engine, "timer start 2 86400 End of day", 425406, 0));
  assert(!apply_command(engine, "timer extend 2 1", 425406, 0));
  assert(!apply_command(engine, "timer cancel 2 unwanted", 425406, 0));
  assert(apply_command(engine, "timer cancel 2", 425406, 0));
  assert(apply_command(engine, "policy set 2 0", 425406, 0) && !engine.policy[2].enabled);
}
''', ROOT)


def test_v8_migration_and_projection(tmp_path):
    from tools.cgdn1_display_settings import rollback_projection, validate_blob
    DATA_ENTRIES, REQUIRED_AVAILABLE = 3, 88

    old, new = compile_cpp(tmp_path, r'''
#include <cassert>
#include <cstdio>
#include "components/cgdn1_display/smart_pages.h"

using namespace esphome::cgdn1_display;
int main() {
  SmartSettings legacy;
  legacy.page_mask &= ~(1u << PM1_PAGE);
  legacy.rotation_mask &= ~(1u << PM1_PAGE);
  legacy.home_page = CLOCK_PAGE;
  legacy.regional_links = 3;
  legacy.sleep_minutes = 0;
  legacy.appearance.shift_distance_px = 1;
  legacy.appearance.page_overrides[FORECAST_PAGE] = OVERRIDE_MODERN;
  const auto old = smart_wire::encode(legacy);
  assert(old.size == 83);
  SmartSettings next;
  assert(smart_wire::decode(old.bytes.data(), old.size, next));
  assert(next.order[2] == FORECAST_PAGE && next.order.back() == INFO_PAGE);
  next.page_mask |= PRODUCTIVITY_MASK;
  next.rotation_mask |= PRODUCTIVITY_MASK;
  next.home_page = PRODUCTIVITY_PAGE;
  next.productivity_mode = 2;
  next.appearance.page_overrides[PRODUCTIVITY_PAGE] = OVERRIDE_HIGH_READABILITY;
  std::swap(next.order[3], next.order[PAGE_COUNT - 2]);
  std::rotate(next.order.begin() + 4, next.order.end() - 2, next.order.end() - 1);
  const auto encoded = smart_wire::encode(next);
  assert(encoded.size == 85);
  SmartSettings read;
  assert(smart_wire::decode(encoded.bytes.data(), encoded.size, read));
  assert(read.page_mask == next.page_mask && read.rotation_mask == next.rotation_mask && read.order == next.order);
  assert(read.home_page == PRODUCTIVITY_PAGE && read.productivity_mode == 2 && read.appearance == next.appearance);
  auto corrupt = encoded.bytes;
  corrupt[50] ^= 1;
  assert(!smart_wire::decode(corrupt.data(), corrupt.size(), read));
  SmartNavigation nav;
  next.home_page = CLOCK_PAGE;
  nav.refresh(next, {}, 1000);
  assert(!(nav.effective().page_mask & PRODUCTIVITY_MASK));
  NavigationContext context;
  context.productivity_attention = true;
  nav.refresh(next, {}, 2000, context);
  assert(nav.effective().page_mask & PRODUCTIVITY_MASK);
  for (const auto *record : {&old, &encoded}) {
    for (size_t i = 0; i < record->size; ++i) std::printf("%02x", record->bytes[i]);
    std::puts("");
  }
}
''', ROOT).split()
    assert validate_blob(new) == new
    assert rollback_projection(new, "0.5.3") == old
    assert DATA_ENTRIES == 3 and REQUIRED_AVAILABLE == 88


def test_productivity_mqtt_bounds(tmp_path):
    arduino = ROOT / ".esphome/build/cgdn1-prod/managed_components/bblanchon__arduinojson/src"
    if not arduino.exists():
        pytest.skip("pinned ArduinoJson headers unavailable")
    shutil.copytree(ROOT / "components/cgdn1_display", tmp_path / "esphome/components/cgdn1_display")
    compile_cpp(tmp_path, r'''
#include <cassert>
#include "productivity_wire.h"

using namespace esphome::cgdn1_productivity;
using namespace cgdn1_mqtt;
int main() {
  const uint32_t now = 1750000000;
  Engine engine;
  const std::string label(24, '"');
  for (size_t index = 0; index < COUNTDOWNS; ++index) assert(engine.start_timer(index, 0, MAX_DURATION, label));
  assert(engine.start_stopwatch(0));
  FocusSettings focus;
  assert(copy_text(focus.label, label));
  focus.notify = false;
  assert(engine.start_focus(0, focus));
  JsonDocument doc;
  productivity_sessions(doc, engine, now);
  assert(measureJson(doc) <= 430);
  for (uint32_t i = 1; i <= 4; ++i) assert(apply_command(engine, "stopwatch lap", MAX_DURATION - 5 + i, now));
  assert(!engine.record_lap(MAX_DURATION));
  doc.clear();
  engine.revision = UINT32_MAX;
  for (auto &timer : engine.timers) timer.elapsed = MAX_DURATION;
  engine.focus.elapsed = MAX_DURATION;
  productivity_sessions(doc, engine, UINT32_MAX);
  assert(measureJson(doc) <= 512);
  assert(doc["laps_ms"][3] == MAX_DURATION - 1);
  assert(apply_command(engine, "stopwatch clear-laps", MAX_DURATION - 1, now));
  assert(!engine.lap_count && !engine.clear_laps());
  for (size_t index = 0; index < engine.agenda.size(); ++index) {
    auto &item = engine.agenda[index];
    assert(copy_text(item.id, std::to_string(index) + std::string(23, 'a')));
    item.due = now + 12345;
    item.disposition = Disposition::Snoozed;
  }
  doc.clear();
  productivity_events(doc, engine, now);
  assert(measureJson(doc) <= 430);
  RecentIds ids;
  doc.clear();
  doc["v"] = 1;
  doc["ts"] = now;
  doc["ttl"] = 15;
  doc["id"] = "0123456789abcdef0123456789abcdef";
  doc["op"] = "productivity";
  doc["command"] = "focus start 180 180 180 12 0 0 3 Test";
  std::string id, command;
  assert(std::string_view(productivity_command(doc.as<JsonObjectConst>(), now, ids, id, command)) == "applied");
  assert(std::string_view(productivity_command(doc.as<JsonObjectConst>(), now + 1, ids, id, command)) == "replayed_or_busy");
  assert(!productivity_command(doc.as<JsonObjectConst>(), now + 15, ids, id, command));
  ProductivityAgenda agenda;
  Engine device;
  for (unsigned i = 0; i < UPCOMING; ++i) {
    doc.clear();
    doc["v"] = 1;
    doc["ts"] = now;
    doc["index"] = i;
    doc["id"] = "d1-1750000200";
    doc["due"] = now + 200;
    doc["expires"] = now + 500;
    doc["kind"] = i == 0 ? "profile8" : "reminder";
    doc["title"] = label;
    doc["body"] = std::string(48, '\\');
    assert(measureJson(doc) < 320);
    assert(agenda.accept(doc.as<JsonObjectConst>(), now, device) == (i == UPCOMING - 1));
  }
  assert(device.agenda[0].profile_slot == 8);
  assert(device.agenda[0].due == now + 200 && !device.agenda[1].id[0]);
}
''', arduino, tmp_path, ROOT / "components/cgdn1_mqtt")


def test_productivity_oled(tmp_path):
    frames = compile_cpp(tmp_path, r'''
#include <cassert>
#include <iostream>
#include "components/cgdn1_display/productivity_page.h"
#include "components/cgdn1_display/ui_fonts.h"
#include "components/cgdn1_display/ui_layout.h"

using namespace esphome::cgdn1_productivity;
using namespace esphome::cgdn1_display;

int main() {
  for (unsigned scene = 0; scene < 10; ++scene) {
    Engine state;
    auto notify = [](auto, auto, auto, auto, auto) {};
    if (scene < 4) {
      state.view = View::Timer;
      assert(state.start_timer(0, 0, scene == 2 ? MAX_DURATION : 1500000, "Afternoon break reminder"));
      state.tick(scene == 3 ? 1500000 : 420000, 0, notify);
      if (scene == 1) assert(state.command(state.timers[0], Action::Pause, 420000));
    } else if (scene == 4) {
      state.view = View::Stopwatch;
      state.start_stopwatch(0);
      state.tick(4321000, 0, notify);
      assert(state.record_lap(4321000));
    } else if (scene < 7) {
      state.view = View::Focus;
      FocusSettings options;
      options.environment = Environment::Context;
      state.start_focus(0, options);
      if (scene == 6) state.tick(options.work, 0, notify);
    } else {
      state.view = View::Agenda;
      if (scene == 7) {
        Occurrence event;
        assert(copy_text(event.id, "d1-1750000300"));
        assert(copy_text(event.label, "Check ventilation and PM"));
        event.due = 1750000300;
        event.expires = event.due + 300;
        state.schedule(event, 1750000000);
      }
    }
    AppearanceSettings appearance;
    apply_profile_preset(appearance, scene % 2 ? PROFILE_HIGH_READABILITY : PROFILE_MODERN);
    const auto &body = *select_bitmap_font(appearance.body_font, ROLE_BODY);
    const auto &hero_font = *select_bitmap_font(appearance.sensor_font, ROLE_HERO, TEXT_NORMAL, appearance.num_weight);
    const auto lum = resolve_luminance(appearance.profile, false, scene == 1);
    std::array<uint8_t, 160 * 128> pixels{};
    std::array<unsigned, 160 * 128> owners{};
    unsigned operation = 1;
    auto plot = [&](int x, int y, uint8_t level) {
      assert(x >= 4 && x < 156 && y >= 4 && y < 124);
      auto &owner = owners[y * 160 + x];
      assert(!owner || owner == operation);
      owner = operation;
      auto &pixel = pixels[y * 160 + x];
      pixel = std::max(level, pixel);
    };
    draw_productivity(state, scene == 9 ? 0 : 1750000000, "Check ventilation",
      [&](const std::string &text) { return measure_bitmap_text(body, text); },
      [&](int x, int y, bool center, const char *text) {
        ++operation;
        draw_bitmap_text_gray(body, x, y, center ? 2 : 0, text, plot, lum.secondary);
      },
      [&](int x, int y, const char *text, const char *maximum) {
        ++operation;
        const int scale = std::min(100, 14400 / bitmap_text_right_extent(hero_font, maximum));
        draw_bitmap_text_gray(hero_font, x, y, 2, text, plot, lum.primary, false, false, scale);
      },
      [&](int x, int y, int width) {
        ++operation;
        for (int i = 0; i < width; ++i) plot(x + i, y, lum.secondary);
      },
      [](uint32_t, char *out, size_t size) { std::snprintf(out, size, "09:05"); });
    for (auto pixel : pixels) std::cout << "0123456789abcdef"[pixel];
    std::cout << '\n';
  }
}
''', ROOT).splitlines()
    assert len(frames) == 10 and all(len(frame) == 160 * 128 for frame in frames)
    if not (directory := os.getenv("CGDN1_PRODUCTIVITY_PREVIEWS")):
        return
    from PIL import Image, ImageDraw

    path = Path(directory)
    path.mkdir(parents=True, exist_ok=True)
    sheet = Image.new("RGB", (5 * 340, 2 * 300), "#242a31")
    draw = ImageDraw.Draw(sheet)
    titles = ("Timer running", "Paused and dimmed", "24-hour timer", "Timer complete", "Stopwatch",
              "Focus context", "Manual break", "Agenda", "Empty agenda", "Clock unavailable")
    for i, (title, frame) in enumerate(zip(titles, frames)):
        image = Image.frombytes("L", (160, 128), bytes(int(value, 16) * 17 for value in frame))
        image.save(path / f"productivity-{i}.png")
        x, y = 10 + 340 * (i % 5), 10 + 300 * (i // 5)
        draw.text((x, y), f"{title} / {'High Readability' if i % 2 else 'Modern'}", fill="white")
        sheet.paste(image.resize((320, 256), Image.Resampling.NEAREST), (x, y + 24))
    sheet.save(path / "productivity-comparison.png")
