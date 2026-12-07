#pragma once

#include <ArduinoJson.h>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <string>
#include <string_view>

namespace cgdn1_mqtt {

constexpr size_t MAX_PAYLOAD = 512;
constexpr uint32_t CONTEXT_AGE = 7200;
constexpr uint32_t CALENDAR_AGE = 10800;  // 3 hours
constexpr uint32_t MIN_EPOCH = 1704067200;  // Reject unsynchronized clocks and uptime values.

inline bool recent(uint32_t ts, uint32_t now, uint32_t max_age) {
  return ts >= MIN_EPOCH && now >= ts && now - ts < max_age;
}

// Verify the flat wire grammar before ArduinoJson normalizes permissive syntax,
// including repeated keys. Values are still type-checked after decoding.
inline size_t wire_fields(std::string_view json) {
  constexpr std::string_view space = " \t\r\n";
  auto skip_space = [&]() {
    const auto start = json.find_first_not_of(space);
    json.remove_prefix(start == std::string_view::npos ? json.size() : start);
  };
  auto take = [&](char ch) {
    if (json.empty() || json.front() != ch) return false;
    json.remove_prefix(1);
    return true;
  };
  auto quoted = [&](bool key) {
    if (!take('"')) return false;
    while (!json.empty()) {
      const char ch = json.front();
      json.remove_prefix(1);
      if (ch == '"') return true;
      if (static_cast<unsigned char>(ch) < 0x20) return false;
      if (key && !((ch >= 'a' && ch <= 'z') || (ch >= '0' && ch <= '9') || ch == '_'))
        return false;
      if (ch == '\\') {
        if (json.empty()) return false;
        const char escape = json.front();
        if (std::string_view{"\"\\/bfnrtu"}.find(escape) == std::string_view::npos) return false;
        json.remove_prefix(1);
        if (escape == 'u') {
          if (json.size() < 4 || json.substr(0, 4).find_first_not_of("0123456789abcdefABCDEF") != std::string_view::npos)
            return false;
          json.remove_prefix(4);
        }
      }
    }
    return false;
  };
  auto digits = [&]() {
    const auto end = json.find_first_not_of("0123456789");
    if (end == 0 || json.empty()) return false;
    json.remove_prefix(end == std::string_view::npos ? json.size() : end);
    return true;
  };
  auto numeric = [&]() {
    take('-');
    if (!take('0') && !digits()) return false;
    if (take('.') && !digits()) return false;
    if (take('e') || take('E')) {
      if (!take('+')) take('-');
      if (!digits()) return false;
    }
    return true;
  };
  skip_space();
  if (!take('{')) return 0;
  size_t count = 0;
  do {
    skip_space();
    if (!quoted(true)) return 0;
    skip_space();
    if (!take(':')) return 0;
    skip_space();
    if (json.empty()) return 0;
    if (json.front() == '"') {
      if (!quoted(false)) return 0;
    } else if (json.substr(0, 4) == "true" || json.substr(0, 4) == "null") {
      json.remove_prefix(4);
    } else if (json.substr(0, 5) == "false") {
      json.remove_prefix(5);
    } else if (!numeric()) {
      return 0;
    }
    ++count;
    skip_space();
  } while (take(','));
  if (!take('}')) return 0;
  skip_space();
  return json.empty() ? count : 0;
}

inline JsonObjectConst object(std::string_view payload, JsonDocument &doc) {
  if (payload.empty() || payload.size() > MAX_PAYLOAD ||
      payload.find('\0') != std::string_view::npos) return {};
  const size_t fields = wire_fields(payload);
  if (fields == 0 || deserializeJson(doc, payload.data(), payload.size(), DeserializationOption::NestingLimit(1))) return {};
  const auto root = doc.as<JsonObjectConst>();
  if (root.size() != fields) return {};
  if (!root["v"].is<unsigned>() || root["v"].as<unsigned>() != 1 ||
      !root["ts"].is<uint32_t>() || root["ts"].as<uint32_t>() < MIN_EPOCH) return {};
  return root;
}

inline bool number(JsonVariantConst value, float low, float high) {
  if (!value.is<float>()) return false;
  const float n = value.as<float>();
  return std::isfinite(n) && n >= low && n <= high;
}

// Return a bounded UTF-8 string without C0/C1 controls or malformed scalars.
inline bool text(JsonVariantConst value, size_t limit, bool empty_ok, std::string &out) {
  if (!value.is<JsonString>()) return false;
  const auto s = value.as<JsonString>();
  if (s.size() > limit || (!empty_ok && s.size() == 0)) return false;
  for (size_t i = 0; i < s.size();) {
    const uint8_t first = s.c_str()[i++];
    if (first < 0x20 || first == 0x7f) return false;
    if (first < 0x80) continue;
    const unsigned extra = first >= 0xf0 ? 3 : first >= 0xe0 ? 2 : 1;
    if (first < 0xc2 || first > 0xf4 || i + extra > s.size()) return false;
    uint32_t scalar = first & (0x7f >> (extra + 1));
    for (unsigned n = 0; n < extra; ++n) {
      const uint8_t next = s.c_str()[i++];
      if ((next & 0xc0) != 0x80) return false;
      scalar = (scalar << 6) | (next & 0x3f);
    }
    if (scalar < (extra == 1 ? 0xa0u : extra == 2 ? 0x800u : 0x10000u) ||
        scalar > 0x10ffff || (scalar >= 0xd800 && scalar <= 0xdfff)) return false;
  }
  out.assign(s.c_str(), s.size());
  return true;
}

struct Weather { uint32_t ts{0}; float temp{NAN}; uint8_t wmo{255}; };
struct Air { uint32_t ts{0}; float pm25{NAN}; uint16_t us_aqi{0}; };

enum class InfraErr : uint8_t { NONE = 0, UNAVAILABLE = 1, AUTH_FAILED = 2, PARTIAL = 3, OTHER = 4 };
enum class NasPower : uint8_t { UNKNOWN = 0, ACTIVE = 1, STANDBY = 2, UNAVAILABLE = 3 };
enum class NasSmart : uint8_t { UNKNOWN = 0, PASSED = 1, FAILED = 2, UNAVAILABLE = 3 };
enum class BackupState : uint8_t { UNKNOWN = 0, COMPLETED = 1, FAILED = 2, RUNNING = 3, OVERDUE = 4 };
enum class LinkState : uint8_t { UNKNOWN = 0, OK = 1, DOWN = 2, MAINT = 3 };
enum class TailscaleState : uint8_t { UNKNOWN = 0, RUNNING = 1, STOPPED = 2, NEEDS_LOGIN = 3, UNAVAILABLE = 4 };
enum class TxFailErr : uint8_t { NONE = 0, LOCAL = 1, TRACKER = 2 };

struct InfraTransmission {
  uint32_t ts{0};
  bool avail{false};
  uint16_t active{0}, queued{0}, failed{0}, failed_ack{0};
  uint32_t fid{0};  // identity of the failed set (changes when a different task fails); 0 = not provided
  uint32_t down_bps{0}, up_bps{0};
  int8_t progress{-1};
  InfraErr err{InfraErr::UNAVAILABLE};
  TxFailErr fail_err{TxFailErr::NONE};
  std::array<char, 49> fail_name{};
};

struct InfraNas {
  uint32_t ts{0}, last_smart_ts{0}, last_cap_ts{0};
  bool mounted{false}, disk_ok{false};
  NasPower power{NasPower::UNKNOWN};
  NasSmart smart{NasSmart::UNKNOWN};
  int8_t used_pct{-1};
  int32_t avail_gb{-1}, total_gb{-1};
};

struct InfraBackup {
  uint32_t ts{0}, last_attempt_ts{0}, last_success_ts{0}, next_ts{0};
  int32_t duration_s{-1};
  BackupState state{BackupState::UNKNOWN};
  int8_t r_ok{-1}, r_total{-1};
  std::array<char, 48> routers{};
};

struct InfraNetwork {
  uint32_t ts{0}, ttl{180}, up_s{0};
  LinkState gw{LinkState::UNKNOWN}, inet{LinkState::UNKNOWN}, dns{LinkState::UNKNOWN};
  TailscaleState ts_state{TailscaleState::UNKNOWN};
  bool ts_online{false}, mqtt_ok{false}, maint{false}, restarted{false};
  float load{NAN}, rx_kbs{NAN}, tx_kbs{NAN};
  int8_t ram_pct{-1};
  int16_t ram_mb{-1}, temp_c{-1};
  uint8_t svc_down{0};
  InfraErr err{InfraErr::NONE};
};

struct InfraRouters {
  uint32_t ts{0}, ttl{180};
  uint8_t online{0}, total{0};
  std::array<LinkState, 4> state{};
  std::array<int16_t, 4> ms{-1, -1, -1, -1};
  std::array<uint16_t, 4> fails{};
  bool maint{false};
  InfraErr err{InfraErr::NONE};
};

inline bool exact_str(JsonVariantConst v, const char *expected) {
  return v.is<JsonString>() && std::string_view(v.as<JsonString>().c_str(), v.as<JsonString>().size()) == expected;
}

inline LinkState parse_link_state(JsonVariantConst v) {
  if (!v.is<JsonString>()) return LinkState::UNKNOWN;
  const auto s = std::string_view(v.as<JsonString>().c_str(), v.as<JsonString>().size());
  if (s == "ok") return LinkState::OK;
  if (s == "down") return LinkState::DOWN;
  if (s == "maint") return LinkState::MAINT;
  return LinkState::UNKNOWN;
}

inline bool source(JsonVariantConst value) {
  std::string src;
  if (!text(value, 24, false, src)) return false;
  return src.find_first_not_of("abcdefghijklmnopqrstuvwxyz0123456789-_") == std::string::npos;
}

inline bool wmo_code(unsigned code) {
  switch (code) {
    case 0: case 1: case 2: case 3: case 45: case 48:
    case 51: case 53: case 55: case 56: case 57: case 61: case 63: case 65:
    case 66: case 67: case 71: case 73: case 75: case 77: case 80: case 81:
    case 82: case 85: case 86: case 95: case 96: case 99: return true;
    default: return false;
  }
}

struct ForecastHour {
  int8_t temp{0};
  uint8_t wmo{255};
  uint8_t daylight{0};
  uint8_t rain{255};
};

struct Forecast {
  static constexpr size_t HOURS = 24, SLOT_WIDTH = 9;
  uint32_t ts{0}, base{0}, until{0};
  int8_t high{0}, low{0};
  std::array<ForecastHour, HOURS> hours{};

  int daylight_at(uint32_t epoch) const {
    if (!base || epoch < base) return -1;
    const auto index = (epoch - base) / 3600u;
    return index < hours.size() && hours[index].wmo != 255 ? hours[index].daylight : -1;
  }
};

struct AqiForecast {
  static constexpr size_t HOURS = 24, SLOT_WIDTH = 9;
  uint32_t ts{0}, base{0};
  std::array<int16_t, HOURS> pm25{};
  std::array<int16_t, HOURS> pm10{};
  std::array<int16_t, HOURS> aqi{};
  AqiForecast() { pm25.fill(-1); pm10.fill(-1); aqi.fill(-1); }
};

struct IntelActionMsg {
  uint32_t ts{0}, start_ts{0}, end_ts{0};
  std::string id{}, cmd{}, type{}, origin{};
  float base_co2{NAN}, base_pm25{NAN}, base_pm10{NAN}, base_temp{NAN}, base_rh{NAN};
};

struct CalendarEvent {
  std::array<char, 9> id{};      // 8 lowercase hex chars + NUL
  uint32_t start{0};
  uint32_t end{0};
  bool all_day{false};
  std::array<char, 25> title{};  // <= 24 printable ASCII chars + NUL
};

struct Calendar {
  static constexpr size_t MAX_EVENTS = 5;
  uint32_t ts{0};
  uint8_t count{0};
  std::array<CalendarEvent, MAX_EVENTS> events{};
};

inline bool parse_u32_strict(std::string_view s, uint32_t &out) {
  if (s.empty() || s.size() > 10) return false;
  uint64_t v = 0;
  for (char c : s) {
    if (c < '0' || c > '9') return false;
    v = v * 10 + static_cast<uint64_t>(c - '0');
    if (v > UINT32_MAX) return false;
  }
  out = static_cast<uint32_t>(v);
  return true;
}

inline bool parse_calendar_event(std::string_view raw, CalendarEvent &out) {
  if (raw.empty() || raw.size() > 64) return false;
  std::array<std::string_view, 5> parts{};
  size_t pos = 0;
  for (size_t i = 0; i < 4; ++i) {
    const auto sep = raw.find('|', pos);
    if (sep == std::string_view::npos) return false;
    parts[i] = raw.substr(pos, sep - pos);
    pos = sep + 1;
  }
  if (raw.find('|', pos) != std::string_view::npos) return false;
  parts[4] = raw.substr(pos);

  if (parts[0].size() != 8) return false;
  for (char c : parts[0])
    if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;

  uint32_t start = 0, end = 0;
  if (!parse_u32_strict(parts[1], start) || !parse_u32_strict(parts[2], end) ||
      start < MIN_EPOCH || end <= start) return false;
  if (parts[3] != "0" && parts[3] != "1") return false;
  if (parts[4].empty() || parts[4].size() > 24) return false;
  bool nonblank = false;
  for (unsigned char c : parts[4]) {
    if (c < 0x20 || c > 0x7e) return false;
    if (c != ' ') nonblank = true;
  }
  if (!nonblank) return false;

  out = {};
  std::copy(parts[0].begin(), parts[0].end(), out.id.begin());
  out.start = start;
  out.end = end;
  out.all_day = (parts[3] == "1");
  std::copy(parts[4].begin(), parts[4].end(), out.title.begin());
  return true;
}

inline int forecast_digits(std::string_view text) {
  int value = 0;
  for (const char c : text) {
    if (c < '0' || c > '9') return -1;
    value = value * 10 + (c - '0');
  }
  return value;
}

inline bool aqi_forecast_slot(std::string_view slot, int16_t &pm25, int16_t &pm10, int16_t &aqi) {
  if (slot.size() != AqiForecast::SLOT_WIDTH) return false;
  auto field = [](std::string_view s, int max_v) -> int16_t {
    if (s == "---") return -1;
    const int v = forecast_digits(s);
    return (v < 0 || v > max_v) ? -2 : static_cast<int16_t>(v);
  };
  pm25 = field(slot.substr(0, 3), 999);
  pm10 = field(slot.substr(3, 3), 999);
  aqi = field(slot.substr(6, 3), 500);
  return pm25 != -2 && pm10 != -2 && aqi != -2;
}

inline bool forecast_hour(std::string_view slot, ForecastHour &out) {
  if (slot.size() != Forecast::SLOT_WIDTH) return false;
  if (slot == "---------") return true;
  const int temp = forecast_digits(slot.substr(0, 3));
  const int wmo = forecast_digits(slot.substr(3, 2));
  const int day = forecast_digits(slot.substr(5, 1));
  const auto probability = slot.substr(6, 3);
  const int rain = probability == "---" ? 255 : forecast_digits(probability);
  if (temp < 0 || temp > 100 || !wmo_code(wmo) || day < 0 || day > 1 ||
      (probability != "---" && (rain < 0 || rain > 100))) return false;
  out = {static_cast<int8_t>(temp - 40), static_cast<uint8_t>(wmo),
         static_cast<uint8_t>(day), static_cast<uint8_t>(rain)};
  return true;
}

class Context {
 public:
  bool accept_weather(JsonObjectConst root, uint32_t now) {
    const uint32_t ts = root["ts"].as<uint32_t>();
    if (root.size() != 6 || !number(root["temp_c"], -40, 60) || !number(root["rh"], 0, 100) ||
        !root["wmo"].is<unsigned>() || !wmo_code(root["wmo"].as<unsigned>()) || !source(root["src"]) ||
        !can_update(this->weather_.ts, ts, now)) return false;
    this->weather_ = {ts, root["temp_c"].as<float>(), root["wmo"].as<uint8_t>()};
    return true;
  }

  bool accept_air(JsonObjectConst root, uint32_t now) {
    const uint32_t ts = root["ts"].as<uint32_t>();
    if (root.size() != 6 || !number(root["pm25"], 0, 1000) || !number(root["pm10"], 0, 1000) ||
        !root["us_aqi"].is<unsigned>() || root["us_aqi"].as<unsigned>() > 500 || !source(root["src"]) ||
        !can_update(this->air_.ts, ts, now)) return false;
    this->air_ = {ts, root["pm25"].as<float>(), root["us_aqi"].as<uint16_t>()};
    return true;
  }

  bool accept_forecast(JsonObjectConst root, uint32_t now) {
    Forecast next;
    next.ts = root["ts"].as<uint32_t>();
    if (root.size() != 8 || !source(root["src"]) || !root["base"].is<uint32_t>() ||
        !root.containsKey("until") || !root.containsKey("hi") || !root.containsKey("lo") ||
        !can_update(this->forecast_.ts, next.ts, now)) return false;
    next.base = root["base"].as<uint32_t>();
    if (next.base <= next.ts || next.base - next.ts > 10800 || next.base > UINT32_MAX - 86400)
      return false;
    if (!root["until"].isNull() || !root["hi"].isNull() || !root["lo"].isNull()) {
      if (!root["until"].is<uint32_t>() || !root["hi"].is<int>() || !root["lo"].is<int>()) return false;
      next.until = root["until"].as<uint32_t>();
      const int high = root["hi"].as<int>(), low = root["lo"].as<int>();
      if (next.until <= next.ts || next.until - next.ts > 90000 || low < -40 || high > 60 || low > high)
        return false;
      next.high = high;
      next.low = low;
    }
    const auto raw = root["hourly"].as<JsonString>();
    if (raw.size() != Forecast::HOURS * Forecast::SLOT_WIDTH) return false;
    const std::string_view slots(raw.c_str(), raw.size());
    bool present = false;
    for (size_t i = 0; i < next.hours.size(); ++i) {
      if (!forecast_hour(slots.substr(i * Forecast::SLOT_WIDTH, Forecast::SLOT_WIDTH), next.hours[i]))
        return false;
      present |= next.hours[i].wmo != 255;
    }
    if (!present) return false;
    this->forecast_ = next;
    return true;
  }

  bool accept_aqi_forecast(JsonObjectConst root, uint32_t now) {
    AqiForecast next;
    next.ts = root["ts"].as<uint32_t>();
    if (root.size() != 5 || !source(root["src"]) || !root["base"].is<uint32_t>() ||
        !can_update(this->aqi_forecast_.ts, next.ts, now)) return false;
    next.base = root["base"].as<uint32_t>();
    if (next.base <= next.ts - 3600 || next.base - next.ts > 10800 || next.base > UINT32_MAX - 86400)
      return false;
    const auto raw = root["hourly"].as<JsonString>();
    if (raw.size() != AqiForecast::HOURS * AqiForecast::SLOT_WIDTH) return false;
    const std::string_view slots(raw.c_str(), raw.size());
    bool present = false;
    for (size_t i = 0; i < AqiForecast::HOURS; ++i) {
      if (!aqi_forecast_slot(slots.substr(i * AqiForecast::SLOT_WIDTH, AqiForecast::SLOT_WIDTH),
                             next.pm25[i], next.pm10[i], next.aqi[i]))
        return false;
      present |= next.pm25[i] >= 0;
    }
    if (!present) return false;
    this->aqi_forecast_ = next;
    return true;
  }

  bool accept_intel_action(JsonObjectConst root, uint32_t now) {
    const uint32_t ts = root["ts"].as<uint32_t>();
    if (root.size() < 7 || root.size() > 12 || !recent(ts, now, CONTEXT_AGE) ||
        (this->action_.ts && ts < this->action_.ts)) return false;
    IntelActionMsg next;
    next.ts = ts;
    if (!text(root["id"], 32, false, next.id) ||
        next.id.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_") != std::string::npos ||
        !text(root["cmd"], 16, false, next.cmd) || !text(root["type"], 24, false, next.type) ||
        !text(root["origin"], 16, false, next.origin) || !root["start_ts"].is<uint32_t>())
      return false;
    if (next.cmd != "start" && next.cmd != "finish" && next.cmd != "cancel" && next.cmd != "sync")
      return false;
    next.start_ts = root["start_ts"].as<uint32_t>();
    if (next.start_ts < MIN_EPOCH || next.start_ts > now + 60) return false;
    if (root["end_ts"].is<uint32_t>()) next.end_ts = root["end_ts"].as<uint32_t>();
    auto opt_num = [&](const char *k, float lo, float hi, float &dst) {
      if (root.containsKey(k) && !root[k].isNull()) {
        if (!number(root[k], lo, hi)) return false;
        dst = root[k].as<float>();
      }
      return true;
    };
    if (!opt_num("base_co2", 250, 40000, next.base_co2) ||
        !opt_num("base_pm25", 0, 1000, next.base_pm25) ||
        !opt_num("base_pm10", 0, 1000, next.base_pm10) ||
        !opt_num("base_temp", -40, 85, next.base_temp) ||
        !opt_num("base_rh", 0, 100, next.base_rh))
      return false;
    this->action_ = next;
    return true;
  }

  bool accept_transmission(JsonObjectConst root, uint32_t now) {
    const uint32_t ts = root["ts"].as<uint32_t>();
    if (!exact_str(root["src"], "transmission") || !root["avail"].is<bool>() ||
        !can_update(this->tx_.ts, ts, now, 180)) return false;
    InfraTransmission next;
    next.ts = ts;
    next.avail = root["avail"].as<bool>();
    if (next.avail) {
      if (!root["active"].is<unsigned>() || !root["queued"].is<unsigned>() || !root["failed"].is<unsigned>() ||
          !root["down_bps"].is<uint32_t>() || !root["up_bps"].is<uint32_t>()) return false;
      next.active = std::min<unsigned>(root["active"].as<unsigned>(), 999u);
      next.queued = std::min<unsigned>(root["queued"].as<unsigned>(), 999u);
      next.failed = std::min<unsigned>(root["failed"].as<unsigned>(), 999u);
      if (root["fid"].is<uint32_t>()) next.fid = root["fid"].as<uint32_t>();
      if (root["fack"].is<unsigned>()) next.failed_ack = std::min<unsigned>(root["fack"].as<unsigned>(), 999u);
      if (next.failed > 0) {
        if (!root["fname"].isNull()) {
          std::string fn;
          if (!text(root["fname"], next.fail_name.size() - 1, false, fn)) return false;
          std::memcpy(next.fail_name.data(), fn.data(), fn.size());
          next.fail_name[fn.size()] = '\0';
        }
        if (!root["ferr"].isNull()) {
          if (exact_str(root["ferr"], "local")) next.fail_err = TxFailErr::LOCAL;
          else if (exact_str(root["ferr"], "tracker")) next.fail_err = TxFailErr::TRACKER;
          else return false;
        }
      } else {
        if (!root["fname"].isNull() || !root["ferr"].isNull()) return false;
        next.fid = 0;
      }
      next.down_bps = root["down_bps"].as<uint32_t>();
      next.up_bps = root["up_bps"].as<uint32_t>();
      if (root["progress"].is<int>()) {
        const int p = root["progress"].as<int>();
        if (p < 0 || p > 100) return false;
        next.progress = static_cast<int8_t>(p);
      }
      next.err = InfraErr::NONE;
    } else {
      std::string err;
      if (text(root["err"], 24, false, err)) {
        next.err = err == "auth_failed" ? InfraErr::AUTH_FAILED
                 : (err == "unavailable" ? InfraErr::UNAVAILABLE : InfraErr::OTHER);
      } else {
        next.err = InfraErr::UNAVAILABLE;
      }
    }
    this->tx_ = next;
    return true;
  }

  bool accept_nas(JsonObjectConst root, uint32_t now) {
    const uint32_t ts = root["ts"].as<uint32_t>();
    if (!exact_str(root["src"], "nas") || !root["mounted"].is<bool>() || !root["disk_ok"].is<bool>() ||
        !can_update(this->nas_.ts, ts, now, 180)) return false;
    InfraNas next;
    next.ts = ts;
    next.mounted = root["mounted"].as<bool>();
    next.disk_ok = root["disk_ok"].as<bool>();
    if (!next.mounted && next.disk_ok) return false;
    if (exact_str(root["power"], "active")) next.power = NasPower::ACTIVE;
    else if (exact_str(root["power"], "standby")) next.power = NasPower::STANDBY;
    else if (exact_str(root["power"], "unavailable")) next.power = NasPower::UNAVAILABLE;
    if (exact_str(root["smart"], "passed")) next.smart = NasSmart::PASSED;
    else if (exact_str(root["smart"], "failed")) next.smart = NasSmart::FAILED;
    else if (exact_str(root["smart"], "unavailable")) next.smart = NasSmart::UNAVAILABLE;
    if (root["used_pct"].is<int>() && root["avail_gb"].is<int>() && root["total_gb"].is<int>()) {
      const int pct = root["used_pct"].as<int>(), av = root["avail_gb"].as<int>(), tot = root["total_gb"].as<int>();
      if (pct < 0 || pct > 100 || av < 0 || tot < 1 || av > tot) return false;
      next.used_pct = static_cast<int8_t>(pct);
      next.avail_gb = av;
      next.total_gb = tot;
    }
    if (root["last_smart_ts"].is<uint32_t>()) next.last_smart_ts = root["last_smart_ts"].as<uint32_t>();
    if (root["last_cap_ts"].is<uint32_t>()) next.last_cap_ts = root["last_cap_ts"].as<uint32_t>();
    this->nas_ = next;
    return true;
  }

  bool accept_backup(JsonObjectConst root, uint32_t now) {
    const uint32_t ts = root["ts"].as<uint32_t>();
    if (!exact_str(root["src"], "backup") || !can_update(this->backup_.ts, ts, now, CONTEXT_AGE)) return false;
    InfraBackup next;
    next.ts = ts;
    if (exact_str(root["state"], "completed")) next.state = BackupState::COMPLETED;
    else if (exact_str(root["state"], "failed")) next.state = BackupState::FAILED;
    else if (exact_str(root["state"], "running")) next.state = BackupState::RUNNING;
    else if (exact_str(root["state"], "overdue")) next.state = BackupState::OVERDUE;
    else if (exact_str(root["state"], "unknown")) next.state = BackupState::UNKNOWN;
    else return false;
    if (root["last_attempt_ts"].is<uint32_t>()) next.last_attempt_ts = root["last_attempt_ts"].as<uint32_t>();
    if (root["last_success_ts"].is<uint32_t>()) next.last_success_ts = root["last_success_ts"].as<uint32_t>();
    if (root["next_ts"].is<uint32_t>()) next.next_ts = root["next_ts"].as<uint32_t>();
    if (root["duration_s"].is<int>()) next.duration_s = root["duration_s"].as<int>();
    if (root["r_ok"].is<int>() && root["r_total"].is<int>()) {
      next.r_ok = static_cast<int8_t>(std::max(0, std::min(16, root["r_ok"].as<int>())));
      next.r_total = static_cast<int8_t>(std::max(0, std::min(16, root["r_total"].as<int>())));
    }
    std::string rstr;
    if (text(root["routers"], 47, false, rstr)) {
      std::snprintf(next.routers.data(), next.routers.size(), "%s", rstr.c_str());
    }
    this->backup_ = next;
    return true;
  }

  bool accept_network(JsonObjectConst root, uint32_t now) {
    const uint32_t ts = root["ts"].as<uint32_t>();
    if (!exact_str(root["src"], "net") || !root["ttl"].is<unsigned>()) return false;
    const uint32_t ttl = std::max<uint32_t>(60u, std::min<uint32_t>(600u, root["ttl"].as<unsigned>()));
    if (!can_update(this->net_.ts, ts, now, ttl)) return false;
    InfraNetwork next;
    next.ts = ts;
    next.ttl = ttl;
    next.gw = parse_link_state(root["gw"]);
    next.inet = parse_link_state(root["inet"]);
    next.dns = parse_link_state(root["dns"]);
    if (exact_str(root["ts_state"], "running")) next.ts_state = TailscaleState::RUNNING;
    else if (exact_str(root["ts_state"], "stopped")) next.ts_state = TailscaleState::STOPPED;
    else if (exact_str(root["ts_state"], "needs_login")) next.ts_state = TailscaleState::NEEDS_LOGIN;
    else if (exact_str(root["ts_state"], "unavailable")) next.ts_state = TailscaleState::UNAVAILABLE;
    next.ts_online = root["ts_online"].as<bool>();
    next.mqtt_ok = exact_str(root["mqtt"], "ok");
    if (root["up_s"].is<uint32_t>()) next.up_s = root["up_s"].as<uint32_t>();
    if (number(root["load"], 0, 256)) next.load = root["load"].as<float>();
    if (root["ram_pct"].is<int>()) next.ram_pct = static_cast<int8_t>(std::max(0, std::min(100, root["ram_pct"].as<int>())));
    if (root["ram_mb"].is<int>()) next.ram_mb = static_cast<int16_t>(std::max(0, std::min(32767, root["ram_mb"].as<int>())));
    if (root["temp_c"].is<int>()) next.temp_c = static_cast<int16_t>(std::max(0, std::min(150, root["temp_c"].as<int>())));
    if (number(root["rx_kbs"], 0, 10000000.0f)) next.rx_kbs = root["rx_kbs"].as<float>();
    if (number(root["tx_kbs"], 0, 10000000.0f)) next.tx_kbs = root["tx_kbs"].as<float>();
    next.maint = root["maint"].as<bool>();
    next.restarted = root["restarted"].as<bool>();
    if (root["svc_down"].is<unsigned>()) next.svc_down = static_cast<uint8_t>(std::min<unsigned>(32u, root["svc_down"].as<unsigned>()));
    if (exact_str(root["err"], "partial")) next.err = InfraErr::PARTIAL;
    else if (exact_str(root["err"], "unavailable")) next.err = InfraErr::UNAVAILABLE;
    this->net_ = next;
    return true;
  }

  bool accept_routers(JsonObjectConst root, uint32_t now) {
    const uint32_t ts = root["ts"].as<uint32_t>();
    if (!exact_str(root["src"], "routers") || !root["ttl"].is<unsigned>() ||
        !root["online"].is<unsigned>() || !root["total"].is<unsigned>()) return false;
    const uint32_t ttl = std::max<uint32_t>(60u, std::min<uint32_t>(600u, root["ttl"].as<unsigned>()));
    if (!can_update(this->routers_.ts, ts, now, ttl)) return false;
    const unsigned total = root["total"].as<unsigned>();
    const unsigned online = root["online"].as<unsigned>();
    if (total < 1 || total > 4 || online > total) return false;
    InfraRouters next;
    next.ts = ts;
    next.ttl = ttl;
    next.total = static_cast<uint8_t>(total);
    next.online = static_cast<uint8_t>(online);
    const char *rk[4] = {"r1", "r2", "r3", "r4"};
    const char *mk[4] = {"r1_ms", "r2_ms", "r3_ms", "r4_ms"};
    const char *fk[4] = {"r1_f", "r2_f", "r3_f", "r4_f"};
    for (size_t i = 0; i < 4; ++i) {
      next.state[i] = parse_link_state(root[rk[i]]);
      if (root[mk[i]].is<int>()) next.ms[i] = static_cast<int16_t>(std::max(0, std::min(10000, root[mk[i]].as<int>())));
      if (root[fk[i]].is<unsigned>()) next.fails[i] = static_cast<uint16_t>(std::min<unsigned>(999u, root[fk[i]].as<unsigned>()));
    }
    next.maint = root["maint"].as<bool>();
    if (exact_str(root["err"], "partial")) next.err = InfraErr::PARTIAL;
    else if (exact_str(root["err"], "unavailable")) next.err = InfraErr::UNAVAILABLE;
    this->routers_ = next;
    return true;
  }

  bool accept_calendar(JsonObjectConst root, uint32_t now) {
    if (!root) return false;
    const uint32_t ts = root["ts"].as<uint32_t>();
    if (!source(root["src"]) || !root["n"].is<unsigned>()) return false;
    const unsigned n = root["n"].as<unsigned>();
    if (n > Calendar::MAX_EVENTS || root.size() != 4 + n ||
        !can_update(this->calendar_.ts, ts, now, CALENDAR_AGE)) return false;

    Calendar next;
    next.ts = ts;
    next.count = static_cast<uint8_t>(n);
    bool has_future = false;
    static constexpr const char *KEYS[Calendar::MAX_EVENTS] = {"e0", "e1", "e2", "e3", "e4"};
    for (unsigned i = 0; i < n; ++i) {
      if (!root[KEYS[i]].is<JsonString>()) return false;
      const auto s = root[KEYS[i]].as<JsonString>();
      if (!parse_calendar_event(std::string_view(s.c_str(), s.size()), next.events[i])) return false;
      if (next.events[i].start > ts + 691200u) return false;  // <= 7d horizon + 1d all-day slack
      if (i > 0 && next.events[i].start < next.events[i - 1].start) return false;
      if (next.events[i].end > ts && (now < MIN_EPOCH || next.events[i].end > now))
        has_future = true;
    }
    if (n > 0 && !has_future) return false;  // Reject past-only payloads.
    this->calendar_ = next;
    return true;
  }

  Weather weather(uint32_t now) const {
    return recent(this->weather_.ts, now, CONTEXT_AGE) ? this->weather_ : Weather{};
  }
  Air air(uint32_t now) const {
    return recent(this->air_.ts, now, CONTEXT_AGE) ? this->air_ : Air{};
  }
  const Forecast *forecast(uint32_t now) const {
    return recent(this->forecast_.ts, now, CONTEXT_AGE) ? &this->forecast_ : nullptr;
  }
  const AqiForecast *aqi_forecast(uint32_t now) const {
    return recent(this->aqi_forecast_.ts, now, CONTEXT_AGE) ? &this->aqi_forecast_ : nullptr;
  }
  const IntelActionMsg *intel_action(uint32_t now) const {
    return recent(this->action_.ts, now, CONTEXT_AGE) ? &this->action_ : nullptr;
  }
  InfraTransmission transmission(uint32_t now) const {
    return recent(this->tx_.ts, now, 180) ? this->tx_ : InfraTransmission{};
  }
  InfraNas nas(uint32_t now) const {
    return recent(this->nas_.ts, now, 180) ? this->nas_ : InfraNas{};
  }
  InfraBackup backup(uint32_t now) const {
    return recent(this->backup_.ts, now, CONTEXT_AGE) ? this->backup_ : InfraBackup{};
  }
  InfraNetwork network(uint32_t now) const {
    return recent(this->net_.ts, now, this->net_.ttl) ? this->net_ : InfraNetwork{};
  }
  InfraRouters routers(uint32_t now) const {
    return recent(this->routers_.ts, now, this->routers_.ttl) ? this->routers_ : InfraRouters{};
  }
  const Calendar *calendar(uint32_t now) const {
    return recent(this->calendar_.ts, now, CALENDAR_AGE) ? &this->calendar_ : nullptr;
  }

 private:
  static bool can_update(uint32_t previous, uint32_t ts, uint32_t now, uint32_t max_age = CONTEXT_AGE) {
    // A retained sample can arrive before SNTP. It remains invisible until time is valid.
    return now < MIN_EPOCH ||
           (recent(ts, now, max_age) && (!recent(previous, now, max_age) || ts > previous));
  }
  Weather weather_{};
  Air air_{};
  Forecast forecast_{};
  AqiForecast aqi_forecast_{};
  IntelActionMsg action_{};
  InfraTransmission tx_{};
  InfraNas nas_{};
  InfraBackup backup_{};
  InfraNetwork net_{};
  InfraRouters routers_{};
  Calendar calendar_{};
};

// Serialized UTF-8 byte length of a JSON string literal (including surrounding quotes).
// Set escape_slash=true when matching OpenWrt ucode/json-c ('/' -> '\/').
inline size_t json_string_wire_bytes(std::string_view s, bool escape_slash = false) {
  size_t n = 2;
  for (unsigned char c : s) {
    if (c == '"' || c == '\\' || (escape_slash && c == '/')) n += 2;
    else if (c < 0x20) n += 6;
    else n += 1;
  }
  return n;
}

inline size_t u32_digits(uint32_t v) {
  size_t n = 1;
  while (v >= 10) {
    v /= 10;
    ++n;
  }
  return n;
}

inline size_t notify_push_wire_bytes(std::string_view id, std::string_view title, std::string_view body,
                                     uint32_t ts, unsigned ttl, bool urgent, bool escape_slash = false) {
  // {"v":1,"ts":<ts>,"id":<id>,"title":<title>,"text":<body>,"ttl":<ttl>,"urgent":<bool>}
  return 6 + 6 + u32_digits(ts) + 6 + json_string_wire_bytes(id, escape_slash) +
         9 + json_string_wire_bytes(title, escape_slash) +
         8 + json_string_wire_bytes(body, escape_slash) +
         7 + u32_digits(ttl) + 10 + (urgent ? 4u : 5u) + 1;
}

inline size_t notify_control_wire_bytes(std::string_view id, std::string_view title, std::string_view body,
                                        uint32_t ts, unsigned ttl, int duration, bool wake, bool urgent,
                                        bool has_persistent = false, bool persistent = false,
                                        bool has_led = false, bool led = true, bool escape_slash = false) {
  // {"v":1,"ts":<ts>,"ttl":<ttl>,"id":<id>,"op":"notify","title":<title>,"body":<body>,
  //  "duration":<dur>,"wake":<bool>,"urgent":<bool>[,"persistent":<bool>][,"led":<bool>]}
  size_t n = 6 + 6 + u32_digits(ts) + 7 + u32_digits(ttl) +
             6 + json_string_wire_bytes(id, escape_slash) + 14 +
             9 + json_string_wire_bytes(title, escape_slash) +
             8 + json_string_wire_bytes(body, escape_slash) +
             12 + u32_digits(static_cast<uint32_t>(duration < 0 ? 0 : duration)) +
             8 + (wake ? 4u : 5u) + 10 + (urgent ? 4u : 5u) + 1;
  if (has_persistent) n += 14 + (persistent ? 4u : 5u);
  if (has_led) n += 7 + (led ? 4u : 5u);
  return n;
}

struct Notification {
  std::string id, title, body;
  uint32_t expires{0};
  bool urgent{false};
};

inline bool notification(JsonObjectConst root, uint32_t now, Notification &out) {
  const uint32_t ts = root["ts"].as<uint32_t>();
  if (root.size() != 7 || !root["ttl"].is<unsigned>() || !root["urgent"].is<bool>()) return false;
  const unsigned ttl = root["ttl"].as<unsigned>();
  if (ttl < 5 || ttl > 120 || !recent(ts, now, ttl) || UINT32_MAX - ts < ttl ||
      !text(root["id"], 32, false, out.id) ||
      out.id.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_") != std::string::npos ||
      !text(root["title"], 48, true, out.title) || !text(root["text"], 180, false, out.body) ||
      out.body.find_first_not_of(' ') == std::string::npos) return false;
  const bool urgent = root["urgent"].as<bool>();
  if (measureJson(root) > MAX_PAYLOAD ||
      notify_push_wire_bytes(out.id, out.title, out.body, ts, ttl, urgent) > MAX_PAYLOAD) return false;
  out.expires = ts + ttl;
  out.urgent = urgent;
  return true;
}

class RecentIds {
 public:
  bool admit(const Notification &note, uint32_t now) {
    return this->admit(note.id, note.expires, now);
  }

  bool admit(const std::string &id, uint32_t expires, uint32_t now) {
    Entry *free = nullptr;
    for (auto &entry : this->entries_) {
      if (entry.expires <= now) {
        if (free == nullptr) free = &entry;
      } else if (entry.id == id) {
        return false;
      }
    }
    if (free == nullptr) return false;  // Do not evict IDs whose messages can still be replayed.
    free->id = id;
    free->expires = expires;
    return true;
  }

 private:
  struct Entry { std::string id; uint32_t expires{0}; };
  std::array<Entry, 16> entries_{};
};

inline Context &context() {
  static Context value;
  return value;
}

inline RecentIds &recent_ids() {
  static RecentIds value;
  return value;
}

}  // namespace cgdn1_mqtt
