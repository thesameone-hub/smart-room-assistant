#pragma once

#include <string_view>
#include "conditional_visibility.h"

namespace esphome::cgdn1_display {

enum SensorLayout : uint8_t { SENSOR_CLASSIC, SENSOR_MODERN, SENSOR_DETAILED, SENSOR_MINIMAL };
enum InfraVisibility : uint8_t {
  INFRA_ALWAYS = 0,
  INFRA_ACTIVE = 1,
  INFRA_ATTENTION = 2,
  INFRA_ACTIVE_OR_ATTENTION = 3,
};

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
};

inline bool valid_smart_settings(const SmartSettings &p) {
  if (!valid_page_settings(p) || p.conditional >= (1u << SENSOR_PAGES))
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
  return true;
}

namespace smart_wire {
constexpr size_t EXTENSION_SIZE = 40;
constexpr size_t V3_RECORD_SIZE = 3 + sizeof(UiPrefs) + EXTENSION_SIZE + 2;  // 61 B
constexpr size_t V4_BASE_SIZE = 17;                                         // 7B order + 2B vis + 2B rot + 6B packed scalars
constexpr size_t V4_RECORD_SIZE = 3 + V4_BASE_SIZE + EXTENSION_SIZE + 2;    // 62 B
constexpr size_t RECORD_SIZE = V4_RECORD_SIZE;
constexpr uint8_t VERSION = 3;
constexpr uint8_t V4_VERSION = 4;
using Extension = std::array<uint8_t, EXTENSION_SIZE>;
using Record = std::array<uint8_t, RECORD_SIZE>;

inline void put16(uint8_t *out, uint16_t value) {
  out[0] = value & 255;
  out[1] = value >> 8;
}
inline uint16_t get16(const uint8_t *in) { return uint16_t(in[0]) | (uint16_t(in[1]) << 8); }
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
  return out;
}

inline bool decode_extension(const uint8_t *in, SmartSettings &p, bool allow_v4_infra = true) {
  if (allow_v4_infra) {
    if (in[3] >= 64)
      return false;
  } else {
    if (in[0] >= 64 || in[2] >= 16 || in[3] >= 16)
      return false;
  }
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
  Extension bytes{};
  return hex.size() == EXTENSION_SIZE * 2 && from_hex(hex, bytes) && decode_extension(bytes.data(), p, true);
}

inline void encode_v4_base(const SmartSettings &p, uint8_t *out) {
  std::fill(out, out + V4_BASE_SIZE, uint8_t{0});
  for (size_t i = 0; i < PAGE_COUNT; ++i)
    out[i / 2] |= (p.order[i] & 0x0Fu) << ((i & 1u) * 4u);
  put16(out + 7, p.page_mask);
  put16(out + 9, p.rotation_mask);
  uint64_t packed = 0;
  unsigned bit = 0;
  auto push = [&](unsigned width, unsigned val) {
    packed |= (uint64_t(val) & ((1ULL << width) - 1ULL)) << bit;
    bit += width;
  };
  push(1, p.clock_24h);
  push(6, p.shift_interval_s);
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
  for (size_t i = 0; i < PAGE_COUNT; ++i)
    next.order[i] = (in[i / 2] >> ((i & 1u) * 4u)) & 0x0Fu;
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
  next.shift_interval_s = pull(6);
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

inline Encoded encode(const SmartSettings &p) {
  Encoded out;
  if (!valid_smart_settings(p))
    return out;
  const auto extension = encode_extension(p);
  if (!needs_v4_record(p)) {
    if (extension == Extension{}) {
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
    std::copy(extension.begin(), extension.end(), out.bytes.begin() + 3 + sizeof(base));
    put16(out.bytes.data() + V3_RECORD_SIZE - 2, crc(out.bytes.data(), V3_RECORD_SIZE - 2));
    out.size = V3_RECORD_SIZE;
    return out;
  }
  out.bytes[0] = 0x49;
  out.bytes[1] = 0x55;
  out.bytes[2] = V4_VERSION;
  encode_v4_base(p, out.bytes.data() + 3);
  std::copy(extension.begin(), extension.end(), out.bytes.begin() + 3 + V4_BASE_SIZE);
  put16(out.bytes.data() + V4_RECORD_SIZE - 2, crc(out.bytes.data(), V4_RECORD_SIZE - 2));
  out.size = V4_RECORD_SIZE;
  return out;
}

inline bool decode(const uint8_t *bytes, size_t size, SmartSettings &settings) {
  if (size == V4_RECORD_SIZE) {
    if (bytes[0] != 0x49 || bytes[1] != 0x55 || bytes[2] != V4_VERSION ||
        get16(bytes + size - 2) != crc(bytes, size - 2))
      return false;
    SmartSettings next;
    if (!decode_v4_base(bytes + 3, next) ||
        !decode_extension(bytes + 3 + V4_BASE_SIZE, next, true))
      return false;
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
  // Legacy records (V1/V2/V3) keep infrastructure pages disabled & modes 0 unless explicitly opted in.
  next.infra_modes = {0, 0, 0, 0};
  if (smart) {
    const auto canonical = encode_page_settings(next);
    if (std::memcmp(base, &canonical, sizeof(canonical)) != 0 ||
        !decode_extension(base + sizeof(wire), next, false))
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
  std::array<bool, INFRA_PAGES> infra_known{};
  std::array<bool, INFRA_PAGES> infra_active{};
  std::array<bool, INFRA_PAGES> infra_attention{};
};

class SmartNavigation {
 public:
  bool show(const SmartSettings &p, int page, uint32_t now) {
    if (page < 0 || page >= PAGE_COUNT || !(p.page_mask & (1u << page)))
      return false;
    this->lease_page_ = page;
    this->lease_start_ = now;
    this->attention_return_ = -1;
    return true;
  }

  void refresh(const SmartSettings &p, const std::array<PageSample, SENSOR_PAGES> &samples, uint32_t now,
               const NavigationContext &context = {}) {
    uint16_t hidden = 0, attention = 0;
    for (size_t i = 0; i < SENSOR_PAGES; ++i) {
      const auto bit = 1u << (PM1_PAGE + i);
      const bool conditional = (p.page_mask & bit) && (p.conditional & (1u << i));
      const auto target = p.targets[i];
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
      if (!conditional) continue;
      const auto previous = this->sample_timestamps_[i];
      if (previous && sample.timestamp && sample.timestamp - previous > max_age)
        this->states_[i] = {};
      this->sample_timestamps_[i] = sample.timestamp;
      const float scale = i < TEMP_PAGE - PM1_PAGE ? 1.0f : 0.1f;
      const SensorTarget range{target.low * scale, target.high * scale, target.hysteresis * scale};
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
      const uint16_t bit = 1u << (INFRA_BASE + i);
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

    this->effective_ = effective_page_settings(p, hidden);
    if (this->lease_page_ >= 0 && now - this->lease_start_ < SHOW_LEASE_MS &&
        (p.page_mask & (1u << this->lease_page_))) {
      this->effective_.page_mask |= 1u << this->lease_page_;
    } else {
      this->lease_page_ = -1;
    }
    this->visits_ = p.attention_visit ? attention : 0;
    this->attention_ = p.smart_rotation && !context.snoozed ? (attention & this->effective_.rotation_mask) : 0;
  }

  const PageSettings &effective() const { return this->effective_; }
  uint16_t attention() const { return this->attention_; }
  bool showing_lease() const { return this->lease_page_ >= 0; }
  const auto &measurements() const { return this->measurements_; }
  const char *reasons() const { return this->reasons_.data(); }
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
    const uint16_t fresh_episodes = this->visits_ & ~this->seen_;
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
    return this->attention_ || (this->effective_.rotation_mask & (this->effective_.rotation_mask - 1));
  }
  int next_rotation(int index) const {
    const auto pages = visible_pages(this->effective_);
    if (!this->attention_) return pages.next_rotation(index, this->effective_.rotation_mask);
    for (int offset = 1; offset <= pages.size; ++offset) {
      const int next = (index + offset) % pages.size;
      if (this->attention_ & (1u << pages.ids[next])) return next;
    }
    return index;
  }

 private:
  PageSettings effective_;
  std::array<SensorVisibility, SENSOR_PAGES> states_{};
  std::array<bool, SENSOR_PAGES> conditional_{};
  std::array<FixedTarget, SENSOR_PAGES> targets_{};
  std::array<uint32_t, SENSOR_PAGES> sample_timestamps_{};
  std::array<float, SENSOR_PAGES> measurements_{};
  std::array<char, SENSOR_PAGES + INFRA_PAGES + 1> reasons_{};
  int lease_page_{-1};
  int attention_return_{-1};
  uint32_t lease_start_{0};
  uint16_t attention_{0};
  uint16_t visits_{0}, seen_{0};
  uint32_t last_visit_{0};
  bool visited_{false};
};

}  // namespace esphome::cgdn1_display
