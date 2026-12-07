#pragma once

#include "contracts.h"
#include "esphome/components/cgdn1_display/room_profiles.h"
#include "esphome/components/cgdn1_display/smart_pages.h"

namespace cgdn1_mqtt {

enum class Operation { DISPLAY, BRIGHTNESS, PAGES, SMART_PAGES, READ_PAGES, CLOCK, SHOW_PAGE,
                       CUSTOM_READ, CUSTOM_SET, PROFILE_APPLY, ROTATION, PROTECTION, RESET_PAGES, RESTORE_DISMISSED, SNOOZE, NOTIFY, NOTIFY_ACK, READ_LIGHTING, LIGHTING, NIGHT,
                       READ_SETTINGS, SETTINGS, READ_APPEARANCE, APPEARANCE, TEST_PATTERN, OLED_TIMERS };

struct Control {
  std::string id, title, body, target;
  uint32_t expires{0}, base_revision{0}, boot_id{0};
  Operation op{};
  int value{0}, duration{0};
  uint8_t led_mode{0}, led_scale{0}, led_brightness{0};
  int8_t regional_links{-1};
  int8_t productivity_mode{-1};
  bool legacy_layout{false};
  bool custom_clock{false};
  bool custom_layout{false};
  bool custom_palette{false};
  bool custom_effect{false};
  bool custom_touch{false};
  uint8_t left{}, centre{}, right{};
  bool custom_profile{false};
  room_profiles::Profile profile;
  std::string expected;
  bool custom_rule{false};
  uint8_t rule_metric{0}, rule_compare{0}, rule_action{0}, rule_param{0};
  float rule_threshold{0}, rule_hysteresis{0};
  uint16_t rule_duration{0}, rule_wstart{0}, rule_wend{0};
  uint32_t rule_cooldown{0};
  uint8_t led_source{0}, led_effect{0}, effect_period{4}, quiet_pct{100};
  esphome::cgdn1_display::WidgetPage widget;
  uint32_t color{0};
  bool enabled{false}, urgent{false}, persistent{false}, led{true};
  bool smart_specified{false};
  bool has_shift_cfg{false};
  uint8_t protect_mode{0}, dim_after{2}, sleep_after{15}, night_start{22}, night_end{7};
  uint8_t night_start_m{0}, night_end_m{0};
  bool night_has_min{false};
  uint16_t pm25_thresh{25}, co2_thresh{850};
  bool touch_wake{true}, notify_on{true}, notify_adv{true}, notify_wake{true}, notify_quiet{true}, notify_led{true};
  uint8_t notify_ttl{15};
  bool has_intel_prefs{false}, pred_on{true}, n_pred{true}, n_vent{false}, n_act{true}, vent_on{true};
  uint8_t pred_h{15};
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
  } else if (op == "profile_apply") {
    if (root.size() != 9 || !integer(root["key"], 1, 8) || !root["revision"].is<uint32_t>() ||
        !root["boot"].is<uint32_t>() || !text(root["expected"], 100, false, out.expected)) return false;
    out.op = Operation::PROFILE_APPLY;
    out.value = root["key"]; out.base_revision = root["revision"]; out.boot_id = root["boot"];
    out.custom_profile = true;
  } else if (op == "custom_read" || op == "custom_set") {
    const bool write = op == "custom_set";
    const auto kind = root["kind"].as<std::string_view>();
    out.custom_clock = kind == "clock";
    out.custom_layout = kind == "layout";
    out.custom_palette = kind == "palette";
    out.custom_effect = kind == "led_effect";
    out.custom_touch = kind == "touch";
    out.custom_profile = kind == "profile";
    out.custom_rule = kind == "rule";
    const int fields = write ? (out.custom_touch ? 13 : out.custom_rule ? 21 : out.custom_layout ? 17 : out.custom_effect ? 14 : 12) : 8;
    if (root.size() != fields || !integer(root["schema"], 1, 1) ||
        (!out.custom_touch && !out.custom_profile && !out.custom_clock && !out.custom_layout && !out.custom_palette && !out.custom_effect && !out.custom_rule && kind != "dwell") ||
        !integer(root["key"], out.custom_layout ? PAGE_COUNT : (out.custom_rule || out.custom_profile) ? 1 : 0,
                 out.custom_clock || out.custom_effect || out.custom_touch ? 0 : (out.custom_rule || out.custom_profile) ? 8 : out.custom_palette ? 9 : PAGE_COUNT + CUSTOM_PAGE_SLOTS - 1))
      return false;
    out.op = write ? Operation::CUSTOM_SET : Operation::CUSTOM_READ;
    out.value = root["key"].as<int>();
    if (write) {
      if (!root["revision"].is<uint32_t>() || !root["boot"].is<uint32_t>()) return false;
      if (out.custom_touch) {
        if (!integer(root["left"],0,4) || !integer(root["centre"],0,4) || !integer(root["right"],0,4)) return false;
        out.left = root["left"]; out.centre = root["centre"]; out.right = root["right"];
      } else if (out.custom_profile) {
        if (!root["name"].is<const char *>() || !root["values"].is<const char *>() ||
            !out.profile.values.decode(root["values"].as<std::string_view>())) return false;
        auto name = root["name"].as<std::string_view>();
        if (name.size() > 20 || (!name.empty() && name.find_first_not_of(' ') == name.npos)) return false;
        for (char c : name) if (c < 32 || c > 126) return false;
        if (name.empty() && out.profile.values != room_profiles::Values{}) return false;
        out.profile.name.assign(name);
      } else if (out.custom_rule) {
        if (!root["enabled"].is<bool>() || !integer(root["metric"],0,7) || !integer(root["compare"],0,1) ||
            !root["threshold"].is<float>() || !root["hysteresis"].is<float>() ||
            !integer(root["duration"],0,3600) || !integer(root["wstart"],0,1439) || !integer(root["wend"],0,1439) ||
            !integer(root["cooldown"],60,86400) || !integer(root["action"],0,4) || !integer(root["param"],0,17))
          return false;
        out.enabled = root["enabled"].as<bool>();
        out.rule_metric = root["metric"]; out.rule_compare = root["compare"];
        out.rule_threshold = root["threshold"]; out.rule_hysteresis = root["hysteresis"];
        out.rule_duration = root["duration"]; out.rule_wstart = root["wstart"]; out.rule_wend = root["wend"];
        out.rule_cooldown = root["cooldown"]; out.rule_action = root["action"]; out.rule_param = root["param"];
      } else if (out.custom_effect) {
        if (!integer(root["source"],0,9) || !integer(root["effect"],0,3) ||
            !integer(root["period"],2,10) || !integer(root["quiet_pct"],0,100)) return false;
        out.led_source = root["source"]; out.led_effect = root["effect"];
        out.effect_period = root["period"]; out.quiet_pct = root["quiet_pct"];
      } else if (out.custom_palette) {
        if (!root["rgb"].is<uint32_t>() || root["rgb"].as<uint32_t>() > 0xffffff ||
            !root["enabled"].is<bool>()) return false;
        out.color = root["rgb"].as<uint32_t>();
        out.enabled = root["enabled"].as<bool>();
      } else if (out.custom_layout) {
        if (!root["name"].is<const char *>() || !root["widgets"].is<const char *>() ||
            !integer(root["layout"], 0, 5) || !integer(root["before"], 0, PAGE_COUNT - 1) ||
            !root["visible"].is<bool>() || !root["rotate"].is<bool>() || !root["home"].is<bool>() ||
            !widget_page(root["name"].as<std::string_view>(), root["layout"].as<int>(),
                         root["widgets"].as<std::string_view>(), root["before"].as<int>(),
                         root["visible"].as<bool>(), root["rotate"].as<bool>(), root["home"].as<bool>(), out.widget))
          return false;
      } else if (out.custom_clock) {
        if (!integer(root["footer"], 0, 8) || !root["show_time"].is<bool>()) return false;
        out.duration = root["footer"].as<int>();
        out.enabled = root["show_time"].as<bool>();
      } else {
        if (!root["pinned"].is<bool>() || !(integer(root["seconds"], 0, 0) || integer(root["seconds"], 15, 300)))
          return false;
        out.duration = root["seconds"].as<int>();
        out.enabled = root["pinned"].as<bool>();
      }
      out.boot_id = root["boot"].as<uint32_t>();
      out.base_revision = root["revision"].as<uint32_t>();
    }
  } else if (op == "rotation" && root["on"].is<bool>() && integer(root["seconds"], 15, 300) &&
      (root.size() == 7 || (root.size() == 8 && root["smart"].is<bool>()))) {
    out.op = Operation::ROTATION;
    out.enabled = root["on"].as<bool>();
    out.value = root["seconds"].as<int>();
    out.smart_specified = root.size() == 8;
    out.settings.smart_rotation = root["smart"].as<bool>();
  } else if (op == "protection" && (root.size() == 7 || root.size() == 9) &&
      ((integer(root["shift"], 10, 60)) || (root["shift"].is<int>() && root["shift"].as<int>() == 120)) &&
      integer(root["dim"], 10, 60)) {
    if (root.size() == 9) {
      if (!root["shift_on"].is<bool>() || !integer(root["shift_dist"], 1, 2)) return false;
      out.has_shift_cfg = true;
      out.settings.appearance.shift_enabled = root["shift_on"].as<bool>();
      out.settings.appearance.shift_distance_px = root["shift_dist"].as<uint8_t>();
    }
    out.op = Operation::PROTECTION;
    out.settings.shift_interval_s = root["shift"].as<int>();
    out.settings.dim_ratio_pct = root["dim"].as<int>();
  } else if (op == "test_pattern" && root.size() == 6) {
    const auto pat = root["pattern"].as<std::string_view>();
    if (pat != "off" && pat != "grayscale") return false;
    out.op = Operation::TEST_PATTERN;
    out.title = std::string(pat);
  } else if ((op == "pages" || op == "smart_pages") &&
      root.size() == (op == "pages" ? 10 : 11) + (root["p_mode"].isNull() ? 0 : 1) &&
      integer(root["return_minutes"], 0, 15)) {
    const auto order = root["order"].as<std::string_view>();
    out.legacy_layout = order.size() != PAGE_COUNT;
    if (!root["p_mode"].isNull()) {
      if (out.legacy_layout || !integer(root["p_mode"], 0, 4)) return false;
      out.productivity_mode = root["p_mode"].as<int>();
    }
    if (order.size() == PAGE_COUNT || order.size() == V5_PAGE_COUNT) {
      const auto max_mask = out.legacy_layout ? ALL_PAGES_V5 : ALL_PAGES;
      if (!integer(root["visible"], 1, max_mask) || !integer(root["rotate"], 0, max_mask) ||
          !integer(root["home"], 0, order.size() - 1) ||
          order.find_first_not_of(PAGE_ALPHABET.substr(0, order.size())) != std::string_view::npos) return false;
      for (size_t i = 0; i < order.size(); ++i) out.settings.order[i] = static_cast<uint8_t>(PAGE_ALPHABET.find(order[i]));
      if (out.legacy_layout && !migrate_v5_order(out.settings.order)) return false;
    } else if (order.size() == V4_PAGE_COUNT) {
      constexpr std::string_view hex14 = "0123456789abcd";
      if (!integer(root["visible"], 1, ALL_PAGES_V4) || !integer(root["rotate"], 0, ALL_PAGES_V4) ||
          !integer(root["home"], 0, V4_PAGE_COUNT - 1) ||
          order.find_first_not_of(hex14) != std::string_view::npos) return false;
      std::array<uint8_t, V4_PAGE_COUNT> v4_order{};
      for (size_t i = 0; i < V4_PAGE_COUNT; ++i) v4_order[i] = static_cast<uint8_t>(hex14.find(order[i]));
      if (v4_order.back() != INFO_PAGE) return false;
      out.settings.order = migrate_v4_order(v4_order);
      out.settings.intel_modes = {0, 0, 0};
    } else if (order.size() == LEGACY_PAGE_COUNT) {
      if (!integer(root["visible"], 1, ALL_PAGES_V2) || !integer(root["rotate"], 0, ALL_PAGES_V2) ||
          !integer(root["home"], 0, LEGACY_PAGE_COUNT - 1) ||
          order.find_first_not_of("0123456789") != std::string_view::npos) return false;
      std::array<uint8_t, LEGACY_PAGE_COUNT> legacy{};
      for (size_t i = 0; i < LEGACY_PAGE_COUNT; ++i) legacy[i] = static_cast<uint8_t>(order[i] - '0');
      if (legacy.back() != INFO_PAGE) return false;
      out.settings.order = migrate_legacy_order(legacy);
      out.settings.intel_modes = {0, 0, 0};
    } else {
      return false;
    }
    out.settings.page_mask = static_cast<uint32_t>(root["visible"].as<int>());
    out.settings.rotation_mask = static_cast<uint32_t>(root["rotate"].as<int>());
    out.settings.home_page = root["home"].as<int>();
    out.settings.home_return_min = root["return_minutes"].as<int>();
    if (out.productivity_mode >= 0) out.settings.productivity_mode = out.productivity_mode;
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
  } else if (op == "read_appearance" && root.size() == 5) {
    out.op = Operation::READ_APPEARANCE;
  } else if (op == "appearance" && (root.size() == 16 || root.size() == 17) &&
      integer(root["profile"], 0, PROFILE_COUNT - 1) &&
      integer(root["clock_font"], 0, FONT_FAMILY_COUNT - 1) &&
      integer(root["sensor_font"], 0, FONT_FAMILY_COUNT - 1) &&
      integer(root["body_font"], 0, FONT_FAMILY_COUNT - 1) &&
      integer(root["diag_font"], 0, FONT_FAMILY_COUNT - 1) &&
      integer(root["text_size"], 0, TEXT_SIZE_COUNT - 1) &&
      integer(root["num_weight"], 0, 1) &&
      integer(root["num_style"], 0, 1) &&
      integer(root["indicator"], 0, IND_MODE_COUNT - 1) &&
      integer(root["icon_style"], 0, 1)) {
    AppearanceSettings app{};
    app.profile = root["profile"].as<uint8_t>();
    app.clock_font = root["clock_font"].as<uint8_t>();
    app.sensor_font = root["sensor_font"].as<uint8_t>();
    app.body_font = root["body_font"].as<uint8_t>();
    app.diag_font = root["diag_font"].as<uint8_t>();
    app.text_size = root["text_size"].as<uint8_t>();
    app.num_weight = root["num_weight"].as<uint8_t>();
    app.num_style = root["num_style"].as<uint8_t>();
    app.indicator_mode = root["indicator"].as<uint8_t>();
    app.icon_style = root["icon_style"].as<uint8_t>();
    if (root.size() == 17) {
      if (!integer(root["render_mode"], 0, RENDER_MODE_COUNT - 1)) return false;
      app.render_mode = root["render_mode"].as<uint8_t>();
    }
    if (!parse_overrides_str(root["overrides"].as<std::string_view>(), app.page_overrides) ||
        !valid_appearance_settings(app))
      return false;
    out.settings.appearance = app;
    out.op = Operation::APPEARANCE;
  } else if (op == "settings" && (root.size() == 19 || root.size() == 21 || root.size() == 27) &&
      integer(root["protect_mode"], 0, 2) && integer(root["dim_after"], 0, 30) &&
      integer(root["sleep_after"], 0, 60) && root["touch_wake"].is<bool>() &&
      integer(root["night_start"], 0, 23) && integer(root["night_end"], 0, 23) &&
      integer(root["pm25_thresh"], 15, 50) && integer(root["co2_thresh"], 800, 1400) &&
      root["notify_on"].is<bool>() && root["notify_adv"].is<bool>() &&
      root["notify_wake"].is<bool>() && root["notify_quiet"].is<bool>() &&
      root["notify_led"].is<bool>() && integer(root["notify_ttl"], 5, 120)) {
    if (root.size() >= 21) {
      if (!integer(root["night_start_m"], 0, 59) || !integer(root["night_end_m"], 0, 59)) return false;
      out.night_has_min = true;
      out.night_start_m = root["night_start_m"].as<uint8_t>();
      out.night_end_m = root["night_end_m"].as<uint8_t>();
    }
    if (root.size() == 27) {
      if (!root["pred_on"].is<bool>() || !root["pred_h"].is<int>() ||
          !root["n_pred"].is<bool>() || !root["n_vent"].is<bool>() ||
          !root["n_act"].is<bool>() || !root["vent_on"].is<bool>())
        return false;
      const int ph = root["pred_h"].as<int>();
      if (ph != 5 && ph != 15 && ph != 30) return false;
      out.has_intel_prefs = true;
      out.pred_on = root["pred_on"].as<bool>();
      out.pred_h = static_cast<uint8_t>(ph);
      out.n_pred = root["n_pred"].as<bool>();
      out.n_vent = root["n_vent"].as<bool>();
      out.n_act = root["n_act"].as<bool>();
      out.vent_on = root["vent_on"].as<bool>();
    }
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
  } else if (op == "oled_timers" && root.size() == 9 && integer(root["protect_mode"], 0, 2) &&
      integer(root["dim_after"], 0, 30) && integer(root["sleep_after"], 0, 60) && root["touch_wake"].is<bool>()) {
    out.op = Operation::OLED_TIMERS;
    out.protect_mode = root["protect_mode"].as<uint8_t>();
    out.dim_after = root["dim_after"].as<uint8_t>();
    out.sleep_after = root["sleep_after"].as<uint8_t>();
    out.touch_wake = root["touch_wake"].as<bool>();
  } else if (op == "lighting" && (root.size() == 10 ||
      (root.size() == 11 && integer(root["regional"], 0, REGIONAL_LINK_MASK))) && integer(root["mode"], 0, 2) &&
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
    if (root.size() == 11) out.regional_links = root["regional"].as<int8_t>();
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
  } else if (op == "restore_dismissed" && root.size() == 5) {
    out.op = Operation::RESTORE_DISMISSED;
  } else if (op == "snooze" && root.size() == 5) {
    out.op = Operation::SNOOZE;
  } else if (op == "notify") {
    const bool has_persistent = root.containsKey("persistent");
    const bool has_led = root.containsKey("led");
    const size_t expected_fields = 10u + (has_persistent ? 1u : 0u) + (has_led ? 1u : 0u);
    if (root.size() != expected_fields || !root["wake"].is<bool>() || !root["urgent"].is<bool>() ||
        (has_persistent && !root["persistent"].is<bool>()) ||
        (has_led && !root["led"].is<bool>()))
      return false;
    const bool persistent = has_persistent && root["persistent"].as<bool>();
    const bool led = !has_led || root["led"].as<bool>();
    if (persistent ? !integer(root["duration"], 0, 0) : !integer(root["duration"], 5, 120))
      return false;
    if (!text(root["title"], 48, true, out.title) || !text(root["body"], 180, false, out.body) ||
        out.body.find_first_not_of(' ') == std::string::npos)
      return false;
    const int duration = root["duration"].as<int>();
    const bool wake = root["wake"].as<bool>();
    const bool urgent = root["urgent"].as<bool>();
    if (measureJson(root) > MAX_PAYLOAD ||
        notify_control_wire_bytes(out.id, out.title, out.body, ts, ttl, duration, wake, urgent,
                                  has_persistent, persistent, has_led, led) > MAX_PAYLOAD)
      return false;
    out.op = Operation::NOTIFY;
    out.duration = duration;
    out.enabled = wake;
    out.urgent = urgent;
    out.persistent = persistent;
    out.led = led;
  } else if (op == "notify_ack" && root.size() == 7 && text(root["target"], 32, true, out.target)) {
    if (!out.target.empty() &&
        (out.target.size() != 32 || out.target.find_first_not_of("0123456789abcdef") != std::string::npos))
      return false;
    const auto action = root["action"].as<std::string_view>();
    if (action != "dismiss" && action != "snooze") return false;
    out.op = Operation::NOTIFY_ACK;
    out.enabled = (action == "snooze");  // true = snooze, false = dismiss
  } else {
    return false;
  }
  return true;
}

inline void apply_preferences(const Control &command, esphome::cgdn1_display::PageSettings &p) {
  using esphome::cgdn1_display::PRODUCTIVITY_MASK;
  const auto &q = command.settings;
  switch (command.op) {
    case Operation::PAGES:
    case Operation::SMART_PAGES:
    case Operation::RESET_PAGES:
      p.order = q.order;
      p.page_mask = q.page_mask | (command.legacy_layout ? (p.page_mask & PRODUCTIVITY_MASK) : 0u);
      p.rotation_mask = q.rotation_mask | (command.legacy_layout ? (p.rotation_mask & PRODUCTIVITY_MASK) : 0u);
      p.home_page = q.home_page;
      p.home_return_min = q.home_return_min;
      if (command.productivity_mode >= 0 || command.op == Operation::RESET_PAGES) p.productivity_mode = q.productivity_mode;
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
    p.intel_modes = command.settings.intel_modes;
    p.follow_pm25 = command.settings.follow_pm25;
    p.follow_co2 = command.settings.follow_co2;
    if (command.op == Operation::RESET_PAGES) {
      p.pred_enabled = command.settings.pred_enabled;
      p.pred_horizon_idx = command.settings.pred_horizon_idx;
      p.notify_pred = command.settings.notify_pred;
      p.notify_vent = command.settings.notify_vent;
      p.notify_action = command.settings.notify_action;
      p.vent_guidance = command.settings.vent_guidance;
    }
  }
  if (command.op == Operation::SETTINGS && command.has_intel_prefs) {
    p.pred_enabled = command.pred_on;
    p.pred_horizon_idx = command.pred_h == 5 ? 0 : (command.pred_h == 30 ? 2 : 1);
    p.notify_pred = command.n_pred;
    p.notify_vent = command.n_vent;
    p.notify_action = command.n_act;
    p.vent_guidance = command.vent_on;
  }
  if (command.op == Operation::PROTECTION && command.has_shift_cfg) {
    p.appearance.shift_enabled = command.settings.appearance.shift_enabled;
    p.appearance.shift_distance_px = command.settings.appearance.shift_distance_px;
  }
  if (command.op == Operation::APPEARANCE) {
    const bool keep_shift_en = p.appearance.shift_enabled;
    const uint8_t keep_shift_d = p.appearance.shift_distance_px;
    p.appearance = command.settings.appearance;
    p.appearance.shift_enabled = keep_shift_en;
    p.appearance.shift_distance_px = keep_shift_d;
  }
}

inline RecentIds &control_ids() {
  static RecentIds ids;
  return ids;
}

}  // namespace cgdn1_mqtt
