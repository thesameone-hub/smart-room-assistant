#include "cgdn1_boot.h"
#include <cmath>
#include <cstdio>
#include <cstring>
#include <memory>
#include "driver/gpio.h"
#ifdef CGDN1_SENSOR_BUS_RECOVERY
#include "driver/i2c_master.h"
#endif
#include "esp_app_desc.h"
#include "esp_err.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_partition.h"
#include "esp_system.h"
#ifndef CGDN1_NVS_READ_ONLY
#include "nvs.h"
#include "nvs_flash.h"
#endif
#include "esphome/core/application.h"
#include "esphome/core/hal.h"

#ifdef CGDN1_FLASH_LOG
#include "esp_heap_caps.h"
#include "esp_timer.h"
#include "freertos/task.h"
#ifndef USE_LOGGER
#error "cgdn1_boot flash_log needs the logger component"
#endif
#include "esphome/components/logger/logger.h"
#ifdef USE_WIFI
#include "esp_wifi.h"
#include "esphome/components/wifi/wifi_component.h"
#endif
#endif

// SAFETY CRITICAL: GPIO23 is the board power-hold latch. If it is not driven
// HIGH early the device powers itself off, and recovering needs the UART inside the case.
// Nothing in this file may drive GPIO23 low, with TWO deliberate exceptions:
//  1. Back-button long-press power-off (power_off_long_press() / power_loop_()).
//  2. Opt-in low-battery runtime cutoff (`low_battery_cutoff: true`, disabled in
//     trial mode).

namespace esphome {
namespace cgdn1_boot {

static const char *const TAG = "cgdn1_boot";

#ifdef CGDN1_TRIAL_MODE
static esp_err_t s_mark_err = ESP_ERR_INVALID_STATE;
#endif

static void drive_high(gpio_num_t pin) {
  gpio_set_level(pin, 1);
  gpio_config_t cfg = {};
  cfg.pin_bit_mask = 1ULL << pin;
  cfg.mode = GPIO_MODE_OUTPUT;
  cfg.pull_up_en = GPIO_PULLUP_DISABLE;
  cfg.pull_down_en = GPIO_PULLDOWN_DISABLE;
  cfg.intr_type = GPIO_INTR_DISABLE;
  gpio_config(&cfg);
  gpio_set_level(pin, 1);
}

static void apply_power_latch_hold() {
#ifdef CGDN1_HOLD_POWER_LATCH
  gpio_hold_en(GPIO_NUM_23);
#else
  gpio_hold_dis(GPIO_NUM_23);
#endif
}

__attribute__((constructor(101))) static void cgdn1_power_latch() {
  drive_high(GPIO_NUM_23);  // power-hold
  apply_power_latch_hold();
  drive_high(GPIO_NUM_13);
  drive_high(GPIO_NUM_18);

#ifdef CGDN1_TRIAL_MODE
  // Trial policy: mark the other OTA slot (stock 4.8.5) as next boot on every boot.
  // Writes only `otadata` (0xD000+0x2000), which is explicitly permitted by nvs_guard.
  s_mark_err = esp_ota_set_boot_partition(esp_ota_get_next_update_partition(nullptr));
  if (s_mark_err != ESP_OK) {
    ESP_EARLY_LOGE(TAG, "trial mark failed: %s", esp_err_to_name(s_mark_err));
  }
#endif
}

static constexpr gpio_num_t BUTTON_PIN = GPIO_NUM_36;
static constexpr gpio_num_t CHARGE_PIN = GPIO_NUM_34;
static constexpr uint32_t ARM_MIN_UPTIME_MS = 5000;
static constexpr uint32_t ARM_RELEASED_MS = 200;
static constexpr uint32_t DISARMED_NOTE_MS = 30000;
static constexpr uint32_t RAIL_SETTLE_MS = 300;
static constexpr uint32_t RELEASE_STABLE_MS = 100;
static constexpr uint32_t FALLBACK_MS = 10000;

static void config_input(gpio_num_t pin) {
  gpio_config_t cfg = {};
  cfg.pin_bit_mask = 1ULL << pin;
  cfg.mode = GPIO_MODE_INPUT;
  cfg.pull_up_en = GPIO_PULLUP_DISABLE;
  cfg.pull_down_en = GPIO_PULLDOWN_DISABLE;
  cfg.intr_type = GPIO_INTR_DISABLE;
  gpio_config(&cfg);
}

static bool on_usb_power() { return gpio_get_level(CHARGE_PIN) == 0; }

static std::string describe_slot(const esp_partition_t *part) {
  if (part == nullptr)
    return "none";
  esp_app_desc_t desc = {};
  const esp_err_t err = esp_ota_get_partition_description(part, &desc);
  char buf[120];
  if (err == ESP_OK) {
    snprintf(buf, sizeof(buf), "%s: %.24s %.20s (elf %02x%02x%02x%02x)", part->label, desc.project_name, desc.version,
             desc.app_elf_sha256[0], desc.app_elf_sha256[1], desc.app_elf_sha256[2], desc.app_elf_sha256[3]);
  } else {
    snprintf(buf, sizeof(buf), "%s: unreadable (%s)", part->label, esp_err_to_name(err));
  }
  return std::string(buf);
}

void Cgdn1Boot::setup() {
  drive_high(GPIO_NUM_23);
  apply_power_latch_hold();
  drive_high(GPIO_NUM_13);
  drive_high(GPIO_NUM_18);
  config_input(BUTTON_PIN);
  config_input(CHARGE_PIN);

  const esp_reset_reason_t rr = esp_reset_reason();
  this->startup_brownout_ = (rr == ESP_RST_BROWNOUT);
  if (this->startup_brownout_) {
    ESP_LOGW(TAG, "reset reason is BROWNOUT (usb=%d)", on_usb_power() ? 1 : 0);
  }

  this->refresh_nvs_stats();
  ESP_LOGI(TAG, "NVS (read-only stats): %s", this->nvs_summary().c_str());
  ESP_LOGI(TAG, "OTA running=[%s] other=[%s]", this->running_slot_summary().c_str(), this->other_slot_summary().c_str());

#ifdef CGDN1_TRIAL_MODE
  if (s_mark_err == ESP_OK) {
    ESP_LOGI(TAG, "trial mode: next boot marked: the other slot");
  } else {
    ESP_LOGE(TAG, "trial mark FAILED (%s): the next boot is ESPHome again", esp_err_to_name(s_mark_err));
  }
#endif
#ifdef CGDN1_FLASH_LOG
  if (this->ready_) {
    ESP_LOGI(TAG, "flash log: appending at 0x%06" PRIX32, this->part_->address + this->write_off_);
  } else {
    ESP_LOGE(TAG, "flash log OFF: %s", this->refuse_);
  }
#endif
}

bool Cgdn1Boot::scan_raw_nvs_readonly_() {
  const esp_partition_t *nvs_part =
      esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_DATA_NVS, "nvs");
  if (nvs_part == nullptr || nvs_part->size < cgdn1_nvs::RAW_SECTOR_SIZE) {
    this->nvs_stats_ = {};
    ESP_LOGW(TAG, "raw read-only NVS scan: 'nvs' partition missing or too small");
    return false;
  }

  std::unique_ptr<uint8_t[]> sector(new (std::nothrow) uint8_t[cgdn1_nvs::RAW_SECTOR_SIZE]);
  if (!sector) {
    this->nvs_stats_ = {};
    ESP_LOGW(TAG, "raw read-only NVS scan: out of memory");
    return false;
  }

  cgdn1_nvs::RawNvsScanner scanner;
  const size_t sector_count = nvs_part->size / cgdn1_nvs::RAW_SECTOR_SIZE;
  for (size_t i = 0; i < sector_count; ++i) {
    const esp_err_t err = esp_partition_read_raw(nvs_part, i * cgdn1_nvs::RAW_SECTOR_SIZE, sector.get(),
                                                 cgdn1_nvs::RAW_SECTOR_SIZE);
    if (err != ESP_OK) {
      this->nvs_stats_ = {};
      ESP_LOGW(TAG, "raw read-only NVS scan: read error at sector %u (%s)", static_cast<unsigned>(i),
               esp_err_to_name(err));
      return false;
    }
    scanner.feed_sector(sector.get());
  }

  const cgdn1_nvs::RawScanStats r = scanner.finish();
  this->nvs_stats_.used_entries = r.used_entries;
  this->nvs_stats_.free_entries = r.free_entries;
  this->nvs_stats_.available_entries = r.available_entries;
  this->nvs_stats_.total_entries = r.total_entries;
  this->nvs_stats_.namespace_count = r.namespace_count;
  this->nvs_stats_.active_pages = r.active_pages;
  this->nvs_stats_.full_pages = r.full_pages;
  this->nvs_stats_.freeing_pages = r.freeing_pages;
  this->nvs_stats_.empty_pages = r.empty_pages;
  this->nvs_stats_.corrupt_pages = r.corrupt_pages;
  this->nvs_stats_.incompatible_pages = r.incompatible_pages;
  this->nvs_stats_.valid = r.valid;
  return r.valid;
}

void Cgdn1Boot::refresh_nvs_stats() {
#ifdef CGDN1_NVS_READ_ONLY
  // Strictly read-only raw flash scan: never calls nvs_flash_init() or nvs_get_stats().
  this->scan_raw_nvs_readonly_();
#else
  // Prefer raw read-only scan first to preserve page-state anomaly counts, then
  // fall back to IDF nvs_get_stats() only if needed.
  if (!this->scan_raw_nvs_readonly_()) {
    nvs_stats_t st = {};
    if (nvs_get_stats(NVS_DEFAULT_PART_NAME, &st) == ESP_OK) {
      this->nvs_stats_ = {};
      this->nvs_stats_.used_entries = st.used_entries;
      this->nvs_stats_.free_entries = st.free_entries;
      this->nvs_stats_.available_entries = st.available_entries;
      this->nvs_stats_.total_entries = st.total_entries;
      this->nvs_stats_.namespace_count = st.namespace_count;
      this->nvs_stats_.valid = true;
    }
  }
#endif
}

std::string Cgdn1Boot::nvs_summary() const {
  char buf[192];
  if (!this->nvs_stats_.valid) {
    snprintf(buf, sizeof(buf), "unavailable (blk init=%" PRIu32 " erase=%" PRIu32 " rw=%" PRIu32 " flash=%" PRIu32 ")",
             nvs_guard_init_blocked_count(), nvs_guard_erase_blocked_count(), nvs_guard_rw_open_blocked_count(),
             nvs_guard_flash_write_blocked_count());
    return std::string(buf);
  }
  snprintf(buf, sizeof(buf),
           "used=%u avail=%u free=%u total=%u ns=%u pg(A:%u F:%u G:%u E:%u C:%u) %s "
           "(blk I:%" PRIu32 " E:%" PRIu32 " RW:%" PRIu32 " FW:%" PRIu32 ")",
           static_cast<unsigned>(this->nvs_stats_.used_entries),
           static_cast<unsigned>(this->nvs_stats_.available_entries),
           static_cast<unsigned>(this->nvs_stats_.free_entries),
           static_cast<unsigned>(this->nvs_stats_.total_entries),
           static_cast<unsigned>(this->nvs_stats_.namespace_count),
           static_cast<unsigned>(this->nvs_stats_.active_pages),
           static_cast<unsigned>(this->nvs_stats_.full_pages),
           static_cast<unsigned>(this->nvs_stats_.freeing_pages),
           static_cast<unsigned>(this->nvs_stats_.empty_pages),
           static_cast<unsigned>(this->nvs_stats_.corrupt_pages),
           this->nvs_stats_.safe_for_esphome_writes() ? "OK" : "LOW/ANOMALY",
           nvs_guard_init_blocked_count(), nvs_guard_erase_blocked_count(), nvs_guard_rw_open_blocked_count(),
           nvs_guard_flash_write_blocked_count());
  return std::string(buf);
}

std::string Cgdn1Boot::running_slot_summary() const {
  return describe_slot(esp_ota_get_running_partition());
}

std::string Cgdn1Boot::other_slot_summary() const {
  return describe_slot(esp_ota_get_next_update_partition(nullptr));
}

void Cgdn1Boot::dump_config() {
  ESP_LOGCONFIG(TAG, "CGDN1 boot:");
  ESP_LOGCONFIG(TAG, "  Running slot: %s", this->running_slot_summary().c_str());
  ESP_LOGCONFIG(TAG, "  Other slot: %s", this->other_slot_summary().c_str());
#ifdef CGDN1_TRIAL_MODE
  ESP_LOGCONFIG(TAG, "  Trial mark result: %s (%s)", s_mark_err == ESP_OK ? "OK" : "FAILED", esp_err_to_name(s_mark_err));
#else
  ESP_LOGCONFIG(TAG, "  Trial mode: off");
#endif
#ifdef CGDN1_PRESERVE_STOCK
  ESP_LOGCONFIG(TAG, "  Stock preservation: ON (OTA/captive-portal/update disabled, ota_0/ota_1 writes blocked)");
#else
  ESP_LOGCONFIG(TAG, "  Stock preservation: off");
#endif
#ifdef CGDN1_NVS_READ_ONLY
  ESP_LOGCONFIG(TAG, "  NVS guard: ZERO-WRITE (nvs_flash_init/open/erase + esp_partition_write*/erase blocked)");
#else
  ESP_LOGCONFIG(TAG, "  NVS guard: erase-blocked + immutable stock partitions write-blocked");
#endif
  ESP_LOGCONFIG(TAG, "  NVS stats (raw RO): %s", this->nvs_summary().c_str());
#ifdef CGDN1_HOLD_POWER_LATCH
  ESP_LOGCONFIG(TAG, "  GPIO23 pad hold: ON (released on power-off/slot switch)");
#else
  ESP_LOGCONFIG(TAG, "  GPIO23 pad hold: off");
#endif
#if defined(CGDN1_LOW_BATTERY_CUTOFF) && !defined(CGDN1_TRIAL_MODE)
  ESP_LOGCONFIG(TAG, "  Low-battery cutoff: ON (<%d mV x %u on battery)", cgdn1_battery::SHUTDOWN_MV,
                cgdn1_battery::CONSECUTIVE_LOW_REQUIRED);
#else
  ESP_LOGCONFIG(TAG, "  Low-battery cutoff: off (monitor-only warnings)");
#endif
#ifdef CGDN1_SENSOR_BUS_RECOVERY
  ESP_LOGCONFIG(TAG, "  Sensor I2C0 bus recovery: ON");
#else
  ESP_LOGCONFIG(TAG, "  Sensor I2C0 bus recovery: off");
#endif
#ifdef CGDN1_FLASH_LOG
  ESP_LOGCONFIG(TAG, "  Flash log: %s", this->ready_ ? "on" : this->refuse_);
#endif
  ESP_LOGCONFIG(TAG, "  Long-press power-off: %s",
                this->armed_ ? "armed (on battery only)" : "disarmed (needs a post-boot button release)");
}

void Cgdn1Boot::check_battery_voltage(float volts) {
  if (std::isnan(volts))
    return;
  const int mv = static_cast<int>(lroundf(volts * 1000.0f));
#if defined(CGDN1_LOW_BATTERY_CUTOFF) && !defined(CGDN1_TRIAL_MODE)
  constexpr bool allow_cutoff = true;
#else
  constexpr bool allow_cutoff = false;
#endif
  const bool usb = on_usb_power();
  const cgdn1_battery::Action act = this->battery_monitor_.sample(usb, mv, allow_cutoff);
  if (act == cgdn1_battery::Action::WARN_ONLY) {
    ESP_LOGW(TAG, "low battery: %d mV on battery (%u consecutive); cutoff disabled", mv,
             static_cast<unsigned>(this->battery_monitor_.low_streak()));
  } else if (act == cgdn1_battery::Action::SHUTDOWN && this->power_state_ == PowerOff::IDLE) {
    ESP_LOGE(TAG, "low battery: %d mV on battery (%u consecutive); initiating safe power-off", mv,
             static_cast<unsigned>(this->battery_monitor_.low_streak()));
    this->flash_log_hold_(false);
    gpio_set_level(GPIO_NUM_13, 0);
    this->power_t_ = millis();
    this->power_state_ = PowerOff::LOW_BATT_RAIL_OFF;
  }
}

void Cgdn1Boot::note_sensor_activity() {
  this->sensor_bus_guard_.note_activity(millis());
}

bool Cgdn1Boot::poll_sensor_bus_recovery() {
#ifndef CGDN1_SENSOR_BUS_RECOVERY
  return false;
#else
  if (!this->sensor_bus_guard_.poll_reset_needed(millis()))
    return false;
  i2c_master_bus_handle_t bus = nullptr;
  esp_err_t err = i2c_master_get_bus_handle(I2C_NUM_0, &bus);
  if (err != ESP_OK || bus == nullptr) {
    ESP_LOGW(TAG, "sensor I2C0 recovery skipped: bus handle unavailable (%s)", esp_err_to_name(err));
    return false;
  }
  err = i2c_master_bus_reset(bus);
  ESP_LOGW(TAG, "sensor I2C0 bus reset #%" PRIu32 " after total silence: %s",
           this->sensor_bus_guard_.reset_count(), esp_err_to_name(err));
  return err == ESP_OK;
#endif
}

void Cgdn1Boot::power_off_long_press() {
  if (this->power_state_ != PowerOff::IDLE)
    return;
  if (!this->armed_) {
    ESP_LOGW(TAG, "long press ignored: power-off disarmed (back button not seen released since boot)");
    return;
  }
  if (gpio_get_level(BUTTON_PIN) != 0) {
    ESP_LOGW(TAG, "long press ignored: GPIO36 no longer reads pressed");
    return;
  }
  if (on_usb_power()) {
    ESP_LOGW(TAG, "on USB power: power-off ignored");
    return;
  }
  ESP_LOGW(TAG, "power off requested (back button long press)");
  this->flash_log_hold_(false);
  gpio_set_level(GPIO_NUM_13, 0);
  this->power_t_ = millis();
  this->power_state_ = PowerOff::RAIL_OFF;
}

bool Cgdn1Boot::boot_other_slot() {
  const esp_partition_t *other = esp_ota_get_next_update_partition(nullptr);
  if (other == nullptr) {
    ESP_LOGE(TAG, "boot other slot: no other OTA slot");
    return false;
  }
  const esp_err_t err = esp_ota_set_boot_partition(other);
  if (err != ESP_OK) {
    ESP_LOGE(TAG, "boot other slot: %s holds no bootable image (%s)", other->label, esp_err_to_name(err));
    return false;
  }
  gpio_hold_dis(GPIO_NUM_23);
  ESP_LOGW(TAG, "next boot: %s; rebooting", other->label);
  App.safe_reboot();
  return true;
}

void Cgdn1Boot::on_shutdown() {
  const esp_partition_t *running = esp_ota_get_running_partition();
  const esp_partition_t *boot = esp_ota_get_boot_partition();
  if (running != nullptr && boot != nullptr && running != boot) {
    gpio_hold_dis(GPIO_NUM_23);
  }
#ifdef CGDN1_FLASH_LOG
  ESP_LOGI(TAG, "shutdown: flushing flash log");
  this->flush_();
#endif
}

void Cgdn1Boot::power_loop_() {
  const uint32_t now = millis();
  if (gpio_get_level(BUTTON_PIN) == 0) {
    this->released_since_ = 0;
  } else if (this->released_since_ == 0) {
    this->released_since_ = now != 0 ? now : 1;
  }
  const uint32_t released_for = this->released_since_ != 0 ? now - this->released_since_ : 0;

  switch (this->power_state_) {
    case PowerOff::IDLE:
      if (this->armed_)
        break;
      if (now >= ARM_MIN_UPTIME_MS && released_for >= ARM_RELEASED_MS) {
        this->armed_ = true;
        ESP_LOGI(TAG, "power-off armed: back button seen released (hold >= 2 s on battery = power off)");
      } else if (!this->disarmed_noted_ && now >= DISARMED_NOTE_MS) {
        this->disarmed_noted_ = true;
        ESP_LOGW(TAG, "power-off disarmed: back button (GPIO36) not seen released since boot");
      }
      break;

    case PowerOff::RAIL_OFF:
      if (now - this->power_t_ < RAIL_SETTLE_MS)
        break;
      if (on_usb_power()) {
        drive_high(GPIO_NUM_13);
        this->power_state_ = PowerOff::IDLE;
        ESP_LOGW(TAG, "on USB power: power-off aborted, GPIO13 rail restored");
        break;
      }
      ESP_LOGW(TAG, "power off: GPIO13 low, GPIO23 low now; power drops when the button is released");
      this->flash_log_hold_(true);
      gpio_hold_dis(GPIO_NUM_23);
      gpio_set_level(GPIO_NUM_23, 0);
      this->power_t_ = now;
      this->power_state_ = PowerOff::WAIT_RELEASE;
      break;

    case PowerOff::LOW_BATT_RAIL_OFF:
      if (now - this->power_t_ < RAIL_SETTLE_MS)
        break;
      if (on_usb_power()) {
        drive_high(GPIO_NUM_13);
        this->battery_monitor_.reset();
        this->power_state_ = PowerOff::IDLE;
        ESP_LOGW(TAG, "on USB power: low-battery power-off aborted, GPIO13 rail restored");
        break;
      }
      ESP_LOGE(TAG, "low-battery power off: GPIO13 low, GPIO23 low now");
      this->flash_log_hold_(true);
      gpio_hold_dis(GPIO_NUM_23);
      gpio_set_level(GPIO_NUM_23, 0);
      this->power_t_ = now;
      this->power_state_ = PowerOff::AFTER_RELEASE;
      break;

    case PowerOff::WAIT_RELEASE:
      if (released_for >= RELEASE_STABLE_MS) {
        ESP_LOGI(TAG, "power off: button released");
        this->power_t_ = now;
        this->power_state_ = PowerOff::AFTER_RELEASE;
      }
      break;

    case PowerOff::AFTER_RELEASE:
      if (now - this->power_t_ < FALLBACK_MS)
        break;
      drive_high(GPIO_NUM_23);
      apply_power_latch_hold();
      drive_high(GPIO_NUM_13);
      this->power_state_ = PowerOff::IDLE;
      this->flash_log_hold_(false);
      ESP_LOGE(TAG, "power-off did not take; latch re-asserted");
      break;
  }
}

void Cgdn1Boot::flash_log_hold_(bool hold) {
#ifdef CGDN1_FLASH_LOG
  this->hold_ = false;
  this->flush_();
  this->hold_ = hold;
#endif
}

void Cgdn1Boot::loop() {
  this->power_loop_();
#ifdef CGDN1_FLASH_LOG
  this->flash_loop_();
#endif
}

#ifdef CGDN1_FLASH_LOG
static constexpr uint32_t REGION_OFF = 0x13000;
static constexpr uint32_t REGION_SIZE = 0x10000;
static constexpr uint32_t MIN_FREE = 8 * 1024;
static constexpr uint32_t FLUSH_MS = 500;
static constexpr size_t FLUSH_BYTES = 1024;
static constexpr uint32_t STATUS_MS = 10000;
static constexpr size_t MAX_LINE = 320;
static constexpr int32_t BUCKET_CAP = 16 * 1024;
static constexpr int32_t BUCKET_RATE = 64;
static const char FULL_MARKER[] = "\n=== log full ===\n";
static constexpr uint32_t FULL_RESERVE = sizeof(FULL_MARKER) - 1;
static const char HEADER_PAT[] = "\n=== CGDN1LOG";

static uint32_t s_last_hash = 0;
static uint32_t s_repeats = 0;
static int32_t s_tokens = BUCKET_CAP;
static uint32_t s_bucket_ms = 0;
static uint32_t s_limited = 0;

static Cgdn1Boot *s_self = nullptr;
static vprintf_like_t s_prev_vprintf = nullptr;

static inline bool is_log_byte(uint8_t c) { return c == '\n' || c == '\t' || (c >= 0x20 && c < 0x7F); }

static uint32_t now_ms() { return static_cast<uint32_t>(esp_timer_get_time() / 1000); }

static const char *reset_name(esp_reset_reason_t r) {
  switch (r) {
    case ESP_RST_POWERON: return "POWERON";
    case ESP_RST_EXT: return "EXT";
    case ESP_RST_SW: return "SW";
    case ESP_RST_PANIC: return "PANIC";
    case ESP_RST_INT_WDT: return "INT_WDT";
    case ESP_RST_TASK_WDT: return "TASK_WDT";
    case ESP_RST_WDT: return "WDT";
    case ESP_RST_DEEPSLEEP: return "DEEPSLEEP";
    case ESP_RST_BROWNOUT: return "BROWNOUT";
    case ESP_RST_SDIO: return "SDIO";
    default: return "OTHER";
  }
}

static size_t format_line(char *out, size_t cap, const char *msg, size_t len, uint32_t *hash) {
  uint32_t ms = now_ms();
  int n = snprintf(out, cap, "[%" PRIu32 ".%03" PRIu32 "] ", ms / 1000, ms % 1000);
  const size_t prefix = n > 0 ? static_cast<size_t>(n) : 0;
  size_t o = prefix;
  uint32_t h = 2166136261u;
  for (size_t i = 0; i < len && o + 1 < cap; i++) {
    uint8_t c = static_cast<uint8_t>(msg[i]);
    if (c == 0) break;
    if (c == 0x1B) {
      if (i + 1 < len && msg[i + 1] == '[') {
        i += 2;
        while (i < len && !(msg[i] >= 0x40 && msg[i] <= 0x7E)) i++;
      }
      continue;
    }
    if (c == '\r') continue;
    if (c == '\n') c = ' ';
    else if (!is_log_byte(c)) c = '?';
    out[o++] = static_cast<char>(c);
    if (c < '0' || c > '9') h = (h ^ c) * 16777619u;
  }
  while (o > prefix && out[o - 1] == ' ') o--;
  if (o == prefix)
    return 0;
  out[o++] = '\n';
  *hash = h;
  return o;
}

void Cgdn1Boot::start_flash_log() {
  this->main_task_ = xTaskGetCurrentTaskHandle();
  this->part_ = esp_partition_find_first(ESP_PARTITION_TYPE_APP, ESP_PARTITION_SUBTYPE_APP_TEST, nullptr);
  if (this->part_ == nullptr) {
    this->refuse_ = "no test partition";
    return;
  }
  if (this->part_->size < REGION_OFF + REGION_SIZE) {
    this->refuse_ = "test partition smaller than the log region";
    return;
  }

  uint8_t blk[512];
  uint32_t off = 0, headers = 0;
  size_t match = 0;
  bool in_text = true, foreign = false, read_err = false;
  this->write_off_ = REGION_OFF + REGION_SIZE;
  while (off < REGION_SIZE && !foreign) {
    uint32_t n = REGION_SIZE - off < sizeof(blk) ? REGION_SIZE - off : sizeof(blk);
    if (esp_partition_read(this->part_, REGION_OFF + off, blk, n) != ESP_OK) {
      read_err = true;
      break;
    }
    for (uint32_t i = 0; i < n; i++) {
      uint8_t c = blk[i];
      if (!in_text) {
        if (c != 0xFF) {
          foreign = true;
          break;
        }
        continue;
      }
      if (c == 0xFF) {
        this->write_off_ = REGION_OFF + off + i;
        in_text = false;
        continue;
      }
      if (!is_log_byte(c) || (off + i < sizeof(HEADER_PAT) - 1 && c != static_cast<uint8_t>(HEADER_PAT[off + i]))) {
        foreign = true;
        break;
      }
      if (c == static_cast<uint8_t>(HEADER_PAT[match])) {
        if (++match == sizeof(HEADER_PAT) - 1) {
          headers++;
          match = 0;
        }
      } else {
        match = c == '\n' ? 1 : 0;
      }
    }
    off += n;
  }
  if (read_err) {
    this->refuse_ = "read error while checking the log region";
    return;
  }
  if (foreign) {
    this->refuse_ = "log region holds foreign data (not erased, not our log): left untouched";
    return;
  }

  bool erased = false;
  if (REGION_OFF + REGION_SIZE - this->write_off_ < MIN_FREE) {
    if (esp_partition_erase_range(this->part_, REGION_OFF, REGION_SIZE) != ESP_OK) {
      this->refuse_ = "erase failed";
      return;
    }
    erased = true;
    this->write_off_ = REGION_OFF;
    headers = 0;
  }

  const esp_partition_t *running = esp_ota_get_running_partition();
  esp_reset_reason_t rr = esp_reset_reason();
  char hdr[224];
  int n = snprintf(hdr, sizeof(hdr),
                   "\n=== CGDN1LOG boot %" PRIu32 " reset_reason=%d(%s) running=%s mark=%s erased=%s at=0x%06" PRIX32
                   " ===\n",
                   headers, static_cast<int>(rr), reset_name(rr), running ? running->label : "?",
#ifdef CGDN1_TRIAL_MODE
                   esp_err_to_name(s_mark_err),
#else
                   "off",
#endif
                   erased ? "yes(<8KB free)" : "no",
                   this->part_->address + this->write_off_);
  this->ready_ = true;
  this->write_(hdr, n > 0 ? static_cast<size_t>(n) : 0);
  s_bucket_ms = now_ms();

  if (logger::global_logger != nullptr) {
    logger::global_logger->add_log_callback(
        this, [](void *self, uint8_t level, const char *tag, const char *message, size_t message_len) {
          static_cast<Cgdn1Boot *>(self)->on_log_(level, tag, message, message_len);
        });
  }
  s_self = this;
  s_prev_vprintf = esp_log_set_vprintf(idf_vprintf_hook);
}

int Cgdn1Boot::idf_vprintf_hook(const char *fmt, va_list args) {
  Cgdn1Boot *self = s_self;
  if (self != nullptr) {
    char piece[128];
    va_list copy;
    va_copy(copy, args);
    int n = vsnprintf(piece, sizeof(piece), fmt, copy);
    va_end(copy);
    if (n > 0)
      self->on_idf_(piece, static_cast<size_t>(n) < sizeof(piece) ? static_cast<size_t>(n) : sizeof(piece) - 1);
  }
  return s_prev_vprintf != nullptr ? s_prev_vprintf(fmt, args) : 0;
}

void Cgdn1Boot::on_idf_(const char *piece, size_t len) {
  void *me = xTaskGetCurrentTaskHandle();
  const bool on_main = me == this->main_task_;
  if (on_main && this->flushing_)
    return;
  const bool ends_line = len > 0 && piece[len - 1] == '\n';
  char line[IDF_PEND];
  size_t line_len = 0;
  bool standalone = false;
  portENTER_CRITICAL(&this->mux_);
  if (this->idf_task_ != nullptr && this->idf_task_ != me) {
    standalone = true;
  } else {
    size_t room = IDF_PEND - this->idf_len_;
    size_t k = len < room ? len : room;
    memcpy(this->idf_buf_ + this->idf_len_, piece, k);
    this->idf_len_ += k;
    if (ends_line || this->idf_len_ == IDF_PEND) {
      line_len = this->idf_len_;
      memcpy(line, this->idf_buf_, line_len);
      this->idf_len_ = 0;
      this->idf_task_ = nullptr;
    } else {
      this->idf_task_ = me;
    }
  }
  portEXIT_CRITICAL(&this->mux_);
  const char *body = standalone ? piece : line;
  size_t body_len = standalone ? len : line_len;
  if (body_len == 0)
    return;
  const char *p = body;
  if (body_len > 1 && p[0] == 0x1B) {
    const char *m = static_cast<const char *>(memchr(p, 'm', body_len));
    if (m != nullptr && m + 1 < body + body_len)
      p = m + 1;
  }
  uint8_t level = *p == 'E' ? ESPHOME_LOG_LEVEL_ERROR : *p == 'W' ? ESPHOME_LOG_LEVEL_WARN : ESPHOME_LOG_LEVEL_INFO;
  this->ingest_(level, body, body_len, false, on_main);
}

void Cgdn1Boot::on_log_(uint8_t level, const char *tag, const char *msg, size_t len) {
  if (tag != nullptr && strcmp(tag, "esp-idf") == 0)
    return;
  const bool on_main = xTaskGetCurrentTaskHandle() == this->main_task_;
  if (on_main && this->flushing_)
    return;
  const bool exempt = tag != nullptr && strcmp(tag, TAG) == 0;
  this->ingest_(level, msg, len, exempt, on_main);
}

void Cgdn1Boot::ingest_(uint8_t level, const char *msg, size_t len, bool exempt, bool on_main) {
  char line[MAX_LINE];
  uint32_t hash;
  size_t n = format_line(line, sizeof(line), msg, len, &hash);
  if (n == 0)
    return;

  uint32_t repeats = 0, limited = 0;
  bool keep = true;
  portENTER_CRITICAL(&this->mux_);
  if (!exempt && hash == s_last_hash) {
    s_repeats++;
    keep = false;
  } else {
    repeats = s_repeats;
    s_repeats = 0;
    if (!exempt)
      s_last_hash = hash;
    uint32_t now = now_ms();
    s_tokens += static_cast<int32_t>((now - s_bucket_ms) * BUCKET_RATE / 1000);
    s_bucket_ms = now;
    if (s_tokens > BUCKET_CAP)
      s_tokens = BUCKET_CAP;
    if (!exempt && s_tokens < static_cast<int32_t>(n)) {
      s_limited++;
      keep = false;
    } else {
      if (!exempt)
        s_tokens -= static_cast<int32_t>(n);
      limited = s_limited;
      s_limited = 0;
    }
  }
  portEXIT_CRITICAL(&this->mux_);

  char note[64];
  if (repeats > 0) {
    int k = snprintf(note, sizeof(note), "[...previous line repeated %" PRIu32 " more times]\n", repeats);
    this->append_raw_(note, k > 0 ? static_cast<size_t>(k) : 0);
  }
  if (limited > 0) {
    int k = snprintf(note, sizeof(note), "[...rate limit: %" PRIu32 " lines dropped]\n", limited);
    this->append_raw_(note, k > 0 ? static_cast<size_t>(k) : 0);
  }
  if (!keep)
    return;
  this->append_raw_(line, n);

  if (on_main && this->ready_ && (!this->loop_seen_ || level <= ESPHOME_LOG_LEVEL_WARN))
    this->flush_();
}

void Cgdn1Boot::append_raw_(const char *data, size_t len) {
  portENTER_CRITICAL(&this->mux_);
  uint8_t a = this->active_;
  if (this->len_[a] + len <= BUF_SIZE) {
    memcpy(this->buf_[a] + this->len_[a], data, len);
    this->len_[a] += len;
  } else {
    this->dropped_++;
  }
  portEXIT_CRITICAL(&this->mux_);
}

void Cgdn1Boot::write_(const char *data, size_t len) {
  if (!this->ready_ || this->full_ || len == 0)
    return;
  const uint32_t limit = REGION_OFF + REGION_SIZE - FULL_RESERVE;
  bool fill = false;
  if (this->write_off_ + len > limit) {
    len = this->write_off_ < limit ? limit - this->write_off_ : 0;
    fill = true;
  }
  if (len > 0) {
    esp_err_t err = esp_partition_write(this->part_, this->write_off_, data, len);
    if (err != ESP_OK)
      this->last_write_err_ = err;
    this->write_off_ += len;
  }
  if (fill) {
    esp_partition_write(this->part_, this->write_off_, FULL_MARKER, FULL_RESERVE);
    this->write_off_ += FULL_RESERVE;
    this->full_ = true;
  }
}

void Cgdn1Boot::flush_() {
  if (!this->ready_ || this->flushing_ || this->hold_)
    return;
  this->flushing_ = true;
  portENTER_CRITICAL(&this->mux_);
  uint8_t idx = this->active_;
  this->active_ ^= 1;
  uint32_t dropped = this->dropped_;
  this->dropped_ = 0;
  portEXIT_CRITICAL(&this->mux_);
  this->write_(this->buf_[idx], this->len_[idx]);
  this->len_[idx] = 0;
  if (dropped) {
    char note[64];
    int k = snprintf(note, sizeof(note), "[...ram buffer overflow: %" PRIu32 " lines lost]\n", dropped);
    this->write_(note, k > 0 ? static_cast<size_t>(k) : 0);
  }
  this->last_flush_ms_ = millis();
  this->flushing_ = false;
}

void Cgdn1Boot::log_status_() {
  uint32_t up = millis() / 1000;
#ifdef USE_WIFI
  wifi_mode_t mode = WIFI_MODE_NULL;
  esp_err_t me = esp_wifi_get_mode(&mode);
  wifi_ap_record_t ap = {};
  esp_err_t ae = esp_wifi_sta_get_ap_info(&ap);
  uint8_t ch = 0;
  wifi_second_chan_t sec = WIFI_SECOND_CHAN_NONE;
  esp_err_t ce = esp_wifi_get_channel(&ch, &sec);
  wifi::WiFiComponent *w = wifi::global_wifi_component;
  TaskHandle_t wt = xTaskGetHandle("wifi");
  unsigned wifi_stack = wt != nullptr ? static_cast<unsigned>(uxTaskGetStackHighWaterMark(wt)) : 0;
  unsigned main_stack = static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr));
  ESP_LOGI(TAG,
           "status up=%" PRIu32 "s heap=%" PRIu32 " min=%" PRIu32 " setup_done=%d wifi_mode=%d(%s) sta_ap_info=%s"
           " rssi=%d ch=%u(%s) comp=%s cstate=0x%02X conn=%d has_sta=%d has_ap=%d stack_free main=%u wifi=%u"
           " flash_at=0x%06" PRIX32 "%s",
           up, static_cast<uint32_t>(esp_get_free_heap_size()), static_cast<uint32_t>(esp_get_minimum_free_heap_size()),
           App.is_setup_complete() ? 1 : 0, static_cast<int>(mode), esp_err_to_name(me), esp_err_to_name(ae),
           ae == ESP_OK ? ap.rssi : 0, ch, esp_err_to_name(ce), w ? "yes" : "null", w ? w->get_component_state() : 0,
           w ? w->is_connected() : 0, w ? w->has_sta() : 0, w ? w->has_ap() : 0, main_stack, wifi_stack,
           this->part_->address + this->write_off_,
           this->last_write_err_ != ESP_OK ? " WRITE_ERR" : "");
#else
  ESP_LOGI(TAG, "status up=%" PRIu32 "s heap=%" PRIu32 " (no wifi)", up, static_cast<uint32_t>(esp_get_free_heap_size()));
#endif
}

void Cgdn1Boot::flash_loop_() {
  this->loop_seen_ = true;
  if (!this->ready_)
    return;
  uint32_t now = millis();
  if (this->last_status_ms_ == 0 || now - this->last_status_ms_ >= STATUS_MS) {
    this->last_status_ms_ = now ? now : 1;
    this->log_status_();
  }
  size_t pending = this->len_[this->active_];
  if (pending >= FLUSH_BYTES || (pending > 0 && now - this->last_flush_ms_ >= FLUSH_MS) || this->dropped_ > 0)
    this->flush_();
}

void Cgdn1Boot::on_powerdown() { this->flush_(); }
#endif  // CGDN1_FLASH_LOG

}  // namespace cgdn1_boot
}  // namespace esphome
