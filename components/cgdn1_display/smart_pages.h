#pragma once

#include <string_view>
#include "appearance.h"
#include "conditional_visibility.h"

namespace esphome::cgdn1_display {

enum SensorLayout : uint8_t { SENSOR_CLASSIC, SENSOR_MODERN, SENSOR_DETAILED, SENSOR_MINIMAL };
enum InfraVisibility : uint8_t {
  INFRA_ALWAYS = 0,
  INFRA_ACTIVE = 1,
  INFRA_ATTENTION = 2,
  INFRA_ACTIVE_OR_ATTENTION = 3,
};
enum OutlookVisibility : uint8_t { OUTLOOK_ALWAYS = 0, OUTLOOK_ATTENTION = 1 };
enum VentVisibility : uint8_t { VENT_ALWAYS = 0, VENT_RELEVANT = 1, VENT_OPPORTUNITY = 2 };
enum ActionVisibility : uint8_t { ACTION_ALWAYS = 0, ACTION_ACTIVE = 1, ACTION_ACTIVE_OR_RECENT = 2 };

constexpr size_t SENSOR_PAGES = RH_PAGE - PM1_PAGE + 1;
constexpr uint32_t SHOW_LEASE_MS = 30000;
inline uint32_t sensor_sample_max_age(size_t sensor) {
  return sensor < TEMP_PAGE - PM1_PAGE ? 130000 : 25000;
}

inline bool valid_infra_mode(size_t index, uint8_t mode) {
  if (index >= INFRA_PAGES)
    return false;
  if (index == 0)  // Downloads: Always, Active, Attention, ActiveOrAttention
    return mode <= INFRA_ACTIVE_OR_ATTENTION;
  // NAS, Backups, Network: Always or Attention only
  return mode == INFRA_ALWAYS || mode == INFRA_ATTENTION;
}

inline bool valid_intel_mode(size_t index, uint8_t mode) {
  if (index >= INTEL_PAGES)
    return false;
  if (index == 0)
    return mode <= OUTLOOK_ATTENTION;
  if (index == 1)
    return mode <= VENT_OPPORTUNITY;
  return mode <= ACTION_ACTIVE_OR_RECENT;
}

struct FixedTarget {
  int16_t low{0}, high{0}, hysteresis{0};
  bool operator==(const FixedTarget &other) const {
    return low == other.low && high == other.high && hysteresis == other.hysteresis;
  }
};

// PM and CO2 are whole units. Temperature and humidity are in tenths.
inline bool valid_target(size_t sensor, FixedTarget target) {
  const int lower = sensor == TEMP_PAGE - PM1_PAGE ? -400 : 0;
  const int upper = sensor == TEMP_PAGE - PM1_PAGE ? 850 : sensor == RH_PAGE - PM1_PAGE ? 1000 : 10000;
  return (sensor >= TEMP_PAGE - PM1_PAGE || target.low == 0) &&
         target.low >= lower && target.high <= upper && target.hysteresis > 0 &&
         2 * target.hysteresis < target.high - target.low;
}

struct SmartSettings : PageSettings {
  uint8_t conditional{0};
  std::array<uint8_t, SENSOR_PAGES> layouts{};
  std::array<FixedTarget, SENSOR_PAGES> targets{};
  bool smart_rotation{false};
  bool attention_visit{false};
  bool assistant_conditional{false};
  bool forecast_conditional{false};
  std::array<uint8_t, INFRA_PAGES> infra_modes{
      INFRA_ACTIVE, INFRA_ATTENTION, INFRA_ATTENTION, INFRA_ATTENTION};
  std::array<uint8_t, INTEL_PAGES> intel_modes{
      OUTLOOK_ATTENTION, VENT_RELEVANT, ACTION_ACTIVE_OR_RECENT};
  bool follow_pm25{false};
  uint8_t regional_links{0};
  uint8_t dim_minutes{255}, sleep_minutes{255};  // Unset uses the firmware mode's defaults.
  bool follow_co2{false};
  bool pred_enabled{true};
  uint8_t pred_horizon_idx{1};  // 0=5m, 1=15m, 2=30m
  bool notify_pred{true};
  bool notify_vent{false};
  bool notify_action{true};
  bool vent_guidance{true};
  AppearanceSettings appearance{};
};

enum RegionalLink : uint8_t {
  REGIONAL_PAGE_PM25 = 1u, REGIONAL_PAGE_PM10 = 2u, REGIONAL_ASSISTANT = 4u,
  REGIONAL_LINK_MASK = 7u,
};

inline bool stored_oled_timer(uint8_t minutes, uint8_t maximum) {
  return minutes <= maximum || minutes == 255;
}

inline bool valid_smart_settings(const SmartSettings &p) {
  if (!valid_page_settings(p) || p.conditional >= (1u << SENSOR_PAGES) || p.regional_links > REGIONAL_LINK_MASK ||
      !stored_oled_timer(p.dim_minutes, 30) || !stored_oled_timer(p.sleep_minutes, 60))
    return false;
  for (size_t i = 0; i < SENSOR_PAGES; ++i) {
    const auto target = p.targets[i];
    if (p.layouts[i] > SENSOR_MINIMAL ||
        (((p.conditional & (1u << i)) || !(target == FixedTarget{})) && !valid_target(i, target)))
      return false;
  }
  for (size_t i = 0; i < INFRA_PAGES; ++i) {
    if (!valid_infra_mode(i, p.infra_modes[i]))
      return false;
  }
  for (size_t i = 0; i < INTEL_PAGES; ++i) {
    if (!valid_intel_mode(i, p.intel_modes[i]))
      return false;
  }
  return p.pred_horizon_idx <= 2 && valid_appearance_settings(p.appearance);
}

namespace smart_wire {
constexpr size_t V4_EXTENSION_SIZE = 40;
constexpr size_t V5_EXTENSION_SIZE = 42;
constexpr size_t EXTENSION_SIZE = V5_EXTENSION_SIZE;
constexpr size_t V3_RECORD_SIZE = 3 + sizeof(UiPrefs) + V4_EXTENSION_SIZE + 2;  // 61 B
constexpr size_t V4_BASE_SIZE = 17;                                            // 7B order + 2B vis + 2B rot + 6B packed
constexpr size_t V4_RECORD_SIZE = 3 + V4_BASE_SIZE + V4_EXTENSION_SIZE + 2;    // 62 B
constexpr size_t V5_BASE_SIZE = 23;                                            // 11B order + 3B vis + 3B rot + 6B packed
constexpr size_t V5_RECORD_SIZE = 3 + V5_BASE_SIZE + V5_EXTENSION_SIZE + 2;    // 70 B
constexpr size_t V6_RECORD_SIZE = V5_RECORD_SIZE + APPEARANCE_WIRE_SIZE;       // 80 B
constexpr size_t V7_RECORD_SIZE = V6_RECORD_SIZE + 3;                          // 83 B
constexpr size_t V8_RECORD_SIZE = V7_RECORD_SIZE + 2;                          // 85 B
constexpr size_t RECORD_SIZE = V8_RECORD_SIZE;
constexpr uint8_t VERSION = 3;
constexpr uint8_t V4_VERSION = 4;
constexpr uint8_t V5_VERSION = 5;
constexpr uint8_t V6_VERSION = 6;
constexpr uint8_t V7_VERSION = 7;
constexpr uint8_t V8_VERSION = 8;
using Extension = std::array<uint8_t, EXTENSION_SIZE>;
using Record = std::array<uint8_t, RECORD_SIZE>;

inline void put16(uint8_t *out, uint16_t value) {
  out[0] = value & 255;
  out[1] = value >> 8;
}
inline void put24(uint8_t *out, uint32_t value) {
  out[0] = value & 255;
  out[1] = (value >> 8) & 255;
  out[2] = (value >> 16) & 255;
}
inline uint16_t get16(const uint8_t *in) { return uint16_t(in[0]) | (uint16_t(in[1]) << 8); }
inline uint32_t get24(const uint8_t *in) {
  return uint32_t(in[0]) | (uint32_t(in[1]) << 8) | (uint32_t(in[2]) << 16);
}
inline int16_t signed16(const uint8_t *in) {
  const int32_t value = get16(in);
  return value >= 32768 ? value - 65536 : value;
}
inline uint16_t crc(const uint8_t *bytes, size_t size) {
  uint16_t result = 0xffff;
  for (size_t n = 0; n < size; ++n) {
    result ^= uint16_t(bytes[n]) << 8;
    for (int bit = 0; bit < 8; ++bit)
      result = (result << 1) ^ ((result & 0x8000) ? 0x1021 : 0);
  }
  return result;
}

inline Extension encode_extension(const SmartSettings &p) {
  Extension out{};
  out[0] = (p.conditional & 0x3Fu) | ((p.infra_modes[0] & 3u) << 6);
  out[3] = (p.smart_rotation ? 1u : 0u) | (p.attention_visit ? 2u : 0u) |
           (p.assistant_conditional ? 4u : 0u) | (p.forecast_conditional ? 8u : 0u) |
           ((p.infra_modes[3] & 3u) << 4);
  uint16_t layouts = 0;
  for (size_t i = 0; i < SENSOR_PAGES; ++i) {
    layouts |= uint16_t(p.layouts[i]) << (2 * i);
    auto *target = out.data() + 4 + i * 6;
    put16(target, p.targets[i].low);
    put16(target + 2, p.targets[i].high);
    put16(target + 4, p.targets[i].hysteresis);
  }
  layouts |= uint16_t(p.infra_modes[1] & 3u) << 12;
  layouts |= uint16_t(p.infra_modes[2] & 3u) << 14;
  put16(out.data() + 1, layouts);
  out[40] = (p.intel_modes[0] & 3u) | ((p.intel_modes[1] & 3u) << 2) |
            ((p.intel_modes[2] & 3u) << 4) | (p.follow_pm25 ? 64u : 0u) |
            (p.follow_co2 ? 128u : 0u);
  out[41] = (p.pred_enabled ? 1u : 0u) | ((p.pred_horizon_idx & 3u) << 1) |
            (p.notify_pred ? 8u : 0u) | (p.notify_vent ? 16u : 0u) |
            (p.notify_action ? 32u : 0u) | (p.vent_guidance ? 64u : 0u);
  return out;
}

inline bool decode_extension(const uint8_t *in, SmartSettings &p, bool allow_v4_infra = true,
                             bool allow_v5 = true, size_t ext_len = EXTENSION_SIZE) {
  if (allow_v4_infra) {
    if (in[3] >= 64)
      return false;
  } else {
    if (in[0] >= 64 || in[2] >= 16 || in[3] >= 16)
      return false;
  }
  if (ext_len >= V5_EXTENSION_SIZE && (!allow_v5 || (in[41] & 0x80u) != 0))
    return false;
  auto next = p;
  next.conditional = in[0] & 0x3Fu;
  next.infra_modes[0] = (in[0] >> 6) & 3u;
  next.smart_rotation = (in[3] & 1u) != 0;
  next.attention_visit = (in[3] & 2u) != 0;
  next.assistant_conditional = (in[3] & 4u) != 0;
  next.forecast_conditional = (in[3] & 8u) != 0;
  next.infra_modes[3] = (in[3] >> 4) & 3u;
  const auto layouts = get16(in + 1);
  next.infra_modes[1] = (layouts >> 12) & 3u;
  next.infra_modes[2] = (layouts >> 14) & 3u;
  for (size_t i = 0; i < SENSOR_PAGES; ++i) {
    next.layouts[i] = (layouts >> (2 * i)) & 3u;
    const auto *target = in + 4 + i * 6;
    next.targets[i] = {signed16(target), signed16(target + 2), signed16(target + 4)};
  }
  if (allow_v5 && ext_len >= V5_EXTENSION_SIZE) {
    next.intel_modes[0] = in[40] & 3u;
    next.intel_modes[1] = (in[40] >> 2) & 3u;
    next.intel_modes[2] = (in[40] >> 4) & 3u;
    next.follow_pm25 = (in[40] & 64u) != 0;
    next.follow_co2 = (in[40] & 128u) != 0;
    next.pred_enabled = (in[41] & 1u) != 0;
    next.pred_horizon_idx = (in[41] >> 1) & 3u;
    next.notify_pred = (in[41] & 8u) != 0;
    next.notify_vent = (in[41] & 16u) != 0;
    next.notify_action = (in[41] & 32u) != 0;
    next.vent_guidance = (in[41] & 64u) != 0;
  }
  if (!valid_smart_settings(next))
    return false;
  p = next;
  return true;
}

template <size_t N>
inline std::array<char, 2 * N + 1> to_hex(const std::array<uint8_t, N> &bytes, size_t size = N) {
  constexpr char hex[] = "0123456789abcdef";
  std::array<char, 2 * N + 1> out{};
  for (size_t i = 0; i < size; ++i) {
    out[i * 2] = hex[bytes[i] >> 4];
    out[i * 2 + 1] = hex[bytes[i] & 15];
  }
  return out;
}
inline std::array<char, EXTENSION_SIZE * 2 + 1> extension_hex(const SmartSettings &p) {
  return to_hex(encode_extension(p));
}
template <size_t N>
inline bool from_hex(std::string_view hex, std::array<uint8_t, N> &out) {
  if (hex.size() > 2 * N || hex.size() % 2 != 0)
    return false;
  constexpr std::string_view digits = "0123456789abcdef";
  for (size_t i = 0; i < hex.size() / 2; ++i) {
    const auto hi = digits.find(hex[i * 2]), lo = digits.find(hex[i * 2 + 1]);
    if (hi > 15 || lo > 15)
      return false;
    out[i] = (hi << 4) | lo;
  }
  return true;
}
inline bool parse_extension(std::string_view hex, SmartSettings &p) {
  if (hex.size() != V4_EXTENSION_SIZE * 2 && hex.size() != EXTENSION_SIZE * 2)
    return false;
  Extension bytes{};
  if (!from_hex(hex, bytes))
    return false;
  const bool has_v5 = hex.size() == EXTENSION_SIZE * 2;
  return decode_extension(bytes.data(), p, true, has_v5, has_v5 ? EXTENSION_SIZE : V4_EXTENSION_SIZE);
}

inline void encode_v4_base(const SmartSettings &p, uint8_t *out, const std::array<uint8_t, V4_PAGE_COUNT> &v4_order) {
  std::fill(out, out + V4_BASE_SIZE, uint8_t{0});
  for (size_t i = 0; i < V4_PAGE_COUNT; ++i)
    out[i / 2] |= (v4_order[i] & 0x0Fu) << ((i & 1u) * 4u);
  put16(out + 7, static_cast<uint16_t>(p.page_mask));
  put16(out + 9, static_cast<uint16_t>(p.rotation_mask));
  uint64_t packed = 0;
  unsigned bit = 0;
  auto push = [&](unsigned width, unsigned val) {
    packed |= (uint64_t(val) & ((1ULL << width) - 1ULL)) << bit;
    bit += width;
  };
  push(1, p.clock_24h);
  push(6, p.shift_interval_s == 120 ? 61u : p.shift_interval_s);
  push(6, p.dim_ratio_pct);
  push(4, p.home_page);
  push(4, p.home_return_min);
  push(1, p.auto_rotate);
  push(9, p.rotate_interval_s);
  push(2, p.style);
  push(5, p.clock_fields);
  push(2, p.bottom_row);
  push(2, p.battery_icon);
  for (size_t i = 0; i < 6; ++i)
    out[11 + i] = static_cast<uint8_t>((packed >> (8 * i)) & 0xFFu);
}

inline bool decode_v4_base(const uint8_t *in, SmartSettings &p) {
  SmartSettings next;
  std::array<uint8_t, V4_PAGE_COUNT> v4_order{};
  for (size_t i = 0; i < V4_PAGE_COUNT; ++i)
    v4_order[i] = (in[i / 2] >> ((i & 1u) * 4u)) & 0x0Fu;
  next.order = migrate_v4_order(v4_order);
  next.page_mask = get16(in + 7);
  next.rotation_mask = get16(in + 9);
  uint64_t packed = 0;
  for (size_t i = 0; i < 6; ++i)
    packed |= uint64_t(in[11 + i]) << (8 * i);
  if ((packed >> 42) != 0)
    return false;
  unsigned bit = 0;
  auto pull = [&](unsigned width) -> unsigned {
    const unsigned v = static_cast<unsigned>((packed >> bit) & ((1ULL << width) - 1ULL));
    bit += width;
    return v;
  };
  next.clock_24h = pull(1);
  const unsigned raw_shift = pull(6);
  next.shift_interval_s = (raw_shift == 61u) ? 120u : raw_shift;
  next.dim_ratio_pct = pull(6);
  next.home_page = pull(4);
  next.home_return_min = pull(4);
  next.auto_rotate = pull(1);
  next.rotate_interval_s = pull(9);
  next.style = pull(2);
  next.clock_fields = pull(5);
  next.bottom_row = pull(2);
  next.battery_icon = pull(2);
  next.infra_modes = {INFRA_ALWAYS, INFRA_ALWAYS, INFRA_ALWAYS, INFRA_ALWAYS};
  next.intel_modes = {0, 0, 0};
  if (v4_order.back() != INFO_PAGE || !valid_page_settings(next))
    return false;
  p = next;
  return true;
}

inline void encode_v5_base(const SmartSettings &p, uint8_t *out, bool productivity = false) {
  const size_t order_bytes = productivity ? 12 : 11;
  std::fill(out, out + V5_BASE_SIZE + (productivity ? 1 : 0), uint8_t{0});
  size_t index = 0;
  for (auto page : p.order) {
    if (!productivity && page == PRODUCTIVITY_PAGE) continue;
    const unsigned bit_pos = static_cast<unsigned>(index++ * 5);
    const uint16_t val = static_cast<uint16_t>(page & 0x1Fu) << (bit_pos % 8);
    out[bit_pos / 8] |= static_cast<uint8_t>(val & 0xFFu);
    if (bit_pos / 8 + 1 < order_bytes)
      out[bit_pos / 8 + 1] |= static_cast<uint8_t>((val >> 8) & 0xFFu);
  }
  put24(out + order_bytes, p.page_mask);
  put24(out + order_bytes + 3, p.rotation_mask);
  uint64_t packed = 0;
  unsigned bit = 0;
  auto push = [&](unsigned width, unsigned val) {
    packed |= (uint64_t(val) & ((1ULL << width) - 1ULL)) << bit;
    bit += width;
  };
  push(1, p.clock_24h);
  push(6, p.shift_interval_s == 120 ? 61u : p.shift_interval_s);
  push(6, p.dim_ratio_pct);
  push(5, p.home_page);
  push(4, p.home_return_min);
  push(1, p.auto_rotate);
  push(9, p.rotate_interval_s);
  push(2, p.style);
  push(5, p.clock_fields);
  push(2, p.bottom_row);
  push(2, p.battery_icon);
  for (size_t i = 0; i < 6; ++i)
    out[order_bytes + 6 + i] = static_cast<uint8_t>((packed >> (8 * i)) & 0xFFu);
}

inline bool decode_v5_base(const uint8_t *in, SmartSettings &p, bool productivity = false) {
  const size_t order_bytes = productivity ? 12 : 11;
  if ((in[order_bytes - 1] >> (productivity ? 2 : 5)) != 0)
    return false;
  SmartSettings next;
  for (size_t i = 0; i < (productivity ? PAGE_COUNT : V5_PAGE_COUNT); ++i) {
    const unsigned bit_pos = static_cast<unsigned>(i * 5);
    const uint16_t word = uint16_t(in[bit_pos / 8]) |
                          (bit_pos / 8 + 1 < order_bytes ? uint16_t(in[bit_pos / 8 + 1]) << 8 : 0u);
    next.order[i] = (word >> (bit_pos % 8)) & 0x1Fu;
  }
  if (!productivity && !migrate_v5_order(next.order)) return false;
  next.page_mask = get24(in + order_bytes);
  next.rotation_mask = get24(in + order_bytes + 3);
  if (!productivity && (next.page_mask > ALL_PAGES_V5 || next.rotation_mask > ALL_PAGES_V5))
    return false;
  uint64_t packed = 0;
  for (size_t i = 0; i < 6; ++i)
    packed |= uint64_t(in[order_bytes + 6 + i]) << (8 * i);
  if ((packed >> 43) != 0)
    return false;
  unsigned bit = 0;
  auto pull = [&](unsigned width) -> unsigned {
    const unsigned v = static_cast<unsigned>((packed >> bit) & ((1ULL << width) - 1ULL));
    bit += width;
    return v;
  };
  next.clock_24h = pull(1);
  const unsigned raw_shift = pull(6);
  next.shift_interval_s = (raw_shift == 61u) ? 120u : raw_shift;
  next.dim_ratio_pct = pull(6);
  next.home_page = pull(5);
  next.home_return_min = pull(4);
  next.auto_rotate = pull(1);
  next.rotate_interval_s = pull(9);
  next.style = pull(2);
  next.clock_fields = pull(5);
  next.bottom_row = pull(2);
  next.battery_icon = pull(2);
  if (!valid_page_settings(next))
    return false;
  p = next;
  return true;
}

struct Encoded {
  Record bytes{};
  size_t size{0};
};

inline bool needs_v4_record(const SmartSettings &p) {
  std::array<uint8_t, LEGACY_PAGE_COUNT> legacy_order{};
  if ((p.page_mask & CONDITIONAL_INFRA_MASK) != 0 ||
      (p.rotation_mask & CONDITIONAL_INFRA_MASK) != 0 ||
      p.home_page >= LEGACY_PAGE_COUNT ||
      !is_legacy_migrated_order(p.order, legacy_order))
    return true;
  return p.infra_modes != std::array<uint8_t, INFRA_PAGES>{0, 0, 0, 0};
}

inline bool needs_v5_record(const SmartSettings &p) {
  std::array<uint8_t, V4_PAGE_COUNT> v4_order{};
  if ((p.page_mask & CONDITIONAL_INTEL_MASK) != 0 ||
      (p.rotation_mask & CONDITIONAL_INTEL_MASK) != 0 ||
      p.home_page >= V4_PAGE_COUNT ||
      !is_v4_migrated_order(p.order, v4_order))
    return true;
  if (p.intel_modes != std::array<uint8_t, INTEL_PAGES>{0, 0, 0})
    return true;
  return p.follow_pm25 || p.follow_co2 || !p.pred_enabled || p.pred_horizon_idx != 1 ||
         !p.notify_pred || p.notify_vent || !p.notify_action || !p.vent_guidance;
}

inline bool needs_v6_record(const SmartSettings &p) {
  return !is_default_appearance(p.appearance);
}

inline Encoded encode(const SmartSettings &p) {
  Encoded out;
  if (!valid_smart_settings(p))
    return out;
  const auto extension = encode_extension(p);
  const bool productivity = (p.page_mask & PRODUCTIVITY_MASK) || p.productivity_mode != 3 ||
      p.order[PAGE_COUNT - 2] != PRODUCTIVITY_PAGE || p.appearance.page_overrides[PRODUCTIVITY_PAGE] != 0;
  if (productivity) {
    constexpr size_t base = V5_BASE_SIZE + 1;
    out.bytes[0] = 0x49;
    out.bytes[1] = 0x55;
    out.bytes[2] = V8_VERSION;
    encode_v5_base(p, out.bytes.data() + 3, true);
    std::copy(extension.begin(), extension.end(), out.bytes.begin() + 3 + base);
    encode_appearance(p.appearance, out.bytes.data() + 3 + base + V5_EXTENSION_SIZE);
    out.bytes[V8_RECORD_SIZE - 6] = p.regional_links;
    out.bytes[V8_RECORD_SIZE - 5] = p.dim_minutes;
    out.bytes[V8_RECORD_SIZE - 4] = p.sleep_minutes;
    out.bytes[V8_RECORD_SIZE - 3] = p.productivity_mode;
    put16(out.bytes.data() + V8_RECORD_SIZE - 2, crc(out.bytes.data(), V8_RECORD_SIZE - 2));
    out.size = V8_RECORD_SIZE;
    return out;
  }
  const bool extended = p.regional_links != 0 || p.dim_minutes != 255 || p.sleep_minutes != 255;
  if (needs_v6_record(p) || extended) {
    const size_t size = extended ? V7_RECORD_SIZE : V6_RECORD_SIZE;
    out.bytes[0] = 0x49;
    out.bytes[1] = 0x55;
    out.bytes[2] = extended ? V7_VERSION : V6_VERSION;
    encode_v5_base(p, out.bytes.data() + 3);
    std::copy(extension.begin(), extension.end(), out.bytes.begin() + 3 + V5_BASE_SIZE);
    encode_appearance(p.appearance, out.bytes.data() + 3 + V5_BASE_SIZE + V5_EXTENSION_SIZE);
    if (extended) {
      out.bytes[size - 5] = p.regional_links;
      out.bytes[size - 4] = p.dim_minutes;
      out.bytes[size - 3] = p.sleep_minutes;
    }
    put16(out.bytes.data() + size - 2, crc(out.bytes.data(), size - 2));
    out.size = size;
    return out;
  }
  if (needs_v5_record(p)) {
    out.bytes[0] = 0x49;
    out.bytes[1] = 0x55;
    out.bytes[2] = V5_VERSION;
    encode_v5_base(p, out.bytes.data() + 3);
    std::copy(extension.begin(), extension.end(), out.bytes.begin() + 3 + V5_BASE_SIZE);
    put16(out.bytes.data() + V5_RECORD_SIZE - 2, crc(out.bytes.data(), V5_RECORD_SIZE - 2));
    out.size = V5_RECORD_SIZE;
    return out;
  }
  const auto ext40_end = extension.begin() + V4_EXTENSION_SIZE;
  const bool ext40_empty = std::all_of(extension.begin(), ext40_end, [](uint8_t b) { return b == 0; });
  if (!needs_v4_record(p)) {
    if (ext40_empty) {
      const auto legacy = save_page_settings(p);
      std::memcpy(out.bytes.data(), &legacy, sizeof(legacy));
      out.size = sizeof(legacy);
      return out;
    }
    out.bytes[0] = 0x49;
    out.bytes[1] = 0x55;
    out.bytes[2] = VERSION;
    const auto base = encode_page_settings(p);
    std::memcpy(out.bytes.data() + 3, &base, sizeof(base));
    std::copy(extension.begin(), ext40_end, out.bytes.begin() + 3 + sizeof(base));
    put16(out.bytes.data() + V3_RECORD_SIZE - 2, crc(out.bytes.data(), V3_RECORD_SIZE - 2));
    out.size = V3_RECORD_SIZE;
    return out;
  }
  std::array<uint8_t, V4_PAGE_COUNT> v4_order{};
  is_v4_migrated_order(p.order, v4_order);
  out.bytes[0] = 0x49;
  out.bytes[1] = 0x55;
  out.bytes[2] = V4_VERSION;
  encode_v4_base(p, out.bytes.data() + 3, v4_order);
  std::copy(extension.begin(), ext40_end, out.bytes.begin() + 3 + V4_BASE_SIZE);
  put16(out.bytes.data() + V4_RECORD_SIZE - 2, crc(out.bytes.data(), V4_RECORD_SIZE - 2));
  out.size = V4_RECORD_SIZE;
  return out;
}

inline bool decode(const uint8_t *bytes, size_t size, SmartSettings &settings) {
  if (size == V8_RECORD_SIZE) {
    constexpr size_t base = V5_BASE_SIZE + 1;
    SmartSettings next;
    if (bytes[0] != 0x49 || bytes[1] != 0x55 || bytes[2] != V8_VERSION ||
        get16(bytes + size - 2) != crc(bytes, size - 2) ||
        !decode_v5_base(bytes + 3, next, true) ||
        !decode_extension(bytes + 3 + base, next, true, true, V5_EXTENSION_SIZE) ||
        !decode_appearance(bytes + 3 + base + V5_EXTENSION_SIZE, next.appearance, true)) return false;
    next.regional_links = bytes[size - 6];
    next.dim_minutes = bytes[size - 5];
    next.sleep_minutes = bytes[size - 4];
    next.productivity_mode = bytes[size - 3];
    if (!valid_smart_settings(next)) return false;
    settings = next;
    return true;
  }
  if (size == V6_RECORD_SIZE || size == V7_RECORD_SIZE) {
    const bool extended = size == V7_RECORD_SIZE;
    if (bytes[0] != 0x49 || bytes[1] != 0x55 || bytes[2] != (extended ? V7_VERSION : V6_VERSION) ||
        get16(bytes + size - 2) != crc(bytes, size - 2))
      return false;
    SmartSettings next;
    if (!decode_v5_base(bytes + 3, next) ||
        !decode_extension(bytes + 3 + V5_BASE_SIZE, next, true, true, V5_EXTENSION_SIZE) ||
        !decode_appearance(bytes + 3 + V5_BASE_SIZE + V5_EXTENSION_SIZE, next.appearance))
      return false;
    if (extended) {
      next.regional_links = bytes[size - 5];
      next.dim_minutes = bytes[size - 4];
      next.sleep_minutes = bytes[size - 3];
      if (!valid_smart_settings(next)) return false;
    }
    settings = next;
    return true;
  }
  if (size == V5_RECORD_SIZE) {
    if (bytes[0] != 0x49 || bytes[1] != 0x55 || bytes[2] != V5_VERSION ||
        get16(bytes + size - 2) != crc(bytes, size - 2))
      return false;
    SmartSettings next;
    if (!decode_v5_base(bytes + 3, next) ||
        !decode_extension(bytes + 3 + V5_BASE_SIZE, next, true, true, V5_EXTENSION_SIZE))
      return false;
    settings = next;
    return true;
  }
  if (size == V4_RECORD_SIZE) {
    if (bytes[0] != 0x49 || bytes[1] != 0x55 || bytes[2] != V4_VERSION ||
        get16(bytes + size - 2) != crc(bytes, size - 2))
      return false;
    SmartSettings next;
    if (!decode_v4_base(bytes + 3, next) ||
        !decode_extension(bytes + 3 + V4_BASE_SIZE, next, true, false, V4_EXTENSION_SIZE))
      return false;
    if (next.page_mask == ALL_PAGES_V4 || next.smart_rotation) {
      next.page_mask |= CONDITIONAL_INTEL_MASK;
      next.rotation_mask |= CONDITIONAL_INTEL_MASK;
      next.intel_modes = {OUTLOOK_ATTENTION, VENT_RELEVANT, ACTION_ACTIVE_OR_RECENT};
    }
    settings = next;
    return true;
  }
  const bool smart = size == V3_RECORD_SIZE;
  if (size != sizeof(UiPrefs) && !smart)
    return false;
  if (smart && (bytes[0] != 0x49 || bytes[1] != 0x55 || bytes[2] != VERSION ||
                get16(bytes + size - 2) != crc(bytes, size - 2)))
    return false;
  const auto *base = bytes + (smart ? 3 : 0);
  UiPrefs wire;
  std::memcpy(static_cast<void *>(&wire), base, sizeof(wire));
  SmartSettings next;
  if (!try_decode_page_settings(wire, next))
    return false;
  // Legacy records (V1/V2/V3) keep infrastructure & intelligence pages disabled & modes 0 unless opted in.
  next.infra_modes = {0, 0, 0, 0};
  next.intel_modes = {0, 0, 0};
  if (smart) {
    const auto canonical = encode_page_settings(next);
    if (std::memcmp(base, &canonical, sizeof(canonical)) != 0 ||
        !decode_extension(base + sizeof(wire), next, false, false, V4_EXTENSION_SIZE))
      return false;
  }
  settings = next;
  return true;
}
}  // namespace smart_wire

struct PageSample {
  float value;
  uint32_t timestamp;
};

struct NavigationContext {
  bool advisory{false}, forecast{false}, snoozed{false};
  bool productivity_active{false}, productivity_attention{false}, productivity_hold{false};
  std::array<bool, INFRA_PAGES> infra_known{};
  std::array<bool, INFRA_PAGES> infra_active{};
  std::array<bool, INFRA_PAGES> infra_attention{};
  float advisor_pm25_thresh{25.0f};
  FixedTarget regional_pm25{0, 35, 5}, regional_pm10{0, 50, 10};
  std::array<int16_t, 2> pm25_tiers{55, 115};
  std::array<int16_t, 2> pm10_tiers{120, 250};
  float advisor_co2_thresh{1000.0f};
  uint8_t advisor_sev_tier{0};  // 0=UNKNOWN/GOOD, 1=NOTICE, 2=ADVISORY, 3=ALERT
  std::array<bool, INTEL_PAGES> intel_known{};
  std::array<bool, INTEL_PAGES> intel_active{};
  std::array<bool, INTEL_PAGES> intel_attention{};
  bool intel_opportunity{false};
  bool action_recent{false};

  // Structured event state for dismissal/resurface (never progress, speed, or timestamps).
  // Downloads (frozen when !infra_known[0] || !dl_avail; unavailability never resurfaces):
  bool dl_avail{false};
  uint16_t dl_failed{0}, dl_jobs{0};
  uint32_t dl_fid{0};
  // NAS (frozen when !infra_known[1]; smart and capacity freeze independently when unavailable):
  uint8_t nas_mount_faults{0};  // bit0=!mounted, bit1=!disk_ok
  bool nas_smart_known{false}, nas_smart_failed{false};
  int8_t nas_used_pct{-1};      // < 0 = capacity unavailable (freeze usage tier)
  // Backups (frozen when !infra_known[2] || !bkp_known):
  bool bkp_known{false};        // fresh && state != UNKNOWN
  uint8_t bkp_problem_bits{0};  // bit0=FAILED, bit1=OVERDUE, bits2..5=r1..r4 fail
  // Network (independent domains; ignores `restarted`; new faults require 180 s persistence):
  bool rtr_known{false}, net_known{false};
  uint8_t rtr_down_bits{0};     // bits 0..3 = r1..r4 DOWN
  uint8_t net_fault_bits{0};    // bit0=gw, bit1=inet, bit2=dns, bit3=!mqtt_ok, bit4=ts_stopped, bit5=ts_needs_login
  uint8_t net_svc_down{0};
  bool mqtt_outage{false};      // broker disconnected after initial connection (debounced 180 s in SmartNavigation)
  // Intel:
  uint8_t outlook_bits{0};      // bit per approaching PredMetric
  uint8_t vent_bits{0};         // actionable VentState bits
  uint32_t action_id_hash{0};   // 0 when idle
  uint8_t action_bits{0};       // bit0=active, bit1=WORSENING, bit2=TARGET_REACHED
  // Productivity:
  std::array<uint16_t, 5> prod_start_seq{};  // timers[0..2], stopwatch, focus (0 when Idle/Cancelled)
  uint8_t prod_complete_mask{0};             // bits0..3=Complete, bit4=focus Complete|Waiting
  std::array<uint32_t, 4> prod_active_rem{}; // FNV-1a hashes of Disposition::Active reminders
  // Info:
  bool info_known{false};
  bool info_nvs_low{false}, info_nvs_ok{false};
  bool info_bat_low{false}, info_bat_ok{false};
};

constexpr uint32_t SNOOZE_MS = 300000u;
constexpr uint32_t PERSIST_REARM_MS = 180000u;
constexpr uint32_t EXEMPT_PAGE_MASK = (1u << CLOCK_PAGE) | (1u << ASSISTANT_PAGE) | (1u << FORECAST_PAGE);
constexpr int ADVISOR_EVENT_SLOT = PAGE_COUNT;

/// Pages that are never dismissed or snoozed: the everyday anchors.
constexpr bool page_dismiss_exempt(int page) {
  return page == CLOCK_PAGE || page == ASSISTANT_PAGE || page == FORECAST_PAGE;
}

/// Map a custom widget source char to the built-in event slot it reflects (-1 = passive).
constexpr int widget_source_event_slot(char source) {
  switch (source) {
    case 'c': return PM1_PAGE;
    case 'd': case 'z': case '1': return PM25_PAGE;
    case 'e': return PM10_PAGE;
    case 'f': case 'y': case '0': return CO2_PAGE;
    case 'g': return TEMP_PAGE;
    case 'h': return RH_PAGE;
    case 'i': return ADVISOR_EVENT_SLOT;
    case 'j': return VENTILATION_PAGE;
    case 'k': case 'l': return INFO_PAGE;
    case 'm': case 'n': case 'o': return PRODUCTIVITY_PAGE;
    case 'r': case 's': return DOWNLOADS_PAGE;
    case 't': return NAS_PAGE;
    case 'u': return BACKUP_PAGE;
    case 'v': case 'w': return NETWORK_PAGE;
    default: return -1;
  }
}

/// Resolve a stable destination ring index when the visible page list shrinks, grows, or reorders.
/// Keeps the shown page ID pinned when still present; otherwise walks forward cyclically from
/// `old_index` in `old_layout` to pick the next eligible surviving page before falling back to home.
inline int resolve_stable_destination(const VisiblePages &old_layout, int old_index,
                                      const VisiblePages &new_layout, int requested_page,
                                      int fallback_home_page) {
  if (new_layout.size == 0) return 0;
  if (requested_page >= 0) {
    const int req_idx = new_layout.index_of(requested_page);
    if (req_idx >= 0) return req_idx;
  }
  if (old_index >= 0 && old_index < old_layout.size) {
    const int prior_id = old_layout.ids[old_index];
    const int same_idx = new_layout.index_of(prior_id);
    if (same_idx >= 0) return same_idx;
    for (int step = 1; step < old_layout.size; ++step) {
      const int cand_id = old_layout.ids[(old_index + step) % old_layout.size];
      const int cand_idx = new_layout.index_of(cand_id);
      if (cand_idx >= 0) return cand_idx;
    }
  }
  const int home_idx = new_layout.index_of(fallback_home_page);
  return home_idx >= 0 ? home_idx : 0;
}

class SmartNavigation {
 public:
  // Volatile overrides use stable page IDs, independent of the visible order.
  bool configure_dwell(int page, int seconds, bool pinned) {
    if (page < 0 || page >= PAGE_COUNT + CUSTOM_PAGE_SLOTS || (seconds != 0 && (seconds < 15 || seconds > 300)))
      return false;
    if (dwell_seconds_[page] == seconds && this->pinned(page) == pinned) return true;
    ++custom_revision_;
    dwell_seconds_[page] = static_cast<uint16_t>(seconds);
    if (pinned) pinned_pages_ |= 1u << page;
    else pinned_pages_ &= ~(1u << page);
    return true;
  }
  uint16_t dwell_seconds(int page, uint16_t fallback) const {
    if (page < 0 || page >= PAGE_COUNT + CUSTOM_PAGE_SLOTS || !dwell_seconds_[page]) return fallback;
    return dwell_seconds_[page];
  }
  uint32_t custom_revision() const { return custom_revision_; }
  void note_custom_change() { ++custom_revision_; }
  bool configure_widget_page(int id, const WidgetPage &page) {
    if (id < PAGE_COUNT || id >= PAGE_COUNT + CUSTOM_PAGE_SLOTS) return false;
    auto &slot = widget_pages_[id - PAGE_COUNT];
    if (slot == page) return true;
    if (page.home) for (auto &other : widget_pages_) other.home = false;
    slot = page;
    ++custom_revision_;
    return true;
  }
  const WidgetPage &widget(int id) const { return widget_pages_[id - PAGE_COUNT]; }
  int runtime_home() const {
    const auto pages = runtime_pages();
    for (int i = 0; i < CUSTOM_PAGE_SLOTS; ++i)
      if (widget_pages_[i].home && pages.index_of(PAGE_COUNT + i) >= 0) return PAGE_COUNT + i;
    if (pages.index_of(effective_.home_page) >= 0) return effective_.home_page;
    for (int cand : {int(CLOCK_PAGE), int(ASSISTANT_PAGE), int(FORECAST_PAGE), int(INFO_PAGE)})
      if (pages.index_of(cand) >= 0) return cand;
    return pages.size > 0 ? pages.ids[0] : int(CLOCK_PAGE);
  }
  VisiblePages runtime_pages() const {
    const auto builtins = visible_pages(effective_);
    const uint32_t suppressed = (acked_ | snoozed_) & ~EXEMPT_PAGE_MASK;
    VisiblePages result;
    auto append_custom = [&](int before_page, bool trailing) {
      for (int i = 0; i < CUSTOM_PAGE_SLOTS; ++i) {
        const auto &slot = widget_pages_[i];
        const int id = PAGE_COUNT + i;
        if (!slot.visible) continue;
        if (((suppressed >> id) & 1u) && lease_page_ != id) continue;
        const bool match = trailing ? (builtins.index_of(slot.before) < 0) : (slot.before == before_page);
        if (match && result.index_of(id) < 0) result.ids[result.size++] = id;
      }
    };
    for (int j = 0; j < builtins.size; ++j) {
      const auto page = builtins.ids[j];
      append_custom(page, false);
      if (page == INFO_PAGE) append_custom(page, true);
      result.ids[result.size++] = page;
    }
    append_custom(-1, true);
    if (result.size == 0) result.ids[result.size++] = CLOCK_PAGE;
    return result;
  }
  uint32_t runtime_rotation() const {
    uint32_t mask = effective_.rotation_mask;
    for (int i = 0; i < CUSTOM_PAGE_SLOTS; ++i)
      if (widget_pages_[i].rotate) mask |= 1u << (PAGE_COUNT + i);
    return mask & ~((snoozed_ | acked_) & ~EXEMPT_PAGE_MASK);
  }
  enum class Tap { Dismiss, Context, Snooze, Next, Previous };
  static constexpr Tap default_tap(unsigned position) {
    return position == 0 ? Tap::Dismiss : position == 1 ? Tap::Context : Tap::Snooze;
  }
  bool configure_taps(int left, int centre, int right) {
    if (left < 0 || left > 4 || centre < 0 || centre > 4 || right < 0 || right > 4) return false;
    std::array<Tap, 3> next{Tap(left), Tap(centre), Tap(right)};
    if (next != taps_) { taps_ = next; ++custom_revision_; }
    return true;
  }
  /// Raw configured wire value (0..4) for API/MQTT compatibility.
  Tap tap(unsigned position) const { return taps_.at(position); }
  /// Effective non-navigating tap action: Next/Previous fall back to that position's default.
  Tap effective_tap(unsigned position) const {
    const Tap raw = taps_.at(position);
    return (raw == Tap::Next || raw == Tap::Previous) ? default_tap(position) : raw;
  }
  /// Slider position (0 left, 1 centre, 2 right) effectively mapped to `action`, or -1 if none.
  int position_of(Tap action) const {
    for (unsigned i = 0; i < taps_.size(); ++i)
      if (effective_tap(i) == action) return static_cast<int>(i);
    return -1;
  }
  bool can_suppress(int page) const {
    if (page < 0 || page >= PAGE_COUNT + CUSTOM_PAGE_SLOTS || page_dismiss_exempt(page)) return false;
    const auto pages = runtime_pages();
    int others = 0;
    for (int i = 0; i < pages.size; ++i) {
      const int id = pages.ids[i];
      if (id != page && id != lease_page_) ++others;
    }
    return others > 0;
  }
  bool leave_page(int page, bool snooze, uint32_t now) {
    if (!can_suppress(page)) return false;
    lease_page_ = attention_return_ = -1;
    if (snooze) {
      snoozed_ |= 1u << page;
      snooze_start_[page] = now;
      return true;
    }
    return acknowledge_page(page);
  }
  /// Dismiss: remove the page from swipe, automatic rotation, and attention visits until its
  /// underlying condition escalates or a new actionable event arrives. Exempt pages and the last
  /// remaining navigable page are never dismissed. RAM only.
  bool acknowledge_page(int page) {
    if (!can_suppress(page)) return false;
    if (page == NETWORK_PAGE) {
      // Adopt currently visible unconfirmed network faults so dismissing them won't resurface 180 s later.
      live_net_bits_ |= obs_net_bits_;
      net_rise_pending_ &= ~obs_net_bits_;
      if (obs_net_svc_down_ > live_net_svc_down_) {
        live_net_svc_down_ = obs_net_svc_down_;
        svc_rise_pending_ = false;
      }
    } else if (page == DOWNLOADS_PAGE) {
      dl_fail_dec_pending_ = false;
      dl_jobs_dec_pending_ = false;
    }
    acked_ |= 1u << page;
    if (page < PAGE_COUNT) {
      ack_epoch_[page] = event_epoch_[page];
    } else {
      const int slot = page - PAGE_COUNT;
      for (int w = 0; w < 4; ++w) {
        const int ev = widget_source_event_slot(widget_pages_[slot].sources[w]);
        custom_ack_epoch_[slot][w] = ev >= 0 ? event_epoch_[ev] : 0;
      }
    }
    return true;
  }
  bool acknowledged(int page) const { return page >= 0 && page < PAGE_COUNT + CUSTOM_PAGE_SLOTS && (acked_ >> page & 1u); }
  uint32_t acknowledged_mask() const { return acked_; }
  uint32_t snoozed_mask() const { return snoozed_; }
  /// Manual restore of every dismissed page (never alters stored page-enable preferences).
  void restore_dismissed() { acked_ = 0; }
  /// Clear dismissal and snooze on a single page (RAM only; stored preferences untouched).
  void resurface_page(int page) {
    if (page < 0 || page >= PAGE_COUNT + CUSTOM_PAGE_SLOTS) return;
    const uint32_t bit = 1u << page;
    acked_ &= ~bit;
    snoozed_ &= ~bit;
  }
  void cancel_lease() { lease_page_ = attention_return_ = -1; }
  int attention_return_page() const { return attention_return_; }
  bool hold_page(int shown, int activity_page = -1) const {
    return showing_lease() || pinned(shown) || (shown >= 0 && activity_page == shown);
  }
  bool configure_clock(int footer, bool show_time) {
    if (footer < 0 || footer > 8) return false;
    if (clock_footer_ != footer || show_clock_time_ != show_time) {
      clock_footer_ = static_cast<uint8_t>(footer);
      show_clock_time_ = show_time;
      ++custom_revision_;
    }
    return true;
  }
  uint8_t clock_footer() const { return clock_footer_; }
  bool show_clock_time() const { return show_clock_time_; }
  bool pinned(int page) const {
    return page >= 0 && page < PAGE_COUNT + CUSTOM_PAGE_SLOTS && (pinned_pages_ & (1u << page));
  }

  bool show(const SmartSettings &p, int page, uint32_t now) {
    if (page < 0 || page >= PAGE_COUNT || (page == PRODUCTIVITY_PAGE ? p.productivity_mode == 4 : !(p.page_mask & (1u << page))))
      return false;
    this->lease_page_ = page;
    this->lease_start_ = now;
    this->attention_return_ = -1;
    return true;
  }

  void refresh(const SmartSettings &p, const std::array<PageSample, SENSOR_PAGES> &samples, uint32_t now,
               const NavigationContext &context = {}) {
    uint32_t hidden = 0, attention = 0;
    for (size_t i = 0; i < SENSOR_PAGES; ++i) {
      const uint32_t bit = 1u << (PM1_PAGE + i);
      const bool conditional = (p.page_mask & bit) && (p.conditional & (1u << i));
      FixedTarget target = p.targets[i];
      if (i == (PM25_PAGE - PM1_PAGE) && (p.regional_links & REGIONAL_PAGE_PM25)) {
        target = context.regional_pm25;
      } else if (i == (PM10_PAGE - PM1_PAGE) && (p.regional_links & REGIONAL_PAGE_PM10)) {
        target = context.regional_pm10;
      } else if (i == (PM25_PAGE - PM1_PAGE) && p.follow_pm25) {
        const int16_t hi = static_cast<int16_t>(std::lround(std::max(12.0f, std::min(50.0f, context.advisor_pm25_thresh))));
        target = {0, hi, 5};
      } else if (i == (CO2_PAGE - PM1_PAGE) && p.follow_co2) {
        const int16_t hi = static_cast<int16_t>(std::lround(std::max(800.0f, std::min(1400.0f, context.advisor_co2_thresh))));
        target = {0, hi, 100};
      }
      if (conditional != this->conditional_[i] || !(this->targets_[i] == target)) {
        this->states_[i] = {};
        this->conditional_[i] = conditional;
        this->targets_[i] = target;
      }
      const auto sample = samples[i];
      const auto max_age = sensor_sample_max_age(i);
      const bool fresh = sample.timestamp && now - sample.timestamp <= max_age && std::isfinite(sample.value);
      this->measurements_[i] = fresh ? sample.value : NAN;
      this->reasons_[i] = !(p.page_mask & bit) ? 'h' : fresh ? 'a' : 's';
      {
        // Dismissal/resurface tier tracker: uses effective target (or default band if unset),
        // signed direction, severity tiers, hysteresis, and 30 s / 60 s 2-sample debounce.
        const SensorTiers tiers = sensor_tiers_(i, target, context);
        if (fresh) {
          const int8_t cur_tier = this->tier_trackers_[i].update(tiers, sample.value, true, now, sample.timestamp, true);
          const int8_t prev = this->live_sensor_tier_[i];
          const bool escalated =
              (cur_tier != 0 && prev == 0) ||
              (cur_tier != 0 && prev != 0 && ((cur_tier > 0) != (prev > 0))) ||
              (std::abs(cur_tier) > std::abs(prev));
          if (escalated) this->bump_epoch_(PM1_PAGE + static_cast<int>(i));
          this->live_sensor_tier_[i] = cur_tier;
        }
      }
      if (!conditional) continue;
      const auto previous = this->sample_timestamps_[i];
      if (previous && sample.timestamp && sample.timestamp - previous > max_age)
        this->states_[i] = {};
      this->sample_timestamps_[i] = sample.timestamp;
      const float scale = i < TEMP_PAGE - PM1_PAGE ? 1.0f : 0.1f;
      const bool one_sided = i < TEMP_PAGE - PM1_PAGE && target.low == 0;
      const SensorTarget range{target.low * scale, target.high * scale, target.hysteresis * scale, one_sided};
      if (!this->states_[i].update(VisibilityMode::OUTSIDE_TARGET, range, sample.value, fresh,
                                   false, now, sample.timestamp, true))
        hidden |= bit;
      if (this->states_[i].attention()) attention |= bit;
      if (fresh)
        this->reasons_[i] = this->states_[i].pending() ? 'd' : this->states_[i].attention() ? 't' :
                            (hidden & bit) ? 'i' : 'v';
    }
    if (p.assistant_conditional && (!context.advisory || context.snoozed)) hidden |= 1u << ASSISTANT_PAGE;
    if (p.forecast_conditional && !context.forecast) hidden |= 1u << FORECAST_PAGE;

    for (size_t i = 0; i < INFRA_PAGES; ++i) {
      const uint32_t bit = 1u << (INFRA_BASE + i);
      const size_t ridx = SENSOR_PAGES + i;
      if (!(p.page_mask & bit)) {
        this->reasons_[ridx] = 'h';
        continue;
      }
      const uint8_t mode = p.infra_modes[i];
      const bool known = context.infra_known[i];
      const bool active = context.infra_active[i];
      const bool attn = context.infra_attention[i];
      bool vis = true;
      if (mode == INFRA_ACTIVE)
        vis = active;
      else if (mode == INFRA_ATTENTION)
        vis = attn;
      else if (mode == INFRA_ACTIVE_OR_ATTENTION)
        vis = active || attn;
      if (!vis)
        hidden |= bit;
      if (attn)
        attention |= bit;
      this->reasons_[ridx] = attn ? 't' : (active ? 'a' : (!known ? 's' : (vis ? 'v' : 'i')));
    }

    for (size_t i = 0; i < INTEL_PAGES; ++i) {
      const uint32_t bit = 1u << (INTEL_BASE + i);
      const size_t ridx = SENSOR_PAGES + INFRA_PAGES + i;
      if (!(p.page_mask & bit)) {
        this->reasons_[ridx] = 'h';
        continue;
      }
      const uint8_t mode = p.intel_modes[i];
      const bool known = context.intel_known[i];
      const bool active = context.intel_active[i];
      const bool attn = context.intel_attention[i];
      bool vis = true;
      if (i == 0) {
        if (mode == OUTLOOK_ATTENTION) vis = attn;
      } else if (i == 1) {
        if (mode == VENT_RELEVANT) vis = active || attn;
        else if (mode == VENT_OPPORTUNITY) vis = context.intel_opportunity || attn;
      } else {
        if (mode == ACTION_ACTIVE) vis = active;
        else if (mode == ACTION_ACTIVE_OR_RECENT) vis = active || context.action_recent;
      }
      if (!vis)
        hidden |= bit;
      if (attn)
        attention |= bit;
      this->reasons_[ridx] = attn ? 't' : (active ? 'a' : (!known ? 's' : (vis ? 'v' : 'i')));
    }

    // Update monotone event baselines & epochs (pure RAM, zero heap, rollover-safe 180 s timers).
    update_downloads_events_(context, now);
    update_nas_events_(context, now);
    update_backup_events_(context, now);
    update_network_events_(context, now);
    update_intel_events_(context);
    update_productivity_events_(context);
    update_info_events_(context);
    if (context.advisor_sev_tier > live_advisor_sev_) bump_epoch_(ADVISOR_EVENT_SLOT);
    live_advisor_sev_ = context.advisor_sev_tier;

    // Resurface dismissed pages only when their event epoch (or a custom page's widget source epoch) advanced.
    for (int page = 0; page < PAGE_COUNT; ++page) {
      if ((acked_ >> page & 1u) && event_epoch_[page] != ack_epoch_[page])
        acked_ &= ~(1u << page);
    }
    for (int slot = 0; slot < CUSTOM_PAGE_SLOTS; ++slot) {
      const int id = PAGE_COUNT + slot;
      if (!((acked_ >> id) & 1u)) continue;
      for (int w = 0; w < 4; ++w) {
        const int ev = widget_source_event_slot(widget_pages_[slot].sources[w]);
        if (ev >= 0 && event_epoch_[ev] != custom_ack_epoch_[slot][w]) {
          acked_ &= ~(1u << id);
          break;
        }
      }
    }

    for (unsigned i = 0; i < snooze_start_.size(); ++i)
      if ((snoozed_ >> i & 1u) && now - snooze_start_[i] >= SNOOZE_MS) snoozed_ &= ~(1u << i);
    acked_ &= ~EXEMPT_PAGE_MASK;
    snoozed_ &= ~EXEMPT_PAGE_MASK;

    const bool show_productivity = p.productivity_mode != 4 && (
        p.productivity_mode == 0 ||
        ((p.productivity_mode == 1 || p.productivity_mode == 3) && context.productivity_active) ||
        ((p.productivity_mode == 2 || p.productivity_mode == 3) && context.productivity_attention) ||
        context.productivity_hold);
    if (!show_productivity) hidden |= PRODUCTIVITY_MASK;
    this->effective_ = effective_page_settings(p, hidden);
    if (show_productivity) this->effective_.page_mask |= PRODUCTIVITY_MASK;

    // Remove dismissed and snoozed pages from normal OLED navigation (swipe, rotation, attention).
    const uint32_t suppressed = (acked_ | snoozed_) & ~EXEMPT_PAGE_MASK;
    this->effective_.page_mask &= ~(suppressed & ALL_PAGES);
    this->effective_.rotation_mask &= this->effective_.page_mask;

    // Guarantee at least one non-leased eligible page always exists (without changing stored prefs).
    bool any_custom = false;
    for (int i = 0; i < CUSTOM_PAGE_SLOTS; ++i) {
      if (widget_pages_[i].visible && !((suppressed >> (PAGE_COUNT + i)) & 1u)) any_custom = true;
    }
    if (this->effective_.page_mask == 0 && !any_custom) {
      int fallback = CLOCK_PAGE;
      if (p.page_mask & (1u << p.home_page)) fallback = p.home_page;
      else if (p.page_mask & (1u << CLOCK_PAGE)) fallback = CLOCK_PAGE;
      else if (p.page_mask & (1u << ASSISTANT_PAGE)) fallback = ASSISTANT_PAGE;
      else if (p.page_mask & (1u << FORECAST_PAGE)) fallback = FORECAST_PAGE;
      else if (p.page_mask & INFO_MASK) fallback = INFO_PAGE;
      this->effective_.page_mask |= 1u << fallback;
      this->effective_.home_page = static_cast<uint8_t>(fallback);
    } else if (!(this->effective_.page_mask & (1u << this->effective_.home_page))) {
      for (int cand : {int(CLOCK_PAGE), int(ASSISTANT_PAGE), int(FORECAST_PAGE), int(INFO_PAGE)}) {
        if (this->effective_.page_mask & (1u << cand)) {
          this->effective_.home_page = static_cast<uint8_t>(cand);
          break;
        }
      }
    }

    // Active dashboard show_page or attention lease overrides dismissal/snooze for 30 s only.
    if (this->lease_page_ >= 0 && now - this->lease_start_ < SHOW_LEASE_MS &&
        (this->lease_page_ == PRODUCTIVITY_PAGE ? p.productivity_mode != 4 : (p.page_mask & (1u << this->lease_page_)))) {
      this->effective_.page_mask |= 1u << this->lease_page_;
    } else {
      this->lease_page_ = -1;
    }
    attention &= ~suppressed;
    this->visits_ = p.attention_visit ? attention : 0;
    this->attention_ = p.smart_rotation && !context.snoozed ? (attention & this->effective_.rotation_mask) : 0;
  }

  const PageSettings &effective() const { return this->effective_; }
  uint32_t attention() const { return this->attention_; }
  bool showing_lease() const { return this->lease_page_ >= 0; }
  const auto &measurements() const { return this->measurements_; }
  const char *reasons() const { return this->reasons_.data(); }
  int8_t sensor_tier(size_t sensor) const { return sensor < SENSOR_PAGES ? this->live_sensor_tier_[sensor] : 0; }
  void show_attention(const SmartSettings &p, int page, int prior, uint32_t now) {
    if (page != prior && this->show(p, page, now)) this->attention_return_ = prior;
  }
  void cancel_attention_return() {
    if (this->attention_return_ >= 0) this->lease_page_ = -1;
    this->attention_return_ = -1;
  }
  int take_attention_return() {
    if (this->showing_lease()) return -1;
    const auto page = this->attention_return_;
    this->attention_return_ = -1;
    return page;
  }
  int attention_page(uint32_t now, bool may_visit) {
    const uint32_t fresh_episodes = this->visits_ & ~this->seen_;
    this->seen_ = this->visits_;
    if (!may_visit || !fresh_episodes || (this->visited_ && now - this->last_visit_ < 300000u)) return -1;
    for (const auto page : this->effective_.order) {
      if (fresh_episodes & (1u << page)) {
        this->last_visit_ = now;
        this->visited_ = true;
        return page;
      }
    }
    return -1;
  }
  bool has_rotation() const {
    if (runtime_pages().size < 2) return false;
    const auto mask = runtime_rotation();
    return this->attention_ || (mask & (mask - 1));
  }
  int next_rotation(int index) const {
    const auto pages = runtime_pages();
    if (pages.size < 2 || index < 0 || index >= pages.size) return index;
    if (!this->attention_) return pages.next_rotation(index, runtime_rotation());
    for (int offset = 1; offset <= pages.size; ++offset) {
      const int next = (index + offset) % pages.size;
      if (this->attention_ & (1u << pages.ids[next])) return next;
    }
    return index;
  }

 private:
  void bump_epoch_(int slot) {
    if (slot >= 0 && slot <= ADVISOR_EVENT_SLOT) ++event_epoch_[slot];
  }

  static SensorTiers sensor_tiers_(size_t i, FixedTarget target, const NavigationContext &ctx) {
    const bool two_sided = i >= TEMP_PAGE - PM1_PAGE;
    const float sc = two_sided ? 0.1f : 1.0f;
    if (!valid_target(i, target)) {
      switch (i) {
        case 0: target = {0, 25, 5}; break;  // PM1.0
        case 1: target = {0, static_cast<int16_t>(std::lround(std::max(12.0f, std::min(50.0f, ctx.advisor_pm25_thresh)))), 5}; break;
        case 2: target = ctx.regional_pm10; break;
        case 3: target = {0, static_cast<int16_t>(std::lround(std::max(800.0f, std::min(1400.0f, ctx.advisor_co2_thresh)))), 100}; break;
        case 4: target = {170, 290, 10}; break;  // Temp 17.0-29.0 C
        default: target = {280, 680, 50}; break;  // RH 28.0-68.0 %
      }
    }
    SensorTiers t;
    t.band = {target.low * sc, target.high * sc, target.hysteresis * sc, !two_sided && target.low == 0};
    if (i == 0) {  // PM1.0
      t.has_hi2 = t.has_hi3 = true;
      t.hi2 = std::max(t.band.high + 15.0f, 55.0f); t.hi2_hyst = 10.0f;
      t.hi3 = std::max(t.hi2 + 25.0f, 115.0f); t.hi3_hyst = 20.0f;
    } else if (i == 1) {  // PM2.5
      t.has_hi2 = t.has_hi3 = true;
      t.hi2 = std::max(t.band.high + 15.0f, float(ctx.pm25_tiers[0])); t.hi2_hyst = 10.0f;
      t.hi3 = std::max(t.hi2 + 20.0f, float(ctx.pm25_tiers[1])); t.hi3_hyst = 20.0f;
    } else if (i == 2) {  // PM10
      t.has_hi2 = t.has_hi3 = true;
      t.hi2 = std::max(t.band.high + 20.0f, float(ctx.pm10_tiers[0])); t.hi2_hyst = 15.0f;
      t.hi3 = std::max(t.hi2 + 50.0f, float(ctx.pm10_tiers[1])); t.hi3_hyst = 25.0f;
    } else if (i == 3) {  // CO2
      t.has_hi2 = t.has_hi3 = true;
      t.hi2 = std::max(t.band.high + 300.0f, 1500.0f); t.hi2_hyst = 150.0f;
      t.hi3 = std::max(t.hi2 + 500.0f, 2000.0f); t.hi3_hyst = 150.0f;
    } else if (i == 4) {  // Temp
      t.has_hi2 = t.has_lo2 = true;
      t.hi2 = std::max(t.band.high + 3.0f, 32.0f); t.hi2_hyst = 1.0f;
      t.lo2 = std::min(t.band.low - 3.0f, 14.0f); t.lo2_hyst = 1.0f;
    } else {  // Humidity
      t.has_hi2 = t.has_lo2 = true;
      t.hi2 = std::max(t.band.high + 10.0f, 78.0f); t.hi2_hyst = 5.0f;
      t.lo2 = std::min(t.band.low - 10.0f, 20.0f); t.lo2_hyst = 5.0f;
    }
    return t;
  }

  void update_downloads_events_(const NavigationContext &ctx, uint32_t now) {
    // Freeze completely when stale or Transmission unavailable; unavailability itself never resurfaces.
    if (!ctx.infra_known[0] || !ctx.dl_avail) {
      dl_fail_dec_pending_ = false;
      dl_jobs_dec_pending_ = false;
      return;
    }
    const bool new_fail = (ctx.dl_failed > live_dl_failed_) ||
                          (ctx.dl_failed > 0 && ctx.dl_failed == live_dl_failed_ &&
                           ctx.dl_fid != 0 && live_dl_fid_ != 0 && ctx.dl_fid != live_dl_fid_);
    if (new_fail) {
      live_dl_failed_ = ctx.dl_failed;
      live_dl_fid_ = ctx.dl_fid;
      dl_fail_dec_pending_ = false;
      bump_epoch_(DOWNLOADS_PAGE);
    } else if (ctx.dl_failed == live_dl_failed_) {
      dl_fail_dec_pending_ = false;
      if (ctx.dl_failed > 0 && live_dl_fid_ == 0 && ctx.dl_fid != 0) live_dl_fid_ = ctx.dl_fid;
    } else {
      // Decrease: require 180 s continuous persistence before lowering baseline (prevents reboot blips).
      if (!dl_fail_dec_pending_) {
        dl_fail_dec_pending_ = true;
        dl_fail_dec_since_ = now;
        dl_fail_dec_max_ = ctx.dl_failed;
      } else {
        dl_fail_dec_max_ = std::max(dl_fail_dec_max_, ctx.dl_failed);
        if (now - dl_fail_dec_since_ >= PERSIST_REARM_MS) {
          live_dl_failed_ = dl_fail_dec_max_;
          live_dl_fid_ = live_dl_failed_ > 0 ? ctx.dl_fid : 0u;
          dl_fail_dec_pending_ = false;
        }
      }
    }

    if (ctx.dl_jobs > live_dl_jobs_) {
      live_dl_jobs_ = ctx.dl_jobs;
      dl_jobs_dec_pending_ = false;
      bump_epoch_(DOWNLOADS_PAGE);
    } else if (ctx.dl_jobs == live_dl_jobs_) {
      dl_jobs_dec_pending_ = false;
    } else {
      if (!dl_jobs_dec_pending_) {
        dl_jobs_dec_pending_ = true;
        dl_jobs_dec_since_ = now;
        dl_jobs_dec_max_ = ctx.dl_jobs;
      } else {
        dl_jobs_dec_max_ = std::max(dl_jobs_dec_max_, ctx.dl_jobs);
        if (now - dl_jobs_dec_since_ >= PERSIST_REARM_MS) {
          live_dl_jobs_ = dl_jobs_dec_max_;
          dl_jobs_dec_pending_ = false;
        }
      }
    }
  }

  void update_nas_events_(const NavigationContext &ctx, uint32_t now) {
    if (!ctx.infra_known[1]) {
      nas_fault_dec_pending_ = false;
      nas_tier_dec_pending_ = false;
      return;
    }
    const uint8_t smart_bit = ctx.nas_smart_known ? (ctx.nas_smart_failed ? 4u : 0u) : (live_nas_faults_ & 4u);
    const uint8_t cur_faults = static_cast<uint8_t>((ctx.nas_mount_faults & 3u) | smart_bit);
    if ((cur_faults & ~live_nas_faults_) != 0) {
      live_nas_faults_ |= cur_faults;
      nas_fault_dec_pending_ = false;
      bump_epoch_(NAS_PAGE);
    } else if ((live_nas_faults_ & ~cur_faults) != 0) {
      if (!nas_fault_dec_pending_) {
        nas_fault_dec_pending_ = true;
        nas_fault_dec_since_ = now;
        nas_fault_dec_or_ = cur_faults;
      } else {
        nas_fault_dec_or_ |= cur_faults;
        if (now - nas_fault_dec_since_ >= PERSIST_REARM_MS) {
          live_nas_faults_ &= nas_fault_dec_or_;
          nas_fault_dec_pending_ = false;
        }
      }
    } else {
      nas_fault_dec_pending_ = false;
    }

    if (ctx.nas_used_pct < 0) {
      nas_tier_dec_pending_ = false;
      return;
    }
    const int pct = ctx.nas_used_pct;
    const uint8_t prev = live_nas_tier_;
    uint8_t cur_tier = 0;
    if (prev >= 3 ? pct >= 93 : pct >= 95) cur_tier = 3;
    else if (prev >= 2 ? pct >= 88 : pct >= 90) cur_tier = 2;
    else if (prev >= 1 ? pct >= 83 : pct >= 85) cur_tier = 1;
    if (cur_tier > prev) {
      live_nas_tier_ = cur_tier;
      nas_tier_dec_pending_ = false;
      bump_epoch_(NAS_PAGE);
    } else if (cur_tier < prev) {
      if (!nas_tier_dec_pending_) {
        nas_tier_dec_pending_ = true;
        nas_tier_dec_since_ = now;
        nas_tier_dec_max_ = cur_tier;
      } else {
        nas_tier_dec_max_ = std::max(nas_tier_dec_max_, cur_tier);
        if (now - nas_tier_dec_since_ >= PERSIST_REARM_MS) {
          live_nas_tier_ = nas_tier_dec_max_;
          nas_tier_dec_pending_ = false;
        }
      }
    } else {
      nas_tier_dec_pending_ = false;
    }
  }

  void update_backup_events_(const NavigationContext &ctx, uint32_t now) {
    if (!ctx.infra_known[2] || !ctx.bkp_known) {
      bkp_dec_pending_ = false;
      return;
    }
    const uint8_t cur = ctx.bkp_problem_bits;
    if ((cur & ~live_bkp_bits_) != 0) {
      live_bkp_bits_ |= cur;
      bkp_dec_pending_ = false;
      bump_epoch_(BACKUP_PAGE);
    } else if ((live_bkp_bits_ & ~cur) != 0) {
      if (!bkp_dec_pending_) {
        bkp_dec_pending_ = true;
        bkp_dec_since_ = now;
        bkp_dec_or_ = cur;
      } else {
        bkp_dec_or_ |= cur;
        if (now - bkp_dec_since_ >= PERSIST_REARM_MS) {
          live_bkp_bits_ &= bkp_dec_or_;
          bkp_dec_pending_ = false;
        }
      }
    } else {
      bkp_dec_pending_ = false;
    }
  }

  void update_network_events_(const NavigationContext &ctx, uint32_t now) {
    // Independent freshness masks: bits 0..3 (routers), bits 4..9 (net links/ts/mqtt_ok), bit 10 (local mqtt_outage).
    // Ignores `restarted`. Every new fault must persist continuously >= 180 s; recovery re-arms after 180 s.
    const uint16_t eval_mask = (ctx.rtr_known ? 0x000Fu : 0u) |
                               (ctx.net_known ? 0x03F0u : 0u) | 0x0400u;
    const uint16_t cur_bits =
        (ctx.rtr_known ? uint16_t(ctx.rtr_down_bits & 0x0Fu) : 0u) |
        (ctx.net_known ? uint16_t((ctx.net_fault_bits & 0x3Fu) << 4) : 0u) |
        (ctx.mqtt_outage ? uint16_t(1u << 10) : 0u);
    obs_net_bits_ = (obs_net_bits_ & ~eval_mask) | (cur_bits & eval_mask);
    // Freeze unavailable domains completely (cancel pending rise/recovery timers for stale domains).
    net_rise_pending_ &= eval_mask;
    net_rec_pending_ &= eval_mask;

    bool escalated = false;
    for (int b = 0; b < 11; ++b) {
      const uint16_t m = uint16_t(1u << b);
      if (!(eval_mask & m)) continue;
      if (cur_bits & m) {
        net_rec_pending_ &= ~m;
        if (!(live_net_bits_ & m)) {
          if (!(net_rise_pending_ & m)) {
            net_rise_pending_ |= m;
            net_rise_since_[b] = now;
          } else if (now - net_rise_since_[b] >= PERSIST_REARM_MS) {
            live_net_bits_ |= m;
            net_rise_pending_ &= ~m;
            escalated = true;
          }
        }
      } else {
        net_rise_pending_ &= ~m;
        if (live_net_bits_ & m) {
          if (!(net_rec_pending_ & m)) {
            net_rec_pending_ |= m;
            net_rec_since_[b] = now;
          } else if (now - net_rec_since_[b] >= PERSIST_REARM_MS) {
            live_net_bits_ &= ~m;
            net_rec_pending_ &= ~m;
          }
        }
      }
    }

    if (!ctx.net_known) {
      svc_rise_pending_ = false;
      svc_dec_pending_ = false;
    } else {
      obs_net_svc_down_ = ctx.net_svc_down;
      if (ctx.net_svc_down > live_net_svc_down_) {
        svc_dec_pending_ = false;
        if (!svc_rise_pending_) {
          svc_rise_pending_ = true;
          svc_rise_since_ = now;
          svc_rise_min_ = ctx.net_svc_down;
        } else {
          svc_rise_min_ = std::min(svc_rise_min_, ctx.net_svc_down);
          if (now - svc_rise_since_ >= PERSIST_REARM_MS) {
            live_net_svc_down_ = svc_rise_min_;
            svc_rise_pending_ = false;
            escalated = true;
          }
        }
      } else if (ctx.net_svc_down < live_net_svc_down_) {
        svc_rise_pending_ = false;
        if (!svc_dec_pending_) {
          svc_dec_pending_ = true;
          svc_dec_since_ = now;
          svc_dec_max_ = ctx.net_svc_down;
        } else {
          svc_dec_max_ = std::max(svc_dec_max_, ctx.net_svc_down);
          if (now - svc_dec_since_ >= PERSIST_REARM_MS) {
            live_net_svc_down_ = svc_dec_max_;
            svc_dec_pending_ = false;
          }
        }
      } else {
        svc_rise_pending_ = false;
        svc_dec_pending_ = false;
      }
    }
    if (escalated) bump_epoch_(NETWORK_PAGE);
  }

  void update_intel_events_(const NavigationContext &ctx) {
    if (ctx.intel_known[0]) {
      if ((ctx.outlook_bits & ~live_outlook_bits_) != 0) bump_epoch_(OUTLOOK_PAGE);
      live_outlook_bits_ = ctx.outlook_bits;
    }
    if (ctx.intel_known[1]) {
      if ((ctx.vent_bits & ~live_vent_bits_) != 0) bump_epoch_(VENTILATION_PAGE);
      live_vent_bits_ = ctx.vent_bits;
    }
    if (ctx.intel_known[2]) {
      if (ctx.action_id_hash == 0) {
        live_action_id_ = 0;
        live_action_bits_ = 0;
      } else {
        const bool new_id = ctx.action_id_hash != live_action_id_;
        const bool new_outcome = !new_id && (((ctx.action_bits & ~live_action_bits_) & 0x06u) != 0);
        if (new_id || new_outcome) bump_epoch_(ACTION_PAGE);
        live_action_id_ = ctx.action_id_hash;
        live_action_bits_ = ctx.action_bits;
      }
    }
  }

  void update_productivity_events_(const NavigationContext &ctx) {
    bool escalated = false;
    if ((ctx.prod_complete_mask & ~live_prod_complete_) != 0) escalated = true;
    for (size_t i = 0; i < 5; ++i) {
      if (ctx.prod_start_seq[i] != 0 && ctx.prod_start_seq[i] != live_prod_start_[i]) escalated = true;
    }
    for (uint32_t h : ctx.prod_active_rem) {
      if (h == 0) continue;
      bool seen = false;
      for (uint32_t prev : live_prod_rem_) if (prev == h) { seen = true; break; }
      if (!seen) { escalated = true; break; }
    }
    if (escalated) bump_epoch_(PRODUCTIVITY_PAGE);
    live_prod_complete_ = ctx.prod_complete_mask;
    live_prod_start_ = ctx.prod_start_seq;
    live_prod_rem_ = ctx.prod_active_rem;
  }

  void update_info_events_(const NavigationContext &ctx) {
    if (!ctx.info_known) return;
    uint8_t cur = live_info_bits_;
    if (ctx.info_nvs_low) cur |= 1u;
    else if (ctx.info_nvs_ok) cur &= ~1u;
    if (ctx.info_bat_low) cur |= 2u;
    else if (ctx.info_bat_ok) cur &= ~2u;
    if ((cur & ~live_info_bits_) != 0) bump_epoch_(INFO_PAGE);
    live_info_bits_ = cur;
  }

  PageSettings effective_;
  std::array<SensorVisibility, SENSOR_PAGES> states_{};
  std::array<bool, SENSOR_PAGES> conditional_{};
  std::array<FixedTarget, SENSOR_PAGES> targets_{};
  std::array<uint32_t, SENSOR_PAGES> sample_timestamps_{};
  std::array<float, SENSOR_PAGES> measurements_{};
  std::array<char, SENSOR_PAGES + INFRA_PAGES + INTEL_PAGES + 1> reasons_{};
  std::array<uint16_t, PAGE_COUNT + CUSTOM_PAGE_SLOTS> dwell_seconds_{};
  std::array<Tap, 3> taps_{Tap::Dismiss, Tap::Context, Tap::Snooze};
  std::array<uint32_t, PAGE_COUNT + CUSTOM_PAGE_SLOTS> snooze_start_{};
  uint32_t snoozed_{0}, acked_{0};

  // Monotone dismissal epochs & baselines (RAM only, zero heap).
  std::array<uint16_t, PAGE_COUNT + 1> event_epoch_{};
  std::array<uint16_t, PAGE_COUNT> ack_epoch_{};
  std::array<std::array<uint16_t, 4>, CUSTOM_PAGE_SLOTS> custom_ack_epoch_{};
  std::array<SensorTierTracker, SENSOR_PAGES> tier_trackers_{};
  std::array<int8_t, SENSOR_PAGES> live_sensor_tier_{};
  uint8_t live_advisor_sev_{0};
  // Downloads
  uint16_t live_dl_failed_{0}, live_dl_jobs_{0};
  uint32_t live_dl_fid_{0};
  bool dl_fail_dec_pending_{false}, dl_jobs_dec_pending_{false};
  uint32_t dl_fail_dec_since_{0}, dl_jobs_dec_since_{0};
  uint16_t dl_fail_dec_max_{0}, dl_jobs_dec_max_{0};
  // NAS
  uint8_t live_nas_faults_{0}, live_nas_tier_{0};
  bool nas_fault_dec_pending_{false}, nas_tier_dec_pending_{false};
  uint32_t nas_fault_dec_since_{0}, nas_tier_dec_since_{0};
  uint8_t nas_fault_dec_or_{0}, nas_tier_dec_max_{0};
  // Backups
  uint8_t live_bkp_bits_{0}, bkp_dec_or_{0};
  bool bkp_dec_pending_{false};
  uint32_t bkp_dec_since_{0};
  // Network (11 fault bits + svc_down, 180 s persistence)
  uint16_t live_net_bits_{0}, obs_net_bits_{0}, net_rise_pending_{0}, net_rec_pending_{0};
  std::array<uint32_t, 11> net_rise_since_{}, net_rec_since_{};
  uint8_t live_net_svc_down_{0}, obs_net_svc_down_{0}, svc_rise_min_{0}, svc_dec_max_{0};
  bool svc_rise_pending_{false}, svc_dec_pending_{false};
  uint32_t svc_rise_since_{0}, svc_dec_since_{0};
  // Intel / Productivity / Info
  uint8_t live_outlook_bits_{0}, live_vent_bits_{0}, live_action_bits_{0}, live_info_bits_{0};
  uint32_t live_action_id_{0};
  std::array<uint16_t, 5> live_prod_start_{};
  uint8_t live_prod_complete_{0};
  std::array<uint32_t, 4> live_prod_rem_{};

  uint32_t pinned_pages_{0};
  uint32_t custom_revision_{0};
  std::array<WidgetPage, CUSTOM_PAGE_SLOTS> widget_pages_{};
  uint8_t clock_footer_{0};
  bool show_clock_time_{true};
  int lease_page_{-1};
  int attention_return_{-1};
  uint32_t lease_start_{0};
  uint32_t attention_{0};
  uint32_t visits_{0}, seen_{0};
  uint32_t last_visit_{0};
  bool visited_{false};
};

}  // namespace esphome::cgdn1_display
