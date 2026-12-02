#pragma once
#include "esphome/core/component.h"
#include "esphome/core/defines.h"
#include <cstddef>
#include <cstdint>
#include <string>

#include "battery_auto_off.h"
#include "battery_guard.h"
#include "bus_guard.h"
#include "nvs_guard.h"
#include "nvs_ro_scan.h"

#ifdef CGDN1_FLASH_LOG
#include <cstdarg>
#include "freertos/FreeRTOS.h"
#include "esp_partition.h"
#endif

namespace esphome {
namespace cgdn1_boot {

// Atomic counters maintained by nvs_guard.cpp linker wrappers.
uint32_t nvs_guard_erase_blocked_count();
uint32_t nvs_guard_rw_open_blocked_count();
uint32_t nvs_guard_init_blocked_count();
uint32_t nvs_guard_flash_write_blocked_count();

// Referenced by the generated main.cpp so the linker keeps cgdn1_boot.cpp (and
// its global constructor that holds the power latch) from being dropped from
// the static archive.
class Cgdn1Boot : public Component {
 public:
  void setup() override;
  void loop() override;
  void dump_config() override;
  void on_shutdown() override;
  float get_setup_priority() const override { return setup_priority::BUS; }

  // Back-button long press (called from YAML once the button has been held >= 2 s).
  void power_off_long_press();
  bool power_off_armed() const { return this->armed_; }
  bool powering_off() const { return this->power_state_ != PowerOff::IDLE; }

  // Make the other OTA slot the next boot and reboot into it.
  bool boot_other_slot();

  // Strictly read-only NVS diagnostics (default `nvs` partition at 0x9000).
  // In CGDN1_NVS_READ_ONLY mode, scans raw flash sectors via esp_partition_read_raw()
  // without ever invoking nvs_flash_init() or exposing any key/value/namespace names.
  void refresh_nvs_stats();
  const cgdn1_nvs::CapacityAssessment &nvs_stats() const { return this->nvs_stats_; }
  size_t nvs_used_entries() const { return this->nvs_stats_.used_entries; }
  size_t nvs_free_entries() const { return this->nvs_stats_.free_entries; }
  size_t nvs_available_entries() const { return this->nvs_stats_.available_entries; }
  size_t nvs_total_entries() const { return this->nvs_stats_.total_entries; }
  size_t nvs_namespace_count() const { return this->nvs_stats_.namespace_count; }
  bool nvs_safe_for_writes() const { return this->nvs_stats_.safe_for_esphome_writes(); }
  uint32_t nvs_erase_blocked_count() const { return nvs_guard_erase_blocked_count(); }
  uint32_t nvs_rw_open_blocked_count() const { return nvs_guard_rw_open_blocked_count(); }
  uint32_t nvs_init_blocked_count() const { return nvs_guard_init_blocked_count(); }
  uint32_t nvs_flash_write_blocked_count() const { return nvs_guard_flash_write_blocked_count(); }
  std::string nvs_summary() const;

  // Read-only OTA slot diagnostics.
  std::string running_slot_summary() const;
  std::string other_slot_summary() const;

  // Low-battery protection monitor (fed from the battery_voltage ADC sensor).
  // Logs warnings only unless `low_battery_cutoff: true` AND not in trial mode.
  void check_battery_voltage(float volts);

  // Bounded sensor I2C0 bus recovery (active only when `sensor_bus_recovery: true`).
  void note_sensor_activity();
  bool poll_sensor_bus_recovery();
  uint32_t sensor_bus_reset_count() const { return this->sensor_bus_guard_.reset_count(); }

#ifdef CGDN1_FLASH_LOG
  void start_flash_log();
  void on_powerdown() override;
#endif

 protected:
  enum class PowerOff : uint8_t { IDLE, RAIL_OFF, WAIT_RELEASE, AFTER_RELEASE, LOW_BATT_RAIL_OFF };
  void power_loop_();
  void flash_log_hold_(bool hold);
  bool scan_raw_nvs_readonly_();

  PowerOff power_state_{PowerOff::IDLE};
  uint32_t power_t_{0};
  uint32_t released_since_{0};
  bool armed_{false};
  bool disarmed_noted_{false};

  cgdn1_nvs::CapacityAssessment nvs_stats_{};
  cgdn1_battery::Monitor battery_monitor_{};
  cgdn1_bus::SensorBusGuard sensor_bus_guard_{};
  bool startup_brownout_{false};

#ifdef CGDN1_FLASH_LOG
  static constexpr size_t BUF_SIZE = 4096;
  static constexpr size_t IDF_PEND = 192;
  static int idf_vprintf_hook(const char *fmt, va_list args);
  void on_idf_(const char *piece, size_t len);
  void on_log_(uint8_t level, const char *tag, const char *msg, size_t len);
  void ingest_(uint8_t level, const char *msg, size_t len, bool exempt, bool on_main);
  void append_raw_(const char *data, size_t len);
  void write_(const char *data, size_t len);
  void flush_();
  void flash_loop_();
  void log_status_();

  const esp_partition_t *part_{nullptr};
  uint32_t write_off_{0};
  bool ready_{false};
  bool full_{false};
  bool flushing_{false};
  bool hold_{false};
  bool loop_seen_{false};
  void *main_task_{nullptr};
  uint32_t last_flush_ms_{0};
  uint32_t last_status_ms_{0};
  uint32_t dropped_{0};
  esp_err_t last_write_err_{0};
  const char *refuse_{"not started"};
  portMUX_TYPE mux_ = portMUX_INITIALIZER_UNLOCKED;
  char buf_[2][BUF_SIZE];
  size_t len_[2]{0, 0};
  uint8_t active_{0};
  char idf_buf_[IDF_PEND];
  size_t idf_len_{0};
  void *idf_task_{nullptr};
#endif
};

}  // namespace cgdn1_boot
}  // namespace esphome
