#pragma once
// Pure C++ read-only raw NVS v2 partition scanner for CGDN1 diagnostics.
// No ESP-IDF or ESPHome includes so host C++ tests can verify every edge case
// directly against synthetic NVS images (healthy, full, corrupt, freeing, blank,
// incompatible version).
//
// Security & safety guarantees:
//  - Strictly read-only: parses raw 4096-byte sectors without ever calling
//    nvs_flash_init(), nvs_open(), PageManager::load(), or Storage::init().
//  - Never performs flash writes, erases, duplicate cleanup, GC, or recovery.
//  - Never copies, stores, or exposes any namespace names, key names, or values
//    (counts only structural entry states and nsIndex==0/U8 namespace headers).

#include <cstddef>
#include <cstdint>

namespace cgdn1_nvs {

static constexpr size_t RAW_SECTOR_SIZE = 4096u;
static constexpr size_t RAW_HEADER_OFFSET = 0u;
static constexpr size_t RAW_BITMAP_OFFSET = 32u;
static constexpr size_t RAW_DATA_OFFSET = 64u;
static constexpr size_t RAW_ENTRY_SIZE = 32u;
static constexpr size_t RAW_ENTRIES_PER_PAGE = 126u;

static constexpr uint32_t PAGE_STATE_UNINITIALIZED = 0xFFFFFFFFu;
static constexpr uint32_t PAGE_STATE_ACTIVE = 0xFFFFFFFEu;
static constexpr uint32_t PAGE_STATE_FULL = 0xFFFFFFFCu;
static constexpr uint32_t PAGE_STATE_FREEING = 0xFFFFFFF8u;
static constexpr uint32_t PAGE_STATE_CORRUPT = 0xFFFFFFF0u;

static constexpr uint8_t ENTRY_STATE_ERASED = 0x0u;
static constexpr uint8_t ENTRY_STATE_ILLEGAL = 0x1u;
static constexpr uint8_t ENTRY_STATE_WRITTEN = 0x2u;
static constexpr uint8_t ENTRY_STATE_EMPTY = 0x3u;

static constexpr uint8_t NVS_V2_VERSION = 0xFEu;
static constexpr uint8_t NVS_NS_INDEX = 0x00u;
static constexpr uint8_t NVS_ITEM_TYPE_U8 = 0x01u;

// Matches ESP-IDF's esp_rom_crc32_le(init, buf, len) (inverted-in, inverted-out
// reflected IEEE 802.3 CRC-32). Page::Header::calculateCrc32() calls it with
// init = 0xFFFFFFFF over bytes [4..28) (mSeqNumber..mReserved).
inline uint32_t rom_crc32_le(uint32_t init, const uint8_t *buf, size_t len) {
  uint32_t crc = ~init;
  for (size_t i = 0; i < len; ++i) {
    crc ^= buf[i];
    for (int b = 0; b < 8; ++b) {
      crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
    }
  }
  return ~crc;
}

inline uint32_t read_u32_le(const uint8_t *p) {
  return static_cast<uint32_t>(p[0]) | (static_cast<uint32_t>(p[1]) << 8) |
         (static_cast<uint32_t>(p[2]) << 16) | (static_cast<uint32_t>(p[3]) << 24);
}

struct RawScanStats {
  size_t sectors_scanned{0};
  size_t active_pages{0};
  size_t full_pages{0};
  size_t freeing_pages{0};
  size_t empty_pages{0};
  size_t corrupt_pages{0};
  size_t incompatible_pages{0};

  size_t used_entries{0};
  size_t free_entries{0};
  size_t available_entries{0};
  size_t total_entries{0};
  size_t namespace_count{0};
  bool valid{false};

  bool has_anomalies() const {
    return this->corrupt_pages > 0 || this->freeing_pages > 0 || this->incompatible_pages > 0;
  }
};

class RawNvsScanner {
 public:
  void reset() { this->stats_ = {}; }

  // Feed one 4096-byte raw NVS sector read via esp_partition_read_raw().
  void feed_sector(const uint8_t sector[RAW_SECTOR_SIZE]) {
    this->stats_.sectors_scanned++;
    this->stats_.total_entries += RAW_ENTRIES_PER_PAGE;

    const uint32_t state = read_u32_le(sector + RAW_HEADER_OFFSET);
    if (state == PAGE_STATE_UNINITIALIZED) {
      bool all_ff = true;
      for (size_t i = 0; i < RAW_SECTOR_SIZE; ++i) {
        if (sector[i] != 0xFFu) {
          all_ff = false;
          break;
        }
      }
      if (all_ff) {
        this->stats_.empty_pages++;
      } else {
        this->stats_.corrupt_pages++;
      }
      this->stats_.free_entries += RAW_ENTRIES_PER_PAGE;
      return;
    }

    const uint32_t stored_crc = read_u32_le(sector + 28u);
    const uint32_t calc_crc = rom_crc32_le(0xFFFFFFFFu, sector + 4u, 24u);
    if (stored_crc != calc_crc) {
      this->stats_.corrupt_pages++;
      this->stats_.free_entries += RAW_ENTRIES_PER_PAGE;
      return;
    }

    const uint8_t ver = sector[8u];
    if (ver < NVS_V2_VERSION) {
      this->stats_.incompatible_pages++;
      return;
    }

    if (state == PAGE_STATE_ACTIVE) {
      this->stats_.active_pages++;
    } else if (state == PAGE_STATE_FULL) {
      this->stats_.full_pages++;
    } else if (state == PAGE_STATE_FREEING) {
      this->stats_.freeing_pages++;
    } else {
      this->stats_.corrupt_pages++;
      this->stats_.free_entries += RAW_ENTRIES_PER_PAGE;
      return;
    }

    // Count written entries from the 32-byte 2-bit-per-entry bitmap (offset 32).
    // For written entries, check only structural metadata bytes [0] (nsIndex) and
    // [1] (datatype) to count namespaces without ever reading key names or values.
    size_t page_used = 0;
    const uint8_t *bitmap = sector + RAW_BITMAP_OFFSET;
    for (size_t idx = 0; idx < RAW_ENTRIES_PER_PAGE; ++idx) {
      const uint32_t word = read_u32_le(bitmap + (idx / 16u) * 4u);
      const uint8_t estate = static_cast<uint8_t>((word >> ((idx % 16u) * 2u)) & 0x3u);
      if (estate == ENTRY_STATE_WRITTEN) {
        page_used++;
        const uint8_t *entry = sector + RAW_DATA_OFFSET + idx * RAW_ENTRY_SIZE;
        if (entry[0] == NVS_NS_INDEX && entry[1] == NVS_ITEM_TYPE_U8) {
          this->stats_.namespace_count++;
        }
      }
    }

    this->stats_.used_entries += page_used;
    this->stats_.free_entries += (RAW_ENTRIES_PER_PAGE - page_used);
  }

  RawScanStats finish() {
    this->stats_.valid = this->stats_.sectors_scanned > 0;
    if (this->stats_.incompatible_pages > 0) {
      this->stats_.available_entries = 0;
    } else {
      this->stats_.available_entries =
          this->stats_.free_entries >= RAW_ENTRIES_PER_PAGE ? this->stats_.free_entries - RAW_ENTRIES_PER_PAGE : 0u;
    }
    return this->stats_;
  }

 private:
  RawScanStats stats_{};
};

inline RawScanStats scan_raw_partition(const uint8_t *data, size_t len) {
  RawNvsScanner scanner;
  if (data == nullptr || len < RAW_SECTOR_SIZE) {
    return scanner.finish();
  }
  const size_t sectors = len / RAW_SECTOR_SIZE;
  for (size_t s = 0; s < sectors; ++s) {
    scanner.feed_sector(data + s * RAW_SECTOR_SIZE);
  }
  return scanner.finish();
}

}  // namespace cgdn1_nvs
