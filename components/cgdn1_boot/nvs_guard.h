#pragma once
// Pure C++ NVS and flash-partition destruction-protection policy for the Qingping CGDN1.
// No ESPHome / ESP-IDF includes so host tests can verify every rule directly.
//
// Stock 4.8.5 stores Wi-Fi/MQTT settings ("cleargrass") and HomeKit pairing/setup
// data (setup_code, setup_payload, acc_id, ltpka, ltska) in the default 16 KB
// `nvs` partition at 0x9000, stock config_store + factory record (lcd_id) in
// `test` low (0x3D0000..0x3D2FFF), and HomeKit `hap_setup` in `factory_nvs` at
// 0x3F3000.
//
// In ESP-IDF 5.5.6, nvs_flash_init() itself can write/erase flash via
// Page::mLoadEntryTable(), PageManager::load() (duplicate/FREEING recovery), and
// Storage::init() (eraseMismatchedBlobIndexes/eraseOrphanDataBlobs). Therefore:
//  1. All builds block nvs_flash_erase*() on stock NVS partitions and block
//     esp_partition_write*/erase_range on immutable stock data regions.
//  2. Zero-write Trial mode (nvs_read_only) additionally blocks nvs_flash_init*(),
//     nvs_open*(), and ALL esp_partition_write*/erase_range calls overlapping
//     `nvs` (0x9000+0x4000) while preserving `otadata` (0xD000+0x2000) writes
//     required for trial slot switching.
//  3. Stock-preservation mode (preserve_stock) additionally blocks ALL writes
//     and erases overlapping `ota_0` (0x10000+0x1E0000) and `ota_1`
//     (0x1F0000+0x1E0000) so stock firmware in the other slot cannot be overwritten.

#include <cstddef>
#include <cstdint>
#include <cstring>

namespace cgdn1_nvs {

struct FlashRange {
  uint32_t start;
  uint32_t size;
};

// Default stock NVS partition (Wi-Fi/cleargrass + HomeKit pairing).
static constexpr FlashRange NVS_DEFAULT_RANGE = {0x009000u, 0x004000u};

// OTA selection data partition: MUST stay writable for trial_mode and boot_other_slot().
static constexpr FlashRange OTADATA_RANGE = {0x00D000u, 0x002000u};

// Stock OTA app slots (blocked from writes/erases when preserve_stock is enabled).
static constexpr FlashRange OTA_APP_RANGES[] = {
    {0x010000u, 0x1E0000u},  // ota_0
    {0x1F0000u, 0x1E0000u},  // ota_1
};

// Immutable stock data regions that ESPHome must NEVER write or erase in any mode.
static constexpr FlashRange IMMUTABLE_STOCK_RANGES[] = {
    {0x3D0000u, 0x003000u},  // test low: stock config_store A/B + 0x3D2000 factory record (lcd_id)
    {0x3F3000u, 0x004000u},  // factory_nvs: HomeKit hap_setup
    {0x3F7000u, 0x001000u},  // nvs_keys: stock NVS encryption keys
    {0x3F8000u, 0x004000u},  // minvs: MiIO NVS
};

// Complete set of stock NVS/factory flash regions protected from NVS erasure and
// from all writes/erases in zero-write Trial mode.
static constexpr FlashRange PROTECTED_RANGES[] = {
    {0x009000u, 0x004000u},  // nvs
    {0x3D0000u, 0x003000u},  // test low
    {0x3F3000u, 0x004000u},  // factory_nvs
    {0x3F7000u, 0x001000u},  // nvs_keys
    {0x3F8000u, 0x004000u},  // minvs
};

static constexpr const char *PROTECTED_NAMES[] = {
    "nvs",
    "factory_nvs",
    "nvs_keys",
    "minvs",
};

// ESP-IDF NVS page geometry (v2 format, 4096 B sector = 126 * 32 B entries; 1 page reserved for GC).
static constexpr size_t NVS_ENTRIES_PER_PAGE = 126;
static constexpr size_t DEFAULT_MIN_FREE_ENTRIES_FOR_WRITES = 120;

inline bool ranges_overlap(uint32_t a_start, uint32_t a_size, uint32_t b_start, uint32_t b_size) {
  if (a_size == 0 || b_size == 0)
    return false;
  const uint64_t a_end = static_cast<uint64_t>(a_start) + static_cast<uint64_t>(a_size);
  const uint64_t b_end = static_cast<uint64_t>(b_start) + static_cast<uint64_t>(b_size);
  return static_cast<uint64_t>(a_start) < b_end && static_cast<uint64_t>(b_start) < a_end;
}

inline bool is_protected_partition_name(const char *part_name) {
  if (part_name == nullptr || part_name[0] == '\0')
    return true;
  for (const char *p : PROTECTED_NAMES) {
    if (std::strcmp(part_name, p) == 0)
      return true;
  }
  return false;
}

inline bool is_immutable_stock_range(uint32_t address, uint32_t size) {
  for (const auto &r : IMMUTABLE_STOCK_RANGES) {
    if (ranges_overlap(address, size, r.start, r.size))
      return true;
  }
  return false;
}

inline bool is_protected_flash_range(uint32_t address, uint32_t size) {
  for (const auto &r : PROTECTED_RANGES) {
    if (ranges_overlap(address, size, r.start, r.size))
      return true;
  }
  return false;
}

inline bool is_ota_app_range(uint32_t address, uint32_t size) {
  for (const auto &r : OTA_APP_RANGES) {
    if (ranges_overlap(address, size, r.start, r.size))
      return true;
  }
  return false;
}

inline bool should_block_nvs_erase_name(const char *part_name) {
  return is_protected_partition_name(part_name);
}

inline bool should_block_nvs_erase_ptr(const char *part_name, uint32_t address, uint32_t size) {
  return is_protected_partition_name(part_name) || is_protected_flash_range(address, size);
}

inline bool should_block_nvs_init_name(bool read_only_mode, const char *part_name) {
  return read_only_mode && is_protected_partition_name(part_name);
}

inline bool should_block_nvs_init_ptr(bool read_only_mode, const char *part_name, uint32_t address, uint32_t size) {
  return read_only_mode && (is_protected_partition_name(part_name) || is_protected_flash_range(address, size));
}

inline bool should_block_nvs_open(bool read_only_mode, const char *part_name, bool is_readwrite) {
  return read_only_mode && is_readwrite && is_protected_partition_name(part_name);
}

// Partition-layer write/erase guard (covers esp_partition_write, esp_partition_write_raw,
// and esp_partition_erase_range). Never blocks otadata (0xD000+0x2000).
inline bool should_block_partition_mutation(bool nvs_read_only, bool preserve_stock, const char *part_name,
                                            uint32_t phys_address, uint32_t size) {
  if (is_immutable_stock_range(phys_address, size))
    return true;
  if (part_name != nullptr &&
      (std::strcmp(part_name, "factory_nvs") == 0 || std::strcmp(part_name, "nvs_keys") == 0 ||
       std::strcmp(part_name, "minvs") == 0)) {
    return true;
  }
  if (nvs_read_only) {
    if (is_protected_partition_name(part_name) ||
        ranges_overlap(phys_address, size, NVS_DEFAULT_RANGE.start, NVS_DEFAULT_RANGE.size)) {
      return true;
    }
  }
  if (preserve_stock) {
    if (is_ota_app_range(phys_address, size))
      return true;
    if (part_name != nullptr &&
        (std::strcmp(part_name, "ota_0") == 0 || std::strcmp(part_name, "ota_1") == 0)) {
      return true;
    }
  }
  return false;
}

struct CapacityAssessment {
  size_t used_entries{0};
  size_t free_entries{0};
  size_t available_entries{0};
  size_t total_entries{0};
  size_t namespace_count{0};
  size_t active_pages{0};
  size_t full_pages{0};
  size_t freeing_pages{0};
  size_t empty_pages{0};
  size_t corrupt_pages{0};
  size_t incompatible_pages{0};
  bool valid{false};

  bool has_anomalies() const {
    return this->corrupt_pages > 0 || this->freeing_pages > 0 || this->incompatible_pages > 0;
  }

  // True when enough headroom exists after ESP-IDF's 1-page GC reserve to safely
  // write ESPHome preferences without risking ESP_ERR_NVS_NO_FREE_PAGES.
  bool safe_for_esphome_writes(size_t min_available = DEFAULT_MIN_FREE_ENTRIES_FOR_WRITES) const {
    return this->valid && !this->has_anomalies() && this->available_entries >= min_available;
  }

  const char *status_label(size_t min_available = DEFAULT_MIN_FREE_ENTRIES_FOR_WRITES) const {
    if (!this->valid || this->has_anomalies())
      return "ANOMALY";
    return this->available_entries >= min_available ? "OK" : "LOW";
  }
};

}  // namespace cgdn1_nvs
