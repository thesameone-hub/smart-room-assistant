"""Host tests and 160x128 OLED preview generation for V0.4.5 infrastructure pages and V4 schema."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil

import pytest

from test_v030 import ROOT, compile_cpp
from tools import cgdn1_display_settings as dset


DISPLAY = ROOT / "components/cgdn1_display"
MQTT_DIR = ROOT / "components/cgdn1_mqtt"
TX_FX = json.loads((ROOT / "tests/fixtures/transmission-rpc.json").read_text(encoding="utf-8")) if (ROOT / "tests/fixtures/transmission-rpc.json").exists() else None
NET_FX = json.loads((ROOT / "tests/fixtures/network-status.json").read_text(encoding="utf-8"))
RTR_FX = json.loads((ROOT / "tests/fixtures/routers-status.json").read_text(encoding="utf-8"))


def test_v4_schema_migration_roundtrip_and_corruption_cpp(tmp_path):
    compile_cpp(tmp_path, r'''
#include <cassert>
#include <cstring>
#include "smart_pages.h"
using namespace esphome::cgdn1_display;

int main() {
  // 1. V2 (16B) and V3 (61B) migrate cleanly into 14-page layout without resetting user config
  const page_wire::Bytes v035{0x49, 0x55, 0x02, 0xb7, 0x31, 0xa7, 0x96, 0x02,
                            0x61, 0x27, 0x80, 0x00, 0x3f, 0x06, 0x64, 0xd1};
  SmartSettings mig;
  assert(smart_wire::decode(v035.data(), v035.size(), mig));
  assert(mig.home_page == FORECAST_PAGE && mig.order.back() == INFO_PAGE);
  assert((mig.page_mask & CONDITIONAL_INFRA_MASK) == 0);
  assert(mig.order[9] == DOWNLOADS_PAGE && mig.order[10] == NAS_PAGE &&
         mig.order[11] == BACKUP_PAGE && mig.order[12] == NETWORK_PAGE);
  assert(smart_wire::encode(mig).size == 16);

  // V3 (61B) with smart sensor target & modern layout preserves existing 10-page settings
  mig.layouts[3] = SENSOR_MODERN;
  mig.conditional = 1u << 3;
  mig.targets[3] = {0, 1000, 50};
  const auto v3 = smart_wire::encode(mig);
  assert(v3.size == 61 && v3.bytes[0] == 'I' && v3.bytes[1] == 'U' && v3.bytes[2] == 3);
  SmartSettings from_v3;
  assert(smart_wire::decode(v3.bytes.data(), v3.size, from_v3));
  assert(from_v3.layouts[3] == SENSOR_MODERN && from_v3.conditional == (1u << 3));

  // 2. V4 (62B IU\x04) encodes 14-page custom order, infra masks, and per-page infra modes
  SmartSettings v4;
  v4.order = migrate_v4_order({CLOCK_PAGE, NETWORK_PAGE, DOWNLOADS_PAGE, FORECAST_PAGE, ASSISTANT_PAGE,
              PM1_PAGE, PM25_PAGE, PM10_PAGE, CO2_PAGE, TEMP_PAGE, RH_PAGE,
              NAS_PAGE, BACKUP_PAGE, INFO_PAGE});
  v4.page_mask = ALL_PAGES_V4;
  v4.rotation_mask = ALL_PAGES_V4 & ~INFO_MASK;
  v4.home_page = NETWORK_PAGE;
  v4.infra_modes = {INFRA_ACTIVE_OR_ATTENTION, INFRA_ATTENTION, INFRA_ALWAYS, INFRA_ATTENTION};
  v4.intel_modes = {0, 0, 0};
  v4.layouts[5] = SENSOR_DETAILED;
  v4.smart_rotation = true;
  v4.attention_visit = true;
  const auto enc = smart_wire::encode(v4);
  assert(enc.size == 62 && enc.bytes[0] == 'I' && enc.bytes[1] == 'U' && enc.bytes[2] == 4);

  SmartSettings dec;
  assert(smart_wire::decode(enc.bytes.data(), enc.size, dec));
  assert(dec.order == v4.order && (dec.page_mask & ALL_PAGES_V4) == v4.page_mask && (dec.rotation_mask & ALL_PAGES_V4) == v4.rotation_mask);
  assert(dec.page_mask == ALL_PAGES_V5);  // V4 Smart/All-pages upgrades enable conditional V5 intel pages
  assert(dec.home_page == NETWORK_PAGE && dec.infra_modes == v4.infra_modes);
  assert(dec.layouts[5] == SENSOR_DETAILED && dec.smart_rotation && dec.attention_visit);

  // Reject invalid infra mode (e.g. "When active" (1) on NAS/Backup/Network)
  auto bad_mode = v4;
  bad_mode.infra_modes[1] = INFRA_ACTIVE;
  assert(smart_wire::encode(bad_mode).size == 0);

  // Single-bit corruption across all 62 bytes fails CRC cleanly
  for (size_t i = 0; i < enc.size; ++i) {
    auto corrupt = enc.bytes;
    corrupt[i] ^= 1;
    assert(!smart_wire::decode(corrupt.data(), corrupt.size(), dec));
  }
  return 0;
}
''', DISPLAY)


def test_python_v4_snapshot_validation_and_rollback_projection(tmp_path):
    hex_blob = compile_cpp(tmp_path, r'''
#include <iostream>
#include "smart_pages.h"
using namespace esphome::cgdn1_display;
int main() {
  SmartSettings s;
  s.order = migrate_v4_order({CLOCK_PAGE, NETWORK_PAGE, DOWNLOADS_PAGE, FORECAST_PAGE, ASSISTANT_PAGE,
             PM1_PAGE, PM25_PAGE, PM10_PAGE, CO2_PAGE, TEMP_PAGE, RH_PAGE,
             NAS_PAGE, BACKUP_PAGE, INFO_PAGE});
  s.page_mask = ALL_PAGES_V4;
  s.rotation_mask = ALL_PAGES_V4 & ~INFO_MASK;
  s.home_page = NETWORK_PAGE;
  s.layouts[3] = SENSOR_DETAILED;
  s.conditional = 1u << 3;
  s.targets[3] = {0, 1000, 50};
  s.infra_modes = {INFRA_ACTIVE_OR_ATTENTION, INFRA_ATTENTION, INFRA_ALWAYS, INFRA_ATTENTION};
  s.intel_modes = {0, 0, 0};
  const auto enc = smart_wire::encode(s);
  const auto hx = smart_wire::to_hex(enc.bytes, enc.size);
  std::cout << hx.data();
  return 0;
}
''', DISPLAY).strip()
    assert len(hex_blob) == 124
    assert dset.validate_blob(hex_blob) == hex_blob
    flipped = ("0" if hex_blob[10] != "0" else "1") + hex_blob[11:]
    with pytest.raises(ValueError):
        dset.validate_blob(hex_blob[:10] + flipped)

    v3_hex = dset.rollback_projection(hex_blob, "0.3.7")
    assert len(v3_hex) == 122 and bytes.fromhex(v3_hex)[:3] == b"IU\x03"
    v2_hex = dset.rollback_projection(hex_blob, "0.3.5")
    assert len(v2_hex) == 32 and bytes.fromhex(v2_hex)[:3] == b"IU\x02"
    v1_hex = dset.rollback_projection(hex_blob, "0.3.3")
    assert len(v1_hex) == 32 and bytes.fromhex(v1_hex)[:3] == b"IU\x01"


def test_infra_conditional_visibility_and_smart_rotation_cpp(tmp_path):
    compile_cpp(tmp_path, r'''
#include <cassert>
#include <string>
#include "smart_pages.h"
using namespace esphome::cgdn1_display;

int main() {
  SmartSettings s;
  s.page_mask = (1u << CLOCK_PAGE) | (1u << DOWNLOADS_PAGE) | (1u << NAS_PAGE) |
                (1u << BACKUP_PAGE) | (1u << NETWORK_PAGE) | INFO_MASK;
  s.rotation_mask = s.page_mask & ~INFO_MASK;
  s.infra_modes = {INFRA_ACTIVE, INFRA_ATTENTION, INFRA_ATTENTION, INFRA_ATTENTION};
  s.smart_rotation = true;
  s.attention_visit = true;

  SmartNavigation nav;
  std::array<PageSample, SENSOR_PAGES> samples{};

  // Quiet idle state: NAS standby is NOT attention, Downloads idle is hidden, Network healthy is hidden
  NavigationContext ctx;
  ctx.infra_known = {true, true, true, true};
  nav.refresh(s, samples, 1000, ctx);
  assert(nav.effective().page_mask == ((1u << CLOCK_PAGE) | INFO_MASK));
  assert(nav.attention() == 0);
  assert(std::string(nav.reasons()) == "hhhhhhiiiihhh");

  // Downloads active -> visible ('a'), not rotating as alert unless faulted
  ctx.infra_active[0] = true;
  nav.refresh(s, samples, 2000, ctx);
  assert((nav.effective().page_mask & (1u << DOWNLOADS_PAGE)) != 0);
  assert(!(nav.effective().page_mask & (1u << NAS_PAGE)));
  assert(nav.attention() == 0);

  // Network alert -> visible + enters Smart rotation attention & visits
  ctx.infra_attention[3] = true;
  nav.refresh(s, samples, 3000, ctx);
  assert((nav.effective().page_mask & (1u << NETWORK_PAGE)) != 0);
  assert(nav.attention() == (1u << NETWORK_PAGE));
  assert(nav.attention_page(35000, true) == NETWORK_PAGE);

  // Manual show() lease surfaces hidden NAS page without altering configured masks
  assert(nav.show(s, NAS_PAGE, 40000));
  nav.refresh(s, samples, 40001, ctx);
  assert(nav.showing_lease() && (nav.effective().page_mask & (1u << NAS_PAGE)));
  return 0;
}
''', DISPLAY)


def test_mqtt_contracts_control_result_size_and_local_staleness(tmp_path):
    headers = list((ROOT / ".esphome/build").glob("*/managed_components/bblanchon__arduinojson/src"))
    if not headers:
        pytest.skip("pinned ArduinoJson headers unavailable")
    shutil.copytree(DISPLAY, tmp_path / "esphome/components/cgdn1_display")

    net_json = json.dumps(NET_FX["network_status"], separators=(",", ":"))
    rtr_json = json.dumps(RTR_FX["routers_status"], separators=(",", ":"))
    now_ts = int(NET_FX["now"])

    compile_cpp(tmp_path, rf'''
#include <cassert>
#include <cstdio>
#include <cstring>
#include <string>
#include "control.h"
using namespace cgdn1_mqtt;
using namespace esphome::cgdn1_display;

int main() {{
  JsonDocument doc;
  Context ctx;
  const uint32_t now = {now_ts};

  // Transmission
  const char *tx_p = R"({{"v":1,"ts":{now_ts - 10},"src":"transmission","avail":true,"err":null,"active":2,"queued":1,"down_bps":1500000,"up_bps":250000,"progress":64,"failed":0,"last_event":null,"last_event_ts":null}})";
  auto r_tx = object(tx_p, doc);
  assert(r_tx && ctx.accept_transmission(r_tx, now));
  assert(ctx.transmission(now).avail && ctx.transmission(now).progress == 64);
  assert(ctx.transmission(now + 200).ts == 0);  // Locally stale after 180s!

  // NAS
  const char *nas_p = R"({{"v":1,"ts":{now_ts - 10},"src":"nas","mounted":true,"disk_ok":true,"power":"standby","smart":"passed","used_pct":14,"avail_gb":1502,"total_gb":1832,"last_smart_ts":{now_ts - 900},"last_cap_ts":{now_ts - 900},"last_event":null,"last_event_ts":null}})";
  auto r_nas = object(nas_p, doc);
  assert(r_nas && ctx.accept_nas(r_nas, now));
  assert(ctx.nas(now).power == NasPower::STANDBY && ctx.nas(now).used_pct == 14);
  assert(ctx.nas(now + 200).ts == 0);

  // Backup
  const char *bkp_p = R"({{"v":1,"ts":{now_ts - 60},"src":"backup","state":"completed","last_attempt_ts":{now_ts - 3600},"last_success_ts":{now_ts - 3576},"duration_s":24,"next_ts":{now_ts + 500000},"r_ok":4,"r_total":4,"routers":"r1:ok,r2:ok,r3:ok,r4:ok","last_event":"completed","last_event_ts":{now_ts - 3576}}})";
  auto r_bkp = object(bkp_p, doc);
  assert(r_bkp && ctx.accept_backup(r_bkp, now));
  assert(ctx.backup(now).state == BackupState::COMPLETED && ctx.backup(now).r_ok == 4);

  // Network & Routers from V0.4.4 sanitized fixtures
  auto r_net = object(R"({net_json})", doc);
  assert(r_net && ctx.accept_network(r_net, now));
  assert(ctx.network(now).gw == LinkState::OK && ctx.network(now).temp_c == 61);
  assert(ctx.network(now + 185).ts == 0);  // Locally detects collector offline when TTL expires

  auto r_rtr = object(R"({rtr_json})", doc);
  assert(r_rtr && ctx.accept_routers(r_rtr, now));
  assert(ctx.routers(now).online == 4 && ctx.routers(now).total == 4);

  // 14-page control.h wire parsing & worst-case control/result byte limit (<= 512 B)
  Control cmd;
  const std::string c_raw = std::string(R"({{"v":1,"ts":1796016600,"ttl":15,"id":"0123456789abcdef0123456789abcdef","op":"smart_pages","order":"019234567abcd8","visible":16383,"rotate":16127,"home":13,"return_minutes":15,"sensors":")") + std::string(80, '0') + R"("}})";
  auto rc = object(c_raw, doc);
  assert(rc && parse_control(rc, 1796016600, cmd));
  assert(cmd.settings.home_page == NETWORK_PAGE && cmd.settings.order.back() == INFO_PAGE);

  // Legacy 10-digit pages command still accepted cleanly
  Control leg;
  auto rl = object(R"({{"v":1,"ts":1796016600,"ttl":15,"id":"0123456789abcdef0123456789abcdef","op":"pages","order":"0192345678","visible":1023,"rotate":767,"home":9,"return_minutes":2}})", doc);
  assert(rl && parse_control(rl, 1796016600, leg) && leg.settings.order.back() == INFO_PAGE);

  // Settings command validation
  Control sc;
  auto rs = object(R"({{"v":1,"ts":1796016600,"ttl":15,"id":"0123456789abcdef0123456789abcdef","op":"settings","protect_mode":1,"dim_after":2,"sleep_after":15,"touch_wake":true,"night_start":22,"night_end":7,"pm25_thresh":25,"co2_thresh":1000,"notify_on":true,"notify_adv":true,"notify_wake":true,"notify_quiet":true,"notify_led":true,"notify_ttl":20}})", doc);
  assert(rs && parse_control(rs, 1796016600, sc) && sc.op == Operation::SETTINGS && sc.protect_mode == 1);

  // Worst-case cgdn1/control/result response payload must stay <= 512 bytes
  JsonDocument res;
  res["v"] = 1;
  res["ts"] = 1796016600u;
  res["id"] = "0123456789abcdef0123456789abcdef";
  res["op"] = "smart_pages";
  res["status"] = "replayed_or_busy";
  res["page"] = 13;
  res["home"] = 13;
  res["visible"] = 16383;
  res["rotate"] = 16383;
  res["return_minutes"] = 15;
  res["order"] = "019234567abcd8";
  res["style"] = 3;
  res["fields"] = 31;
  res["row"] = 3;
  res["battery"] = 2;
  res["format24"] = true;
  res["rotation_on"] = true;
  res["seconds"] = 300;
  res["shift"] = 60;
  res["dim"] = 60;
  res["sensors"] = std::string(80, 'f');
  res["effective"] = 16383;
  res["storage"] = "pending";
  res["night"] = true;
  res["reason"] = "tttttttttt";
  std::string out;
  serializeJson(res, out);
  assert(out.size() <= MAX_PAYLOAD);
  return 0;
}}
''', tmp_path, headers[0], MQTT_DIR)


def test_infra_oled_pages_bounds_pixel_shifts_and_previews(tmp_path):
    from PIL import Image, ImageDraw, ImageFont

    cache = ROOT / "assets/fonts"
    f_info_path = cache / "RobotoCondensed-700.ttf"
    assert f_info_path.is_file(), "missing bundled OLED font"
    f_info = ImageFont.truetype(str(f_info_path), 14, layout_engine=ImageFont.Layout.BASIC)
    f_title = ImageFont.truetype(str(f_info_path), 16, layout_engine=ImageFont.Layout.BASIC)
    glyphs = [*range(32, 127), 0xB0, 0xB7]
    widths = [
        ",".join(str(round(font.getlength(chr(code)))) for code in glyphs)
        for font in (f_info, f_title)
    ]

    rendered = compile_cpp(tmp_path, r'''
#include <cstring>
#include <iostream>
#include "infra_pages.h"
using namespace esphome::cgdn1_display;

int main() {
  const int wtab[2][97] = {{''' + widths[0] + "},{" + widths[1] + r'''}};
  const auto measure_for = [&](bool is_title) {
    return [is_title, &wtab](const std::string &s) -> int {
      int total = 0;
      for (size_t i = 0; i < s.size(); ++i) {
        const unsigned char ch = static_cast<unsigned char>(s[i]);
        if (ch >= 32 && ch <= 126) total += wtab[is_title][ch - 32];
        else if (ch == 0xC2 && i + 1 < s.size() && static_cast<unsigned char>(s[i + 1]) == 0xB0) { total += wtab[is_title][95]; ++i; }
        else if (ch == 0xC2 && i + 1 < s.size() && static_cast<unsigned char>(s[i + 1]) == 0xB7) { total += wtab[is_title][96]; ++i; }
      }
      return total;
    };
  };
  auto m_info = measure_for(false), m_title = measure_for(true);
  auto emit_frame = [](const char *name, auto fn) {
    std::cout << "FRAME:" << name << '\n';
    fn(
      [](int x, int y, int align, bool title_font, const char *text) {
        std::cout << "T|" << x << '|' << y << '|' << align << '|' << title_font << '|' << text << '\n';
      },
      [](int x, int y) {
        std::cout << "P|" << x << '|' << y << '\n';
      }
    );
    std::cout << "END\n";
  };

  // Downloads: active, idle, rpc_err, stale
  emit_frame("downloads_active", [&](auto pr, auto pl) {
    DownloadsView v{true, true, true, 0, 2, 1, 0, 1850000, 140000, 64};
    draw_downloads_page(v, m_info, m_title, pr, pl);
  });
  emit_frame("downloads_idle", [&](auto pr, auto pl) {
    DownloadsView v{true, true, true, 0, 0, 0, 0, 0, 24000, -1};
    draw_downloads_page(v, m_info, m_title, pr, pl);
  });
  emit_frame("downloads_error", [&](auto pr, auto pl) {
    DownloadsView v{true, true, false, 2, 0, 0, 0, 0, 0, -1};
    draw_downloads_page(v, m_info, m_title, pr, pl);
  });
  emit_frame("downloads_stale", [&](auto pr, auto pl) {
    DownloadsView v{false, false, false, 1, 0, 0, 0, 0, 0, -1};
    draw_downloads_page(v, m_info, m_title, pr, pl);
  });

  // NAS: standby cached, active warn, error/unmounted, stale
  emit_frame("nas_standby", [&](auto pr, auto pl) {
    NasView v{true, true, true, true, 2, 1, 14, 1502, 1832, 900, true, 900, true};
    draw_nas_page(v, m_info, m_title, pr, pl);
  });
  emit_frame("nas_active_warn", [&](auto pr, auto pl) {
    NasView v{true, true, true, true, 1, 1, 96, 72, 1832, 300, true, 60, true};
    draw_nas_page(v, m_info, m_title, pr, pl);
  });
  emit_frame("nas_unmounted", [&](auto pr, auto pl) {
    NasView v{true, true, false, false, 0, 0, -1, -1, -1, 0, false, 0, false};
    draw_nas_page(v, m_info, m_title, pr, pl);
  });
  emit_frame("nas_stale", [&](auto pr, auto pl) {
    NasView v{true, false, false, false, 0, 0, -1, -1, -1, 0, false, 0, false};
    draw_nas_page(v, m_info, m_title, pr, pl);
  });

  // Backups: completed, failed, overdue, unknown
  emit_frame("backup_completed", [&](auto pr, auto pl) {
    BackupView v{true, true, 1, 4, 4, 24, 172800, true, 432000, true, "r1:ok,r2:ok,r3:ok,r4:ok"};
    draw_backup_page(v, m_info, m_title, pr, pl);
  });
  emit_frame("backup_failed", [&](auto pr, auto pl) {
    BackupView v{true, true, 2, 3, 4, 30, 3600, true, 500000, true, "r1:ok,r2:fail,r3:ok,r4:ok"};
    draw_backup_page(v, m_info, m_title, pr, pl);
  });
  emit_frame("backup_unknown", [&](auto pr, auto pl) {
    BackupView v{true, true, 0, -1, -1, -1, 0, false, 371000, true, ""};
    draw_backup_page(v, m_info, m_title, pr, pl);
  });
  emit_frame("backup_stale", [&](auto pr, auto pl) {
    BackupView v{false, false, 0, -1, -1, -1, 0, false, 0, false, ""};
    draw_backup_page(v, m_info, m_title, pr, pl);
  });

  // Network: normal, maint, alert, stale
  emit_frame("network_normal", [&](auto pr, auto pl) {
    NetworkView v{true, true, 1, 1, 1, 1, true, true, false, false, 0, 43210, 0.42f, 54, 61, 128.4f, 24.1f, 4, 4, {1, 1, 1, 1}};
    draw_network_page(v, m_info, m_title, pr, pl);
  });
  emit_frame("network_maint", [&](auto pr, auto pl) {
    NetworkView v{true, true, 3, 3, 3, 1, true, true, true, false, 0, 45, 0.90f, 52, 59, 5.0f, 1.0f, 1, 4, {3, 3, 1, 3}};
    draw_network_page(v, m_info, m_title, pr, pl);
  });
  emit_frame("network_alert", [&](auto pr, auto pl) {
    NetworkView v{true, true, 1, 2, 1, 2, false, true, false, false, 1, 9000, 1.45f, 78, 68, 12.0f, 3.0f, 3, 4, {1, 2, 1, 1}};
    draw_network_page(v, m_info, m_title, pr, pl);
  });
  emit_frame("network_all_down", [&](auto pr, auto pl) {
    NetworkView v{true, true, 1, 1, 1, 1, true, true, false, false, 0, 43210, 0.42f, 54, 61, 128.4f, 24.1f, 0, 4, {2, 2, 2, 2}};
    draw_network_page(v, m_info, m_title, pr, pl);
  });
  emit_frame("network_stale", [&](auto pr, auto pl) {
    NetworkView v{false, false, 0, 0, 0, 0, false, false, false, false, 0, 0, NAN, -1, -1, NAN, NAN, 0, 0, {0, 0, 0, 0}};
    draw_network_page(v, m_info, m_title, pr, pl);
  });
  return 0;
}
''', DISPLAY)

    frames = []
    cur = None
    for line in rendered.splitlines():
        if line.startswith("FRAME:"):
            cur = {"name": line.split(":", 1)[1], "items": []}
        elif line == "END":
            assert cur is not None
            frames.append(cur)
            cur = None
        elif cur is not None:
            cur["items"].append(line)

    assert len(frames) == 17
    preview_dir = os.getenv("CGDN1_PREVIEW_DIR")
    all_down = next(f for f in frames if f["name"] == "network_all_down")["items"]
    # Previously the four-state string consumed the row and silently dropped the "Routers" label.
    assert any(i.endswith("|Down") for i in all_down) and any(i.endswith("|R1 R2 R3 R4") for i in all_down)
    for frame in frames:
        for sx in range(-2, 3):
            for sy in range(-2, 3):
                img = Image.new("1", (160, 128), 0)
                draw = ImageDraw.Draw(img)
                for raw in frame["items"]:
                    parts = raw.split("|")
                    if parts[0] == "P":
                        x, y = int(parts[1]) + sx, int(parts[2]) + sy
                        assert 2 <= x < 158 and 16 <= y < 126, f"{frame['name']} pixel OOB ({x},{y})"
                        img.putpixel((x, y), 1)
                    else:
                        x, y, align, is_t, txt = int(parts[1]) + sx, int(parts[2]) + sy, int(parts[3]), int(parts[4]), parts[5]
                        if frame["name"].startswith("network_"):
                            assert ".." not in txt, f"{frame['name']} truncated text '{txt}'"
                        font = f_title if is_t else f_info
                        anchor = "rt" if align == 1 else ("mt" if align == 2 else "lt")
                        box = draw.textbbox((x, y), txt, font=font, anchor=anchor)
                        assert 2 <= box[0] and box[2] <= 158 and 16 <= box[1] and box[3] <= 126, (
                            f"{frame['name']} text '{txt}' OOB {box} at shift ({sx},{sy})"
                        )
                        draw.text((x, y), txt, font=font, anchor=anchor, fill=1)
                if preview_dir and (sx, sy) in ((0, 0), (-2, -2), (2, 2)):
                    out_dir = Path(preview_dir)
                    out_dir.mkdir(parents=True, exist_ok=True)
                    sfx = "0" if sx == 0 else ("m2" if sx < 0 else "p2")
                    img.save(out_dir / f"{frame['name']}_{sfx}.png")


def test_g4_contracts_accept_transmission_details_cpp(tmp_path):
    headers = list((ROOT / ".esphome/build").glob("*/managed_components/bblanchon__arduinojson/src"))
    if not headers:
        pytest.skip("pinned ArduinoJson headers unavailable")
    compile_cpp(tmp_path, r'''
#include <cassert>
#include <cstring>
#include "contracts.h"
using namespace cgdn1_mqtt;

int main() {
  JsonDocument doc;
  Context ctx;
  const uint32_t now = 1796120100u;

  // 13-key legacy payload (old Router): accepted, defaults fail_name="" / fail_err=NONE / failed_ack=0
  auto r13 = object(R"({"v":1,"ts":1796120090,"src":"transmission","avail":true,"err":null,"active":0,"queued":0,"down_bps":0,"up_bps":0,"progress":null,"failed":1,"last_event":"failed","last_event_ts":1796120080})", doc);
  assert(r13 && ctx.accept_transmission(r13, now));
  assert(ctx.transmission(now).failed == 1 && ctx.transmission(now).fail_name[0] == '\0' && ctx.transmission(now).fail_err == TxFailErr::NONE);

  // 17-key G4 payload with UTF-8 name, local error, and fack
  auto r17 = object(R"({"v":1,"ts":1796120095,"src":"transmission","avail":true,"err":null,"active":1,"queued":0,"down_bps":100000,"up_bps":5000,"progress":50,"failed":2,"fid":42,"fname":"Ubuntu-\u20ac-ISO.iso","ferr":"local","fack":1,"last_event":"failed","last_event_ts":1796120090})", doc);
  assert(r17 && ctx.accept_transmission(r17, now));
  auto tx = ctx.transmission(now);
  assert(tx.failed == 2 && tx.fid == 42u && tx.failed_ack == 1);
  assert(tx.fail_err == TxFailErr::LOCAL && std::strcmp(tx.fail_name.data(), "Ubuntu-\xe2\x82\xac-ISO.iso") == 0);

  // Reject invalid ferr, control char in fname, overlong fname, or fname when failed==0
  auto bad_ferr = object(R"({"v":1,"ts":1796120096,"src":"transmission","avail":true,"err":null,"active":0,"queued":0,"down_bps":0,"up_bps":0,"progress":null,"failed":1,"fid":43,"ferr":"other","last_event":null,"last_event_ts":null})", doc);
  assert(bad_ferr && !ctx.accept_transmission(bad_ferr, now));
  auto bad_ctrl = object(R"({"v":1,"ts":1796120096,"src":"transmission","avail":true,"err":null,"active":0,"queued":0,"down_bps":0,"up_bps":0,"progress":null,"failed":1,"fid":43,"fname":"bad\u0007name","last_event":null,"last_event_ts":null})", doc);
  assert(bad_ctrl && !ctx.accept_transmission(bad_ctrl, now));
  auto bad_zero = object(R"({"v":1,"ts":1796120096,"src":"transmission","avail":true,"err":null,"active":0,"queued":0,"down_bps":0,"up_bps":0,"progress":null,"failed":0,"fid":0,"fname":"stale","last_event":null,"last_event_ts":null})", doc);
  assert(bad_zero && !ctx.accept_transmission(bad_zero, now));

  // Clearing failed -> 0 clears fail_name, fail_err, fid while accepting fack
  auto clr = object(R"({"v":1,"ts":1796120098,"src":"transmission","avail":true,"err":null,"active":0,"queued":0,"down_bps":0,"up_bps":0,"progress":null,"failed":0,"fid":0,"fack":2,"last_event":null,"last_event_ts":null})", doc);
  assert(clr && ctx.accept_transmission(clr, now));
  tx = ctx.transmission(now);
  assert(tx.failed == 0 && tx.fid == 0 && tx.failed_ack == 2 && tx.fail_err == TxFailErr::NONE && tx.fail_name[0] == '\0');
  return 0;
}
''', headers[0], MQTT_DIR)


def test_g4_downloads_failure_oled_layout_and_bounds_cpp(tmp_path):
    """Verify G4 Downloads OLED layouts, (+N) suffix preservation, 25-shift bounds, and no 'acked' line."""
    compile_cpp(tmp_path, r'''
#include <cassert>
#include <cstring>
#include <functional>
#include <string>
#include <vector>
#include "infra_pages.h"
using namespace esphome::cgdn1_display;

struct DrawCall { int x, y, align; bool title; std::string text; };

static void check_case(const DownloadsView &v, int char_w_info, int char_w_title,
                       std::vector<DrawCall> &calls) {
  calls.clear();
  std::function<int(const std::string &)> m_info = [&](const std::string &s) { return int(s.size()) * char_w_info; };
  std::function<int(const std::string &)> m_title = [&](const std::string &s) { return int(s.size()) * char_w_title; };
  auto pr =[&](int x, int y, int align, bool is_t, const char *txt) {
    calls.push_back({x, y, align, is_t, txt});
    const int w = is_t ? m_title(txt) : m_info(txt);
    const int h = is_t ? 16 : 14;
    const int left = align == 1 ? x - w : (align == 2 ? x - w / 2 : x);
    const int right = left + w;
    for (int sx = -2; sx <= 2; ++sx) {
      for (int sy = -2; sy <= 2; ++sy) {
        assert(left + sx >= 2 && right + sx <= 158);
        assert(y + sy >= 16 && y + h + sy <= 126);
      }
    }
  };
  auto pl = [&](int x, int y) {
    for (int sx = -2; sx <= 2; ++sx)
      for (int sy = -2; sy <= 2; ++sy)
        assert(x + sx >= 2 && x + sx < 158 && y + sy >= 16 && y + sy < 126);
  };
  draw_downloads_page(v, m_info, m_title, pr, pl);
}

static bool has_text(const std::vector<DrawCall> &calls, const char *needle) {
  for (const auto &c : calls)
    if (c.text.find(needle) != std::string::npos) return true;
  return false;
}

int main() {
  std::vector<DrawCall> calls;
  // Test both standard (7/8 px) and wide monospace (9/10 px) metrics
  for (int cw : {7, 9}) {
    // 1. Single local failure
    DownloadsView v1{};
    v1.mqtt_online = v1.fresh = v1.avail = true;
    v1.failed = 1; v1.fail_err = 1;
    std::strcpy(v1.fail_name, "Linux-ISO-2026.iso");
    check_case(v1, cw, cw + 1, calls);
    assert(has_text(calls, "FAIL") && has_text(calls, "1 failed") && has_text(calls, "Local error"));

    // 2. Multi tracker failure with max 48B name: (+2) suffix MUST survive truncation
    DownloadsView v2{};
    v2.mqtt_online = v2.fresh = v2.avail = true;
    v2.failed = 3; v2.fail_err = 2;
    std::strcpy(v2.fail_name, "VeryLongReleaseArchiveNameForTestingTruncation48");
    check_case(v2, cw, cw + 1, calls);
    assert(has_text(calls, "FAIL") && has_text(calls, "3 failed") && has_text(calls, "(+2)") && has_text(calls, "Tracker error"));

    // 3. Active + failure simultaneously: FAIL tag beats ACTIVE, progress bar + Loc: prefix + (+1)
    DownloadsView v3{};
    v3.mqtt_online = v3.fresh = v3.avail = true;
    v3.active = 2; v3.progress = 55; v3.down_bps = 1500000; v3.failed = 2; v3.fail_err = 1;
    std::strcpy(v3.fail_name, "ExtremelyLongFailedTorrentNameThatNeedsFitting");
    check_case(v3, cw, cw + 1, calls);
    assert(has_text(calls, "FAIL") && !has_text(calls, "ACTIVE") && has_text(calls, "Loc:") && has_text(calls, "(+1)"));

    // 4. Legacy old-Router failure (no fail_name, no fail_err)
    DownloadsView v4{};
    v4.mqtt_online = v4.fresh = v4.avail = true;
    v4.failed = 1;
    check_case(v4, cw, cw + 1, calls);
    assert(has_text(calls, "FAIL") && has_text(calls, "Check dashboard") && has_text(calls, "Needs attention"));

    // 5. Idle (e.g. after all failures acknowledged): IDLE tag and NO "acked" text
    DownloadsView v5{};
    v5.mqtt_online = v5.fresh = v5.avail = true;
    check_case(v5, cw, cw + 1, calls);
    assert(has_text(calls, "IDLE") && !has_text(calls, "acked"));
  }
  return 0;
}
''', DISPLAY)
