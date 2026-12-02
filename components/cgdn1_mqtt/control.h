#pragma once

#include "contracts.h"
#include "esphome/components/cgdn1_display/smart_pages.h"

namespace cgdn1_mqtt {

enum class Operation { DISPLAY, BRIGHTNESS, PAGES, SMART_PAGES, READ_PAGES, CLOCK, SHOW_PAGE,
                       ROTATION, PROTECTION, RESET_PAGES, SNOOZE, NOTIFY, READ_LIGHTING, LIGHTING, NIGHT,
                       READ_SETTINGS, SETTINGS };

struct Control {
  std::string id, title, body;
  uint32_t expires{0};
  Operation op{};
  int value{0}, duration{0};
  uint8_t led_mode{0}, led_scale{0}, led_brightness{0};
  uint32_t color{0};
  bool enabled{false}, urgent{false};
  bool smart_specified{false};
  uint8_t protect_mode{0}, dim_after{2}, sleep_after{15}, night_start{22}, night_end{7};
  uint16_t pm25_thresh{25}, co2_thresh{850};
  bool touch_wake{true}, notify_on{true}, notify_adv{true}, notify_wake{true}, notify_quiet{true}, notify_led{true};
  uint8_t notify_ttl{15};
  esphome::cgdn1_display::SmartSettings settings;
};

inline bool integer(JsonVariantConst value, int low, int high) {
  return value.is<int>() && value.as<int>() >= low && value.as<int>() <= high;
}

inline bool parse_control(JsonObjectConst root, uint32_t now, Control &out) {
  using namespace esphome::cgdn1_display;
  const uint32_t ts = root["ts"].as<uint32_t>();
  if (!text(root["id"], 32, false, out.id) || out.id.size() != 32 ||
      out.id.find_first_not_of("0123456789abcdef") != std::string::npos ||
      !integer(root["ttl"], 1, 20))
    return false;
  const auto ttl = root["ttl"].as<uint32_t>();
  if (!recent(ts, now, ttl) || ts > UINT32_MAX - ttl) return false;
  out.expires = ts + ttl;

  const auto op = root["op"].as<std::string_view>();
  if (op == "display" && root.size() == 6 && root["on"].is<bool>()) {
    out.op = Operation::DISPLAY;
    out.enabled = root["on"].as<bool>();
  } else if (op == "brightness" && root.size() == 6 && integer(root["value"], 1, 6)) {
    out.op = Operation::BRIGHTNESS;
    out.value = root["value"].as<int>();
  } else if (op == "show_page" && root.size() == 6 && integer(root["value"], 0, PAGE_COUNT - 1)) {
    out.op = Operation::SHOW_PAGE;
    out.value = root["value"].as<int>();
  } else if (op == "rotation" && root["on"].is<bool>() && integer(root["seconds"], 15, 300) &&
      (root.size() == 7 || (root.size() == 8 && root["smart"].is<bool>()))) {
    out.op = Operation::ROTATION;
    out.enabled = root["on"].as<bool>();
    out.value = root["seconds"].as<int>();
    out.smart_specified = root.size() == 8;
    out.settings.smart_rotation = root["smart"].as<bool>();
  } else if (op == "protection" && root.size() == 7 && integer(root["shift"], 10, 60) && integer(root["dim"], 10, 60)) {
    out.op = Operation::PROTECTION;
    out.settings.shift_interval_s = root["shift"].as<int>();
    out.settings.dim_ratio_pct = root["dim"].as<int>();
  } else if ((op == "pages" || op == "smart_pages") && root.size() == (op == "pages" ? 10 : 11) &&
      integer(root["return_minutes"], 0, 15)) {
    const auto order = root["order"].as<std::string_view>();
    if (order.size() == PAGE_COUNT) {
      constexpr std::string_view hex14 = "0123456789abcd";
      if (!integer(root["visible"], 1, ALL_PAGES_V4) || !integer(root["rotate"], 0, ALL_PAGES_V4) ||
          !integer(root["home"], 0, PAGE_COUNT - 1) ||
          order.find_first_not_of(hex14) != std::string_view::npos) return false;
      for (size_t i = 0; i < PAGE_COUNT; ++i) out.settings.order[i] = static_cast<uint8_t>(hex14.find(order[i]));
    } else if (order.size() == LEGACY_PAGE_COUNT) {
      if (!integer(root["visible"], 1, ALL_PAGES_V2) || !integer(root["rotate"], 0, ALL_PAGES_V2) ||
          !integer(root["home"], 0, LEGACY_PAGE_COUNT - 1) ||
          order.find_first_not_of("0123456789") != std::string_view::npos) return false;
      std::array<uint8_t, LEGACY_PAGE_COUNT> legacy{};
      for (size_t i = 0; i < LEGACY_PAGE_COUNT; ++i) legacy[i] = static_cast<uint8_t>(order[i] - '0');
      if (legacy.back() != INFO_PAGE) return false;
      out.settings.order = migrate_legacy_order(legacy);
    } else {
      return false;
    }
    out.settings.page_mask = root["visible"].as<int>();
    out.settings.rotation_mask = root["rotate"].as<int>();
    out.settings.home_page = root["home"].as<int>();
    out.settings.home_return_min = root["return_minutes"].as<int>();
    if (op == "pages" && (out.settings.page_mask & CONDITIONAL_INFRA_MASK) == 0 && order.size() == LEGACY_PAGE_COUNT)
      out.settings.infra_modes = {0, 0, 0, 0};
    if (!valid_page_settings(out.settings)) return false;
    if (op == "smart_pages" && !smart_wire::parse_extension(root["sensors"].as<std::string_view>(), out.settings))
      return false;
    out.op = op == "smart_pages" ? Operation::SMART_PAGES : Operation::PAGES;
  } else if (op == "read_pages" && root.size() == 5) {
    out.op = Operation::READ_PAGES;
  } else if (op == "read_lighting" && root.size() == 5) {
    out.op = Operation::READ_LIGHTING;
  } else if (op == "read_settings" && root.size() == 5) {
    out.op = Operation::READ_SETTINGS;
  } else if (op == "settings" && root.size() == 19 &&
      integer(root["protect_mode"], 0, 2) && integer(root["dim_after"], 0, 30) &&
      integer(root["sleep_after"], 0, 60) && root["touch_wake"].is<bool>() &&
      integer(root["night_start"], 0, 23) && integer(root["night_end"], 0, 23) &&
      integer(root["pm25_thresh"], 15, 50) && integer(root["co2_thresh"], 800, 1400) &&
      root["notify_on"].is<bool>() && root["notify_adv"].is<bool>() &&
      root["notify_wake"].is<bool>() && root["notify_quiet"].is<bool>() &&
      root["notify_led"].is<bool>() && integer(root["notify_ttl"], 5, 60)) {
    out.protect_mode = root["protect_mode"].as<uint8_t>();
    out.dim_after = root["dim_after"].as<uint8_t>();
    out.sleep_after = root["sleep_after"].as<uint8_t>();
    out.touch_wake = root["touch_wake"].as<bool>();
    out.night_start = root["night_start"].as<uint8_t>();
    out.night_end = root["night_end"].as<uint8_t>();
    out.pm25_thresh = root["pm25_thresh"].as<uint16_t>();
    out.co2_thresh = root["co2_thresh"].as<uint16_t>();
    out.notify_on = root["notify_on"].as<bool>();
    out.notify_adv = root["notify_adv"].as<bool>();
    out.notify_wake = root["notify_wake"].as<bool>();
    out.notify_quiet = root["notify_quiet"].as<bool>();
    out.notify_led = root["notify_led"].as<bool>();
    out.notify_ttl = root["notify_ttl"].as<uint8_t>();
    out.op = Operation::SETTINGS;
  } else if (op == "lighting" && root.size() == 10 && integer(root["mode"], 0, 2) &&
      integer(root["scale"], 0, 3) && integer(root["brightness"], 10, 100) &&
      root["brightness"].as<int>() % 5 == 0 && integer(root["manual_brightness"], 1, 100)) {
    constexpr std::string_view hex = "0123456789abcdef";
    const auto color = root["color"].as<std::string_view>();
    if (color.size() != 6 || color.find_first_not_of(hex) != std::string_view::npos) return false;
    out.color = 0;
    for (auto digit : color) out.color = (out.color << 4) | hex.find(digit);
    out.led_mode = root["mode"].as<uint8_t>();
    out.led_scale = root["scale"].as<uint8_t>();
    out.led_brightness = root["brightness"].as<uint8_t>();
    out.value = root["manual_brightness"].as<int>();
    out.op = Operation::LIGHTING;
  } else if (op == "night" && root.size() == 6 && root["on"].is<bool>()) {
    out.op = Operation::NIGHT;
    out.enabled = root["on"].as<bool>();
  } else if (op == "clock" && root.size() == 10 && integer(root["style"], 0, AIR_CLOCK) &&
      integer(root["fields"], 0, 31) && integer(root["row"], 0, NO_ROW) &&
      integer(root["battery"], 0, BATTERY_HIDDEN) && root["format24"].is<bool>()) {
    out.op = Operation::CLOCK;
    out.settings.style = root["style"].as<int>();
    out.settings.clock_fields = root["fields"].as<int>();
    out.settings.bottom_row = root["row"].as<int>();
    out.settings.battery_icon = root["battery"].as<int>();
    out.settings.clock_24h = root["format24"].as<bool>();
  } else if (op == "reset_pages" && root.size() == 5) {
    out.op = Operation::RESET_PAGES;
  } else if (op == "snooze" && root.size() == 5) {
    out.op = Operation::SNOOZE;
  } else if (op == "notify" && root.size() == 10 && integer(root["duration"], 5, 120) &&
      root["wake"].is<bool>() && root["urgent"].is<bool>() &&
      text(root["title"], 48, true, out.title) && text(root["body"], 180, false, out.body) &&
      out.body.find_first_not_of(' ') != std::string::npos) {
    out.op = Operation::NOTIFY;
    out.duration = root["duration"].as<int>();
    out.enabled = root["wake"].as<bool>();
    out.urgent = root["urgent"].as<bool>();
  } else {
    return false;
  }
  return true;
}

inline void apply_preferences(const Control &command, esphome::cgdn1_display::PageSettings &p) {
  const auto &q = command.settings;
  switch (command.op) {
    case Operation::PAGES:
    case Operation::SMART_PAGES:
    case Operation::RESET_PAGES:
      p.order = q.order;
      p.page_mask = q.page_mask;
      p.rotation_mask = q.rotation_mask;
      p.home_page = q.home_page;
      p.home_return_min = q.home_return_min;
      if (command.op == Operation::RESET_PAGES) {
        p.auto_rotate = q.auto_rotate;
        p.rotate_interval_s = q.rotate_interval_s;
      }
      break;
    case Operation::CLOCK:
      p.style = q.style;
      p.clock_fields = q.clock_fields;
      p.bottom_row = q.bottom_row;
      p.battery_icon = q.battery_icon;
      p.clock_24h = q.clock_24h;
      break;
    case Operation::ROTATION:
      p.auto_rotate = command.enabled;
      p.rotate_interval_s = command.value;
      break;
    case Operation::PROTECTION:
      p.shift_interval_s = q.shift_interval_s;
      p.dim_ratio_pct = q.dim_ratio_pct;
      break;
    default: break;
  }
}

inline void apply_preferences(const Control &command, esphome::cgdn1_display::SmartSettings &p) {
  using namespace esphome::cgdn1_display;
  apply_preferences(command, static_cast<PageSettings &>(p));
  if (command.op == Operation::ROTATION && command.smart_specified) p.smart_rotation = command.settings.smart_rotation;
  if (command.op == Operation::SMART_PAGES || command.op == Operation::RESET_PAGES) {
    p.conditional = command.settings.conditional;
    p.layouts = command.settings.layouts;
    p.targets = command.settings.targets;
    p.smart_rotation = command.settings.smart_rotation;
    p.attention_visit = command.settings.attention_visit;
    p.assistant_conditional = command.settings.assistant_conditional;
    p.forecast_conditional = command.settings.forecast_conditional;
    p.infra_modes = command.settings.infra_modes;
  }
}

inline RecentIds &control_ids() {
  static RecentIds ids;
  return ids;
}

}  // namespace cgdn1_mqtt
