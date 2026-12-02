#include "nvs_guard.h"

#ifdef USE_ESP32
#include "esphome/core/defines.h"
#include <atomic>
#include "esp_err.h"
#include "esp_log.h"
#include "esp_partition.h"
#include "nvs.h"
#include "nvs_flash.h"

namespace esphome {
namespace cgdn1_boot {

static const char *const NVS_GUARD_TAG = "cgdn1_nvs_guard";
static std::atomic<uint32_t> s_erase_blocked{0};
static std::atomic<uint32_t> s_rw_open_blocked{0};
static std::atomic<uint32_t> s_init_blocked{0};
static std::atomic<uint32_t> s_flash_write_blocked{0};

uint32_t nvs_guard_erase_blocked_count() { return s_erase_blocked.load(std::memory_order_relaxed); }
uint32_t nvs_guard_rw_open_blocked_count() { return s_rw_open_blocked.load(std::memory_order_relaxed); }
uint32_t nvs_guard_init_blocked_count() { return s_init_blocked.load(std::memory_order_relaxed); }
uint32_t nvs_guard_flash_write_blocked_count() { return s_flash_write_blocked.load(std::memory_order_relaxed); }

static constexpr bool kNvsReadOnly =
#ifdef CGDN1_NVS_READ_ONLY
    true;
#else
    false;
#endif

static constexpr bool kPreserveStock =
#ifdef CGDN1_PRESERVE_STOCK
    true;
#else
    false;
#endif

}  // namespace cgdn1_boot
}  // namespace esphome

extern "C" {

// ---------------------------------------------------------------------------
// Layer 1: Always-active NVS erase API wrappers
// ---------------------------------------------------------------------------
esp_err_t __real_nvs_flash_erase(void);
esp_err_t __real_nvs_flash_erase_partition(const char *part_name);
esp_err_t __real_nvs_flash_erase_partition_ptr(const esp_partition_t *partition);

esp_err_t __wrap_nvs_flash_erase(void) {
  esphome::cgdn1_boot::s_erase_blocked.fetch_add(1, std::memory_order_relaxed);
  ESP_EARLY_LOGE(esphome::cgdn1_boot::NVS_GUARD_TAG,
                 "BLOCKED nvs_flash_erase() on default partition (preserving stock/HomeKit NVS)");
  return ESP_ERR_NOT_ALLOWED;
}

esp_err_t __wrap_nvs_flash_erase_partition(const char *part_name) {
  if (cgdn1_nvs::should_block_nvs_erase_name(part_name)) {
    esphome::cgdn1_boot::s_erase_blocked.fetch_add(1, std::memory_order_relaxed);
    ESP_EARLY_LOGE(esphome::cgdn1_boot::NVS_GUARD_TAG,
                   "BLOCKED nvs_flash_erase_partition('%s') (protected stock partition)",
                   part_name != nullptr ? part_name : "<null>");
    return ESP_ERR_NOT_ALLOWED;
  }
  return __real_nvs_flash_erase_partition(part_name);
}

esp_err_t __wrap_nvs_flash_erase_partition_ptr(const esp_partition_t *partition) {
  if (partition == nullptr ||
      cgdn1_nvs::should_block_nvs_erase_ptr(partition->label, partition->address, partition->size)) {
    esphome::cgdn1_boot::s_erase_blocked.fetch_add(1, std::memory_order_relaxed);
    ESP_EARLY_LOGE(esphome::cgdn1_boot::NVS_GUARD_TAG,
                   "BLOCKED nvs_flash_erase_partition_ptr('%s' @ 0x%06" PRIX32 "+0x%" PRIX32 ")",
                   partition != nullptr ? partition->label : "<null>",
                   partition != nullptr ? partition->address : 0u,
                   partition != nullptr ? partition->size : 0u);
    return ESP_ERR_NOT_ALLOWED;
  }
  return __real_nvs_flash_erase_partition_ptr(partition);
}

// ---------------------------------------------------------------------------
// Layer 2: Partition-boundary flash write/erase wrappers (libesp_partition.a)
// Intercepts EVERY cross-TU write/erase from nvs_flash, app_update, and app code
// while preserving otadata (0xD000+0x2000) writes required for slot switching.
// ---------------------------------------------------------------------------
esp_err_t __real_esp_partition_write(const esp_partition_t *partition, size_t dst_offset, const void *src, size_t size);
esp_err_t __real_esp_partition_write_raw(const esp_partition_t *partition, size_t dst_offset, const void *src,
                                         size_t size);
esp_err_t __real_esp_partition_erase_range(const esp_partition_t *partition, size_t offset, size_t size);

static bool check_partition_mutation_blocked(const char *op, const esp_partition_t *partition, size_t offset,
                                             size_t size) {
  if (partition == nullptr)
    return false;
  const uint32_t phys = partition->address + static_cast<uint32_t>(offset);
  if (cgdn1_nvs::should_block_partition_mutation(esphome::cgdn1_boot::kNvsReadOnly,
                                                 esphome::cgdn1_boot::kPreserveStock, partition->label, phys,
                                                 static_cast<uint32_t>(size))) {
    esphome::cgdn1_boot::s_flash_write_blocked.fetch_add(1, std::memory_order_relaxed);
    ESP_EARLY_LOGE(esphome::cgdn1_boot::NVS_GUARD_TAG,
                   "BLOCKED %s('%s' @ 0x%06" PRIX32 "+0x%X) by CGDN1 flash guard", op, partition->label, phys,
                   static_cast<unsigned>(size));
    return true;
  }
  return false;
}

esp_err_t __wrap_esp_partition_write(const esp_partition_t *partition, size_t dst_offset, const void *src,
                                     size_t size) {
  if (check_partition_mutation_blocked("esp_partition_write", partition, dst_offset, size))
    return ESP_ERR_NOT_ALLOWED;
  return __real_esp_partition_write(partition, dst_offset, src, size);
}

esp_err_t __wrap_esp_partition_write_raw(const esp_partition_t *partition, size_t dst_offset, const void *src,
                                         size_t size) {
  if (check_partition_mutation_blocked("esp_partition_write_raw", partition, dst_offset, size))
    return ESP_ERR_NOT_ALLOWED;
  return __real_esp_partition_write_raw(partition, dst_offset, src, size);
}

esp_err_t __wrap_esp_partition_erase_range(const esp_partition_t *partition, size_t offset, size_t size) {
  if (check_partition_mutation_blocked("esp_partition_erase_range", partition, offset, size))
    return ESP_ERR_NOT_ALLOWED;
  return __real_esp_partition_erase_range(partition, offset, size);
}

// ---------------------------------------------------------------------------
// Layer 3: Zero-write Trial NVS init & open wrappers (CGDN1_NVS_READ_ONLY)
// Prevents nvs_flash_init() from ever mounting stock `nvs` (blocking
// Page::mLoadEntryTable, PageManager::load duplicate/FREEING recovery, and
// Storage::init orphan/mismatched blob cleanup). Diagnostics use RawNvsScanner
// via esp_partition_read_raw() instead.
// ---------------------------------------------------------------------------
#ifdef CGDN1_NVS_READ_ONLY
esp_err_t __real_nvs_flash_init(void);
esp_err_t __real_nvs_flash_init_partition(const char *part_name);
esp_err_t __real_nvs_flash_init_partition_ptr(const esp_partition_t *partition);
esp_err_t __real_nvs_open(const char *namespace_name, nvs_open_mode_t open_mode, nvs_handle_t *out_handle);
esp_err_t __real_nvs_open_from_partition(const char *part_name, const char *namespace_name, nvs_open_mode_t open_mode,
                                         nvs_handle_t *out_handle);

esp_err_t __wrap_nvs_flash_init(void) {
  esphome::cgdn1_boot::s_init_blocked.fetch_add(1, std::memory_order_relaxed);
  ESP_EARLY_LOGW(esphome::cgdn1_boot::NVS_GUARD_TAG,
                 "BLOCKED nvs_flash_init() in zero-write trial mode (preventing IDF init/recovery writes)");
  return ESP_ERR_NVS_READ_ONLY;
}

esp_err_t __wrap_nvs_flash_init_partition(const char *part_name) {
  if (cgdn1_nvs::should_block_nvs_init_name(true, part_name)) {
    esphome::cgdn1_boot::s_init_blocked.fetch_add(1, std::memory_order_relaxed);
    ESP_EARLY_LOGW(esphome::cgdn1_boot::NVS_GUARD_TAG,
                   "BLOCKED nvs_flash_init_partition('%s') in zero-write trial mode",
                   part_name != nullptr ? part_name : "<null>");
    return ESP_ERR_NVS_READ_ONLY;
  }
  return __real_nvs_flash_init_partition(part_name);
}

esp_err_t __wrap_nvs_flash_init_partition_ptr(const esp_partition_t *partition) {
  if (partition == nullptr ||
      cgdn1_nvs::should_block_nvs_init_ptr(true, partition->label, partition->address, partition->size)) {
    esphome::cgdn1_boot::s_init_blocked.fetch_add(1, std::memory_order_relaxed);
    ESP_EARLY_LOGW(esphome::cgdn1_boot::NVS_GUARD_TAG,
                   "BLOCKED nvs_flash_init_partition_ptr('%s') in zero-write trial mode",
                   partition != nullptr ? partition->label : "<null>");
    return ESP_ERR_NVS_READ_ONLY;
  }
  return __real_nvs_flash_init_partition_ptr(partition);
}

esp_err_t __wrap_nvs_open(const char *namespace_name, nvs_open_mode_t open_mode, nvs_handle_t *out_handle) {
  if (cgdn1_nvs::should_block_nvs_open(true, NVS_DEFAULT_PART_NAME, open_mode == NVS_READWRITE)) {
    esphome::cgdn1_boot::s_rw_open_blocked.fetch_add(1, std::memory_order_relaxed);
    if (out_handle != nullptr)
      *out_handle = 0;
    ESP_EARLY_LOGW(esphome::cgdn1_boot::NVS_GUARD_TAG,
                   "BLOCKED NVS_READWRITE open('%s') in zero-write trial mode",
                   namespace_name != nullptr ? namespace_name : "<null>");
    return ESP_ERR_NVS_READ_ONLY;
  }
  return __real_nvs_open(namespace_name, open_mode, out_handle);
}

esp_err_t __wrap_nvs_open_from_partition(const char *part_name, const char *namespace_name, nvs_open_mode_t open_mode,
                                         nvs_handle_t *out_handle) {
  if (cgdn1_nvs::should_block_nvs_open(true, part_name, open_mode == NVS_READWRITE)) {
    esphome::cgdn1_boot::s_rw_open_blocked.fetch_add(1, std::memory_order_relaxed);
    if (out_handle != nullptr)
      *out_handle = 0;
    ESP_EARLY_LOGW(esphome::cgdn1_boot::NVS_GUARD_TAG,
                   "BLOCKED NVS_READWRITE open_from_partition('%s', '%s') in zero-write trial mode",
                   part_name != nullptr ? part_name : "<null>",
                   namespace_name != nullptr ? namespace_name : "<null>");
    return ESP_ERR_NVS_READ_ONLY;
  }
  return __real_nvs_open_from_partition(part_name, namespace_name, open_mode, out_handle);
}
#endif  // CGDN1_NVS_READ_ONLY

}  // extern "C"
#endif  // USE_ESP32
