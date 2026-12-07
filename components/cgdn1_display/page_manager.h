#pragma once
#include "widget_pages.h"

#include <algorithm>
#include <array>
#include <cstring>
#include "oled_protection.h"

namespace esphome::cgdn1_display {

enum PageId : uint8_t {
  CLOCK_PAGE, ASSISTANT_PAGE, PM1_PAGE, PM25_PAGE, PM10_PAGE,
  CO2_PAGE, TEMP_PAGE, RH_PAGE, INFO_PAGE, FORECAST_PAGE,
  DOWNLOADS_PAGE, NAS_PAGE, BACKUP_PAGE, NETWORK_PAGE,
  OUTLOOK_PAGE, VENTILATION_PAGE, ACTION_PAGE, PRODUCTIVITY_PAGE, PAGE_COUNT
};
enum ClockStyle : uint8_t { WEATHER_CLOCK, CLASSIC_CLOCK, MINIMAL_CLOCK, AIR_CLOCK };
enum ClockRow : uint8_t { PARTICLE_ROW, CO2_ROW, AQI_ROW, NO_ROW };
enum BatteryIcon : uint8_t { BATTERY_AUTO, BATTERY_ALWAYS, BATTERY_HIDDEN };
enum ClockField : uint8_t { SHOW_DATE = 1, SHOW_INDOOR_TEMP = 2, SHOW_INDOOR_HUMIDITY = 4,
                            SHOW_OUTDOOR_TEMP = 8, SHOW_WEATHER_ICON = 16 };

constexpr size_t LEGACY_PAGE_COUNT = 10;
constexpr size_t V4_PAGE_COUNT = 14;
constexpr size_t V5_PAGE_COUNT = 17;
constexpr size_t INFRA_BASE = DOWNLOADS_PAGE;
constexpr size_t INFRA_PAGES = OUTLOOK_PAGE - INFRA_BASE;
constexpr size_t INTEL_BASE = OUTLOOK_PAGE;
constexpr size_t INTEL_PAGES = PRODUCTIVITY_PAGE - INTEL_BASE;
constexpr uint32_t ALL_PAGES_V2 = (1u << LEGACY_PAGE_COUNT) - 1;
constexpr uint32_t ALL_PAGES_V4 = (1u << V4_PAGE_COUNT) - 1;
constexpr uint32_t ALL_PAGES_V5 = (1u << V5_PAGE_COUNT) - 1;
constexpr uint32_t ALL_PAGES = (1u << PAGE_COUNT) - 1;
constexpr uint32_t PRODUCTIVITY_MASK = 1u << PRODUCTIVITY_PAGE;
constexpr uint32_t CONDITIONAL_INFRA_MASK = ((1u << INFRA_PAGES) - 1) << INFRA_BASE;
constexpr uint32_t CONDITIONAL_INTEL_MASK = ((1u << INTEL_PAGES) - 1) << INTEL_BASE;
constexpr uint32_t INFO_MASK = 1u << INFO_PAGE;
constexpr std::string_view PAGE_ALPHABET = "0123456789abcdefgh";

constexpr std::array<uint8_t, LEGACY_PAGE_COUNT> WIRE_ORDER{
    CLOCK_PAGE, ASSISTANT_PAGE, PM1_PAGE, PM25_PAGE, PM10_PAGE,
    CO2_PAGE, TEMP_PAGE, RH_PAGE, INFO_PAGE, FORECAST_PAGE};
constexpr std::array<uint8_t, V4_PAGE_COUNT> V4_DEFAULT_ORDER{
    CLOCK_PAGE, ASSISTANT_PAGE, FORECAST_PAGE, PM1_PAGE, PM25_PAGE, PM10_PAGE, CO2_PAGE,
    TEMP_PAGE, RH_PAGE, DOWNLOADS_PAGE, NAS_PAGE, BACKUP_PAGE, NETWORK_PAGE, INFO_PAGE};
constexpr std::array<uint8_t, PAGE_COUNT> DEFAULT_ORDER{
    CLOCK_PAGE, ASSISTANT_PAGE, FORECAST_PAGE, PM1_PAGE, PM25_PAGE, PM10_PAGE, CO2_PAGE,
    TEMP_PAGE, RH_PAGE, DOWNLOADS_PAGE, NAS_PAGE, BACKUP_PAGE, NETWORK_PAGE,
    OUTLOOK_PAGE, VENTILATION_PAGE, ACTION_PAGE, PRODUCTIVITY_PAGE, INFO_PAGE};
constexpr std::array<const char *, PAGE_COUNT> PAGE_NAMES{
    "Clock", "Air Assistant", "PM1.0", "PM2.5", "PM10", "CO2", "Temperature", "Humidity",
    "Info", "Forecast", "Downloads", "NAS Storage", "Backups", "Network",
    "Outlook", "Ventilation", "Action", "Productivity"};
constexpr std::array<const char *, 4> CLOCK_STYLE_NAMES{"Weather", "Classic", "Minimal", "Air quality"};

inline std::array<uint8_t, PAGE_COUNT> migrate_legacy_order(const std::array<uint8_t, LEGACY_PAGE_COUNT> &legacy) {
  std::array<uint8_t, PAGE_COUNT> out{};
  size_t pos = 0;
  for (const auto id : legacy) {
    if (id != INFO_PAGE && pos < LEGACY_PAGE_COUNT - 1)
      out[pos++] = id;
  }
  for (uint8_t id = DOWNLOADS_PAGE; id < PAGE_COUNT; ++id)
    out[pos++] = id;
  out[pos++] = INFO_PAGE;
  return out;
}

inline std::array<uint8_t, PAGE_COUNT> migrate_v4_order(const std::array<uint8_t, V4_PAGE_COUNT> &v4) {
  std::array<uint8_t, PAGE_COUNT> out{};
  size_t pos = 0;
  for (const auto id : v4) {
    if (id != INFO_PAGE && pos < V4_PAGE_COUNT - 1)
      out[pos++] = id;
  }
  for (uint8_t id = OUTLOOK_PAGE; id < PAGE_COUNT; ++id)
    out[pos++] = id;
  out[pos++] = INFO_PAGE;
  return out;
}

inline bool migrate_v5_order(std::array<uint8_t, PAGE_COUNT> &order) {
  if (order[V5_PAGE_COUNT - 1] != INFO_PAGE) return false;
  order[V5_PAGE_COUNT - 1] = PRODUCTIVITY_PAGE;
  order[PAGE_COUNT - 1] = INFO_PAGE;
  return true;
}

inline bool is_legacy_migrated_order(const std::array<uint8_t, PAGE_COUNT> &order,
                                     std::array<uint8_t, LEGACY_PAGE_COUNT> &legacy_out) {
  if (order.back() != INFO_PAGE)
    return false;
  for (size_t i = 0; i < INFRA_PAGES + INTEL_PAGES; ++i) {
    if (order[LEGACY_PAGE_COUNT - 1 + i] != DOWNLOADS_PAGE + i)
      return false;
  }
  for (size_t i = 0; i < LEGACY_PAGE_COUNT - 1; ++i) {
    if (order[i] >= LEGACY_PAGE_COUNT || order[i] == INFO_PAGE)
      return false;
    legacy_out[i] = order[i];
  }
  legacy_out[LEGACY_PAGE_COUNT - 1] = INFO_PAGE;
  return true;
}

inline bool is_v4_migrated_order(const std::array<uint8_t, PAGE_COUNT> &order,
                                 std::array<uint8_t, V4_PAGE_COUNT> &v4_out) {
  if (order.back() != INFO_PAGE)
    return false;
  for (size_t i = 0; i < INTEL_PAGES; ++i) {
    if (order[V4_PAGE_COUNT - 1 + i] != OUTLOOK_PAGE + i)
      return false;
  }
  for (size_t i = 0; i < V4_PAGE_COUNT - 1; ++i) {
    if (order[i] >= V4_PAGE_COUNT || order[i] == INFO_PAGE)
      return false;
    v4_out[i] = order[i];
  }
  v4_out[V4_PAGE_COUNT - 1] = INFO_PAGE;
  return true;
}

struct PageSettings : UiPrefs {
  PageSettings() { this->page_mask = ALL_PAGES_V5; }
  std::array<uint8_t, PAGE_COUNT> order = DEFAULT_ORDER;
  uint32_t page_mask{ALL_PAGES_V5};
  uint32_t rotation_mask{ALL_PAGES_V5 & ~INFO_MASK};
  uint8_t style{WEATHER_CLOCK};
  uint8_t clock_fields{31};
  uint8_t bottom_row{PARTICLE_ROW};
  uint8_t battery_icon{BATTERY_AUTO};
  uint8_t productivity_mode{3};  // Always, Active, Attention, Either, Hidden
};

inline void set_style_defaults(PageSettings &p, uint8_t style) {
  constexpr uint8_t field_presets[]{31, 7, 0, 7};
  constexpr uint8_t row_presets[]{PARTICLE_ROW, CO2_ROW, NO_ROW, AQI_ROW};
  if (style > AIR_CLOCK)
    return;
  p.style = style;
  p.clock_fields = field_presets[style];
  p.bottom_row = row_presets[style];
}

inline const char *page_preset_label(uint32_t mask) {
  switch (mask) {
    case PAGE_MASK_ALL: return "Without forecast";
    case PAGE_MASK_ESSENTIAL: return "Essentials";
    case PAGE_MASK_COMPACT: return "Compact";
    case PAGE_MASK_MINIMAL: return "Minimal";
    case ALL_PAGES_V2: return "Core pages";
    case ALL_PAGES_V4: return "All pages (V4)";
    case ALL_PAGES_V5: return "All pages";
    case ALL_PAGES: return "All pages with Productivity";
    default: return "Custom (dashboard)";
  }
}

inline bool valid_wire_layout(const PageSettings &p) {
  if (p.page_mask == 0 || p.page_mask > ALL_PAGES || p.home_page >= PAGE_COUNT || p.productivity_mode > 4 ||
      !(p.page_mask & (1u << p.home_page)) || (p.rotation_mask & ~p.page_mask))
    return false;
  unsigned seen = 0;
  for (const auto page : p.order) {
    if (page >= PAGE_COUNT || (seen & (1u << page)))
      return false;
    seen |= 1u << page;
  }
  return p.style <= AIR_CLOCK && p.clock_fields <= 31 && p.bottom_row <= NO_ROW &&
         p.battery_icon <= BATTERY_HIDDEN && p.clock_24h <= 1 && p.auto_rotate <= 1 &&
         ((p.shift_interval_s >= 10 && p.shift_interval_s <= 60) || p.shift_interval_s == 120) &&
         p.dim_ratio_pct >= 10 &&
         p.dim_ratio_pct <= 60 && p.home_return_min <= 15 && p.rotate_interval_s >= 15 &&
         p.rotate_interval_s <= 300;
}

inline bool valid_page_settings(const PageSettings &p) {
  return (p.page_mask & INFO_MASK) && p.order.back() == INFO_PAGE && valid_wire_layout(p);
}

struct VisiblePages {
  std::array<uint8_t, PAGE_COUNT + CUSTOM_PAGE_SLOTS> ids{};
  uint8_t size{0};

  int index_of(int page) const {
    for (int i = 0; i < this->size; ++i) {
      if (this->ids[i] == page)
        return i;
    }
    return -1;
  }

  int next_rotation(int index, uint32_t rotation) const {
    if (this->size < 2 || (rotation & (rotation - 1)) == 0)
      return index;
    for (int offset = 1; offset < this->size; ++offset) {
      const int pos = (index + offset) % this->size;
      if (rotation & (1u << this->ids[pos]))
        return pos;
    }
    return index;
  }
};

inline VisiblePages visible_pages(const PageSettings &p) {
  VisiblePages out;
  for (const auto page : p.order) {
    if (p.page_mask & (1u << page))
      out.ids[out.size++] = page;
  }
  return out;
}

namespace page_wire {
constexpr uint8_t VERSION = 2;
constexpr unsigned PERMUTATIONS = 3628800;
using Bytes = std::array<uint8_t, 16>;

inline unsigned rank(const std::array<uint8_t, LEGACY_PAGE_COUNT> &order) {
  unsigned result = 0;
  for (unsigned i = 0; i < LEGACY_PAGE_COUNT; ++i) {
    unsigned smaller = 0;
    for (unsigned j = i + 1; j < LEGACY_PAGE_COUNT; ++j)
      smaller += order[j] < order[i];
    result = result * (LEGACY_PAGE_COUNT - i) + smaller;
  }
  return result;
}

inline std::array<uint8_t, LEGACY_PAGE_COUNT> unrank(unsigned rank_value) {
  auto result = WIRE_ORDER;
  std::array<unsigned, LEGACY_PAGE_COUNT> digits{};
  for (unsigned i = 1; i <= LEGACY_PAGE_COUNT; ++i) {
    digits[LEGACY_PAGE_COUNT - i] = rank_value % i;
    rank_value /= i;
  }
  for (unsigned i = 0; i < LEGACY_PAGE_COUNT; ++i) {
    const auto selected = result[i + digits[i]];
    for (unsigned j = i + digits[i]; j > i; --j)
      result[j] = result[j - 1];
    result[i] = selected;
  }
  return result;
}

inline uint16_t checksum(const Bytes &bytes) {
  uint16_t crc = 0xffff;
  for (unsigned i = 0; i < 14; ++i) {
    crc ^= static_cast<uint16_t>(bytes[i]) << 8;
    for (unsigned bit = 0; bit < 8; ++bit)
      crc = static_cast<uint16_t>((crc << 1) ^ (crc & 0x8000 ? 0x1021 : 0));
  }
  return crc;
}

// The first 24 bits hold the magic and version. The last 16 bits hold the CRC.
inline void put(Bytes &bytes, unsigned &at, unsigned n, unsigned value) {
  for (unsigned i = 0; i < n; ++i, ++at)
    bytes[at / 8] |= ((value >> i) & 1u) << (at % 8);
}
inline unsigned get(const Bytes &bytes, unsigned &at, unsigned n) {
  unsigned result = 0;
  for (unsigned i = 0; i < n; ++i, ++at)
    result |= ((bytes[at / 8] >> (at % 8)) & 1u) << i;
  return result;
}
}  // namespace page_wire

inline UiPrefs encode_page_settings(const PageSettings &p) {
  using namespace page_wire;
  std::array<uint8_t, LEGACY_PAGE_COUNT> legacy_order{};
  if (!valid_page_settings(p) || (p.page_mask & (CONDITIONAL_INFRA_MASK | CONDITIONAL_INTEL_MASK)) ||
      (p.rotation_mask & (CONDITIONAL_INFRA_MASK | CONDITIONAL_INTEL_MASK)) || p.home_page >= LEGACY_PAGE_COUNT ||
      !is_legacy_migrated_order(p.order, legacy_order))
    return UiPrefs{};
  Bytes bytes{0x49, 0x55, VERSION};
  unsigned at = 24;
  put(bytes, at, 1, p.clock_24h);
  put(bytes, at, 6, p.shift_interval_s);
  put(bytes, at, 6, p.dim_ratio_pct);
  put(bytes, at, 4, p.home_page);
  put(bytes, at, 4, p.home_return_min);
  put(bytes, at, 1, p.auto_rotate);
  put(bytes, at, 9, p.rotate_interval_s);
  put(bytes, at, 10, p.page_mask);
  put(bytes, at, 22, rank(legacy_order));
  put(bytes, at, 10, p.rotation_mask);
  put(bytes, at, 2, p.style);
  put(bytes, at, 5, p.clock_fields);
  put(bytes, at, 2, p.bottom_row);
  put(bytes, at, 2, p.battery_icon);
  const auto crc = checksum(bytes);
  bytes[14] = crc & 0xff;
  bytes[15] = crc >> 8;
  UiPrefs wire;
  static_assert(sizeof(wire) == sizeof(bytes));
  std::memcpy(static_cast<void *>(&wire), bytes.data(), bytes.size());
  return wire;
}

inline bool try_decode_page_settings(const UiPrefs &wire, PageSettings &out) {
  using namespace page_wire;
  PageSettings p;
  if (wire.magic == UI_PREFS_MAGIC && wire.version == UI_PREFS_VERSION) {
    static_cast<UiPrefs &>(p) = sanitize_ui_prefs(wire);
    p.page_mask = (uint32_t(static_cast<const UiPrefs &>(p).page_mask) & PAGE_MASK_ALL) | INFO_MASK;
    p.rotation_mask = p.page_mask & ~INFO_MASK;
    out = p;
    return true;
  }
  Bytes bytes{};
  std::memcpy(bytes.data(), &wire, bytes.size());
  if (bytes[0] != 0x49 || bytes[1] != 0x55 || bytes[2] != VERSION ||
      checksum(bytes) != (unsigned(bytes[15]) << 8 | bytes[14]))
    return false;
  unsigned at = 24;
  p.clock_24h = get(bytes, at, 1);
  p.shift_interval_s = get(bytes, at, 6);
  p.dim_ratio_pct = get(bytes, at, 6);
  p.home_page = get(bytes, at, 4);
  p.home_return_min = get(bytes, at, 4);
  p.auto_rotate = get(bytes, at, 1);
  p.rotate_interval_s = get(bytes, at, 9);
  p.page_mask = get(bytes, at, 10);
  const unsigned rank_value = get(bytes, at, 22);
  if (rank_value >= PERMUTATIONS)
    return false;
  const auto legacy_order = unrank(rank_value);
  p.order = migrate_legacy_order(legacy_order);
  p.rotation_mask = get(bytes, at, 10);
  p.style = get(bytes, at, 2);
  p.clock_fields = get(bytes, at, 5);
  p.bottom_row = get(bytes, at, 2);
  p.battery_icon = get(bytes, at, 2);
  if (!valid_wire_layout(p))
    return false;
  p.page_mask |= INFO_MASK;
  out = p;
  return true;
}

inline PageSettings decode_page_settings(const UiPrefs &wire) {
  PageSettings out;
  try_decode_page_settings(wire, out);
  return out;
}

inline UiPrefs save_page_settings(const PageSettings &p) {
  std::array<uint8_t, LEGACY_PAGE_COUNT> legacy_order{};
  if (valid_page_settings(p) && p.home_page < 9 && p.page_mask <= PAGE_MASK_ALL &&
      is_legacy_migrated_order(p.order, legacy_order) &&
      legacy_order == std::array<uint8_t, LEGACY_PAGE_COUNT>{0, 1, 9, 2, 3, 4, 5, 6, 7, 8} &&
      p.rotation_mask == (p.page_mask & ~INFO_MASK) &&
      p.style == WEATHER_CLOCK && p.clock_fields == 31 && p.bottom_row == PARTICLE_ROW &&
      p.battery_icon == BATTERY_AUTO) {
    UiPrefs legacy = p;
    legacy.magic = UI_PREFS_MAGIC;
    legacy.version = UI_PREFS_VERSION;
    legacy.page_mask = static_cast<uint16_t>(p.page_mask);
    return legacy;
  }
  return encode_page_settings(p);
}

}  // namespace esphome::cgdn1_display
