#pragma once

#include <nvs.h>
#include "smart_pages.h"

namespace esphome::cgdn1_display {

// Same default NVS namespace and key as the pinned restoring global named ui_prefs.
class PagePreferences {
 public:
  static constexpr char KEY[] = "1401317478";
  static constexpr uint32_t WRITE_INTERVAL_MS = 300000;

  const SmartSettings &settings() const { return this->settings_; }
  const char *status() const {
    if (this->error_) return "error";
    if (this->dirty_) return "pending";
    return this->durable_ ? "stored" : "defaults";
  }

  void load() {
    esp_err_t result;
    nvs_handle_t handle;
    smart_wire::Record bytes{};
    size_t size = bytes.size();
    result = nvs_open("esphome", NVS_READONLY, &handle);
    if (result == ESP_OK) {
      result = nvs_get_blob(handle, KEY, bytes.data(), &size);
      nvs_close(handle);
    }
    this->durable_ = result == ESP_OK && smart_wire::decode(bytes.data(), size, this->settings_);
    this->error_ = !this->durable_ && result != ESP_ERR_NVS_NOT_FOUND;
    this->saved_ = smart_wire::encode(this->settings_);
  }

  bool update(const SmartSettings &settings, uint32_t now, bool restore = false) {
    const auto candidate = smart_wire::encode(settings);
    if (!candidate.size) return false;
    this->settings_ = settings;
    this->pending_ = candidate;
    this->write_uncertain_ |= restore && !this->durable_;
    const bool dirty = this->write_uncertain_ || candidate.size != this->saved_.size ||
                       candidate.bytes != this->saved_.bytes;
    if (dirty && !this->dirty_) this->attempted_at_ = now;
    this->dirty_ = dirty;
    return true;
  }

  void tick(uint32_t now) {
    if (this->dirty_ && now - this->attempted_at_ >= WRITE_INTERVAL_MS) this->flush(now);
  }

  void flush(uint32_t now) {
    if (!this->dirty_) return;
    this->attempted_at_ = now;
    const auto result = this->write_and_verify_(this->pending_);
    this->error_ = !result;
    this->write_uncertain_ = !result;
    if (result) {
      this->saved_ = this->pending_;
      this->dirty_ = false;
      this->durable_ = true;
    }
  }

 private:
  static bool write_and_verify_(const smart_wire::Encoded &record) {
    nvs_handle_t handle;
    if (nvs_open("esphome", NVS_READWRITE, &handle) != ESP_OK) return false;
    smart_wire::Record actual{};
    size_t size = actual.size();
    const bool verified = nvs_set_blob(handle, KEY, record.bytes.data(), record.size) == ESP_OK &&
                          nvs_commit(handle) == ESP_OK &&
                          nvs_get_blob(handle, KEY, actual.data(), &size) == ESP_OK &&
                          size == record.size && actual == record.bytes;
    nvs_close(handle);
    return verified;
  }

  SmartSettings settings_;
  smart_wire::Encoded saved_, pending_;
  uint32_t attempted_at_{0};
  bool dirty_{false}, durable_{false}, error_{false}, write_uncertain_{false};
};

}  // namespace esphome::cgdn1_display
