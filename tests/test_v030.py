"""Host checks for the opt-in V0.3 MQTT contract and firmware OLED copy."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from cgdn1_image import validate_cgdn1_image
from conftest import require
from test_esphome_image import parse_csv, STOCK
from test_prod_v01 import _Loader, _load_prod_yaml

ROOT = Path(__file__).resolve().parents[1]


def compile_cpp(tmp_path, source, *includes):
    cxx = shutil.which("g++") or shutil.which("clang++")
    if not cxx:
        pytest.skip("no host C++ compiler")
    cpp = tmp_path / "main.cpp"
    exe = tmp_path / "contract.exe"
    cpp.write_text(source, encoding="utf-8")
    subprocess.run([cxx, "-std=c++17", "-O2", "-o", str(exe), str(cpp),
                    *[f"-I{directory}" for directory in includes]], check=True)
    return subprocess.check_output([exe], encoding="utf-8")


def test_profile_wiring_and_web_order():
    prod = _load_prod_yaml()
    profile = yaml.load((ROOT / "packages/prod_mqtt.yaml").read_text(), Loader=_Loader)
    mqtt = profile["mqtt"]
    assert "mqtt" not in prod
    assert prod["api"]["reboot_timeout"] == mqtt["reboot_timeout"] == "0s"
    assert prod["web_server"]["auth"]["type"] == "digest"
    assert not prod["web_server"]["ota"]
    assert mqtt["clean_session"] and mqtt["idf_send_async"]
    assert mqtt["topic_prefix"] is None and mqtt["log_topic"] is None
    assert not any(mqtt[key] for key in ("discovery", "discover_ip", "wait_for_connection"))
    assert "client_id" not in mqtt  # The pinned ESPHome default includes the device MAC suffix.
    assert mqtt["will_message"]["retain"] and mqtt["birth_message"]["retain"]
    topics = [record["topic"] for record in mqtt["on_message"]]
    for key, value in profile["substitutions"].items():
        topics = [topic.replace("${" + key + "}", value) for topic in topics]
    topics = [topic.replace("${mqtt_device_namespace}", "cgdn1") for topic in topics]
    assert topics == [
        "home/productivity/agenda", "cgdn1/productivity/set",
        "home/outdoor/weather", "home/outdoor/aqi", "home/outdoor/forecast", "home/outdoor/aqi_forecast",
        "home/intel/action",
        "home/infra/transmission/status", "home/infra/nas/status", "home/infra/backup/status",
        "home/infra/network/status", "home/infra/routers/status",
        "home/calendar/events",
        "cgdn1/control/set", "cgdn1/notify/push",
    ]
    assert "globals" not in profile
    for event in prod["event"]:
        assert event["entity_category"] == "diagnostic"
        assert event["web_server"]["sorting_group_id"] == "grp_diag"
        assert event["web_server"]["sorting_weight"] == 100
    for pm in ("pm_1_0", "pm_2_5", "pm_10_0"):
        pms = next(s for s in prod["sensor"] if pm in s)
        assert pms[pm]["accuracy_decimals"] == 0


def test_mqtt_payloads_and_expiry(tmp_path):
    json_dirs = list((ROOT / ".esphome/build").glob("*/managed_components/bblanchon__arduinojson/src"))
    if not json_dirs:
        pytest.skip("build the opt-in profile to materialize pinned ArduinoJson headers")
    compile_cpp(tmp_path, r'''
#include <cassert>
#include "contracts.h"
#include "notify.h"

using namespace cgdn1_mqtt;
constexpr uint32_t now = 1750000010;
const char *air = R"({"v":1,"ts":1750000000,"pm25":8.5,"pm10":17,"us_aqi":35,"src":"fixture"})";
const char *weather = R"({"v":1,"ts":1750000000,"temp_c":27,"rh":60,"wmo":0,"src":"fixture"})";
const char *note = R"({"v":1,"ts":1750000000,"id":"foo-1","title":"","text":"Check air","ttl":20,"urgent":false})";

int main() {
  JsonDocument doc;
  Context context;
  assert(!context.air(now).ts && !context.weather(now).ts);
  assert(context.accept_air(object(air, doc), 0));  // Retained before SNTP.
  assert(!context.air(0).ts && context.air(now).pm25 == 8.5f);
  assert(!context.accept_air(object(air, doc), now));  // Duplicate timestamp.
  assert(context.accept_weather(object(weather, doc), now));
  assert(context.weather(now).temp == 27);
  assert(!context.air(now + CONTEXT_AGE).ts && !context.weather(now + CONTEXT_AGE).ts);
  assert(!context.accept_air(object(R"({"v":1,"ts":1750000000,"pm25":"8","pm10":17,"us_aqi":35,"src":"fixture"})", doc), now));
  assert(!context.accept_air(object(R"({"v":1,"ts":1750000000,"pm25":-1,"pm10":17,"us_aqi":35,"src":"fixture"})", doc), now));
  assert(!context.accept_air(object(R"({"v":1,"ts":1750000000,"pm25":8,"pm10":17,"us_aqi":35})", doc), now));
  assert(!context.accept_weather(object(R"({"v":1,"ts":1750000000,"temp_c":27,"rh":101,"wmo":0,"src":"fixture"})", doc), now));
  assert(!context.accept_weather(object(R"({"v":1,"ts":1750000011,"temp_c":27,"rh":60,"wmo":0,"src":"fixture"})", doc), now));
  assert(!object(std::string(513, 'x'), doc));
  assert(!object(std::string(note) + "{}", doc));
  assert(!object("{", doc));
  assert(!object(R"({'v':1,'ts':1750000000})", doc));
  assert(!object(R"({v:1,"ts":1750000000})", doc));
  assert(!object(R"({"v":1,"v":1,"ts":1750000000})", doc));
  assert(!object(R"({"v":01,"ts":1750000000})", doc));
  assert(!object(R"({"v":2,"ts":1750000000})", doc));
  assert(!object(R"({"v":true,"ts":1750000000})", doc));
  assert(!object(R"({"v":1,"ts":1750000000.5})", doc));

  const std::string slots = "036000------------036610100" + std::string(21 * Forecast::SLOT_WIDTH, '-');
  const std::string forecast_head = R"({"v":1,"ts":1750000000,"src":"open-meteo","base":1750003600,)";
  const auto packet = [&](const std::string &daily, const std::string &hourly) {
    return forecast_head + daily + ",\"hourly\":\"" + hourly + "\"}";
  };
  const std::string daily = R"("until":1750024000,"hi":36,"lo":-4)";
  const auto valid = packet(daily, slots);
  assert(valid.size() < MAX_PAYLOAD && context.accept_forecast(object(valid, doc), 0));
  assert(context.forecast(0) == nullptr);
  const auto current = context.forecast(now);
  assert(current && current->base == 1750003600 && current->until == 1750024000);
  assert(current->high == 36 && current->low == -4 && current->hours[0].temp == -4);
  assert(current->hours[0].rain == 255 && current->hours[1].wmo == 255);
  assert(current->hours[2].wmo == 61 && current->hours[2].daylight == 0 && current->hours[2].rain == 100);
  assert(context.forecast(now + CONTEXT_AGE) == nullptr);
  assert(!context.accept_forecast(object(valid, doc), now));
  Context rejected;
  assert(!rejected.accept_forecast(object(valid, doc), now + CONTEXT_AGE));
  assert(!rejected.accept_forecast(object(valid, doc), now - 30));
  assert(!rejected.accept_forecast(object(packet(daily, slots.substr(1)), doc), now));
  assert(!rejected.accept_forecast(object(packet(daily, std::string(slots.size(), '-')), doc), now));
  assert(!rejected.accept_forecast(object(packet(daily, "036000255" + slots.substr(9)), doc), now));
  assert(!rejected.accept_forecast(object(packet(R"("until":null,"hi":null,"bad":null)", slots), doc), now));
  assert(!rejected.accept_forecast(object(packet(R"("until":1750024000,"hi":-4,"lo":36)", slots), doc), now));
  assert(rejected.accept_forecast(object(packet(R"("until":null,"hi":null,"lo":null)", slots), doc), now));
  assert(rejected.forecast(now)->until == 0);

  Notification n;
  assert(notification(object(note, doc), now, n));
  assert(n.id == "foo-1" && n.expires == now + 10);
  assert(!notification(object(note, doc), n.expires, n));
  assert(!notification(object(note, doc), 0, n));
  assert(!notification(object(R"({"v":1,"ts":1750000000,"id":"bad/id","title":"","text":"note","ttl":20,"urgent":false})", doc), now, n));
  assert(!notification(object(R"({"v":1,"ts":1750000000,"id":"ok","title":"","text":"note","ttl":20,"urgent":1})", doc), now, n));
  assert(!notification(object(R"({"v":1,"ts":1750000000,"id":"ok","title":"","text":"bad\u0000input","ttl":20,"urgent":false})", doc), now, n));

  RecentIds ids;
  assert(notification(object(note, doc), now, n));
  assert(ids.admit(n, now));
  assert(!ids.admit(n, now));
  for (unsigned i = 0; i < 15; ++i) {
    n.id = std::to_string(i);
    assert(ids.admit(n, now));
  }
  n.id = "overflow";
  assert(!ids.admit(n, now));
  n.expires = now + 30;
  assert(ids.admit(n, now + 10));

  cgdn1_notify::Queue queue;
  cgdn1_notify::Message local;
  local.id = "local";
  local.text = "Local message";
  cgdn1_notify::Message expiring = local;
  expiring.id = "mqtt:foo-1";
  expiring.has_expiry = true;
  expiring.expires_at_ms = 30;
  assert(queue.push(local) && queue.push(expiring));
  queue.tick(29);
  assert(queue.size() == 2);
  queue.tick(30);
  assert(queue.size() == 1 && queue.current().id == "local");
  auto outcomes = queue.take_outcomes();
  assert(outcomes.size() == 1 && outcomes[0].response == "timeout");
  queue.clear("local");
  expiring.expires_at_ms = 0;
  assert(queue.push(expiring));
  queue.tick(0xffffffffu);
  assert(queue.active());
  queue.tick(0);
  assert(!queue.active());
}
''', json_dirs[0], ROOT / "components/cgdn1_mqtt", ROOT / "components/cgdn1_notify")


def test_assistant_copy_and_previews(tmp_path):
    components = tmp_path / "esphome/components"
    for name in ("cgdn1_advisor", "cgdn1_display"):
        shutil.copytree(ROOT / "components" / name, components / name, ignore=shutil.ignore_patterns("__pycache__"))
    rendered = compile_cpp(tmp_path, r'''
#include <cassert>
#include <iostream>
#include "esphome/components/cgdn1_display/assistant_copy.h"
#include "esphome/components/cgdn1_display/text_layout.h"

using namespace esphome::cgdn1_display;
using cgdn1_advisor::AdviceCode;
using cgdn1_advisor::OutdoorAir;
void preview(AssistantCopy copy, bool hint = false, bool snoozed = false) {
    std::cout << copy.headline << '|' << copy.detail << '|' << (hint ? assistant_hint(snoozed) : "") << '|';
    draw_ui_icon(snoozed ? UI_ICON_SNOOZE : *copy.icon, 4, 37, [](int x, int y) { std::cout << x << ',' << y << ';'; });
    std::cout << '\n';
}
int main() {
  for (int n = 0; n <= static_cast<int>(AdviceCode::HUMI_LOW); ++n) {
    const auto copy = assistant_copy(static_cast<AdviceCode>(n));
    if (n >= static_cast<int>(AdviceCode::PM25_ALERT) && n <= static_cast<int>(AdviceCode::PM25_ELEVATED))
      assert(copy.icon == &UI_ICON_PURIFIER);
    preview(copy);
  }
  preview(assistant_copy(AdviceCode::CO2_HIGH, OutdoorAir::FAVORABLE));
  preview(assistant_copy(AdviceCode::CO2_VERY_HIGH, OutdoorAir::HIGH_PM), true);
  preview(assistant_copy(AdviceCode::CO2_VERY_HIGH, OutdoorAir::HIGH_PM), true, true);
}
''', tmp_path)
    ttf = ROOT / "assets/fonts"
    fonts = [ttf / f"RobotoCondensed-{weight}.ttf" for weight in (700, 900)]
    assert all(f.exists() for f in fonts), "missing bundled OLED fonts"
    from PIL import Image, ImageDraw, ImageFont

    info = ImageFont.truetype(str(fonts[0]), 14, layout_engine=ImageFont.Layout.BASIC)
    small = ImageFont.truetype(str(fonts[1]), 16, layout_engine=ImageFont.Layout.BASIC)
    title = ImageFont.truetype(str(fonts[1]), 18, layout_engine=ImageFont.Layout.BASIC)
    output = os.getenv("CGDN1_PREVIEW_DIR")
    for i, row in enumerate(rendered.splitlines()):
        headline, detail, hint, pixels = row.split("|")
        icon = [tuple(map(int, pair.split(","))) for pair in pixels.rstrip(";").split(";")]
        font = title if title.getlength(headline) <= 134 else small
        assert font.getlength(headline) <= 134
        assert info.getlength(detail) <= 156
        for sx in range(-2, 3):
            for sy in range(-2, 3):
                image = Image.new("1", (160, 128))
                draw = ImageDraw.Draw(image)
                draw.text((24 + sx, 37 + sy), headline, font=font, fill=1, anchor="lt")
                draw.text((80 + sx, 85 + sy), detail, font=info, fill=1, anchor="mt")
                if hint:
                    draw.text((80 + sx, 108 + sy), hint, font=info, fill=1, anchor="mt")
                draw.point([(x + sx, y + sy) for x, y in icon], fill=1)
                left, top, right, bottom = image.getbbox()
                assert 2 <= left < right <= 158 and 2 <= top < bottom <= 126
                if output and sx == sy == 0:
                    Path(output).mkdir(parents=True, exist_ok=True)
                    image.save(Path(output) / f"assistant-copy-{i:02d}.png")
def test_mqtt_image_and_sdkconfig():
    build = ROOT / ".esphome/build/cgdn1-prod-mqtt"
    image = build / "build/firmware.ota.bin"
    require(image.exists(), "compile cgdn1_prod_mqtt.yaml for the MQTT image gate")
    assert parse_csv(build / "partitions.csv") == STOCK
    sdk = (build / "sdkconfig.cgdn1-prod").read_text()
    for key in ("CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE", "CONFIG_ESP_WIFI_NVS_ENABLED",
                "CONFIG_ESP_PHY_CALIBRATION_AND_DATA_STORAGE"):
        assert f"# {key} is not set" in sdk
    for key in ("CONFIG_ESPTOOLPY_FLASHMODE_DIO", "CONFIG_ESPTOOLPY_FLASHFREQ_80M",
                "CONFIG_ESPTOOLPY_FLASHSIZE_4MB", "CONFIG_ESP_MAC_IGNORE_MAC_CRC_ERROR"):
        assert f"{key}=y" in sdk
    data = image.read_bytes()
    facts = validate_cgdn1_image(data)
    assert facts["chip_id"] == 0
    iram = [addr + size for addr, size in facts["segment_list"] if 0x40080000 <= addr < 0x400BFFFF]
    assert iram and max(iram) < 0x400A0000
