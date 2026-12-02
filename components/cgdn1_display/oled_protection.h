// oled_protection.h - Centralized OLED longevity, burn-in mitigation, UI prefs & navigation.
//
// Pure C++ (zero ESPHome dependencies) so host unit tests compile it directly with g++.
// Does NOT modify OLED hardware drivers or introduce unsupported refresh commands; instead
// coordinates:
//   1. Periodic bounded 2D pixel shifting (default +-2 px every 20 s; configurable 10-60 s)
//      across ALL pages, headers, page indicators, icons, and notifications.
//   2. Configurable inactivity dimming (default 2 min -> 25% of configured brightness; 10-60%).
//   3. Configurable automatic OLED sleep (default 15 min -> panel off 0xAE while sensors,
//      Wi-Fi, API, Web UI, and automations keep running normally).
//   4. Touch-to-wake (first touch wakes sleeping/dimmed display without triggering another action),
//      automatic test-pattern expiration (2 min), anti-permanent-wake budgeting for notifications,
//      and predictable state priorities.
//   5. Compact versioned POD UiPrefs (16 bytes = 1 single NVS key) + page visibility mask,
//      configurable default home page, automatic return-to-home, and 12h/24h clock formatting.
//
// Note: These measures reduce differential pixel wear and help extend OLED lifespan; they
// cannot guarantee complete prevention of OLED burn-in.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <string>
#include <type_traits>

namespace esphome::cgdn1_display {

enum class ProtectionMode : uint8_t {
  BALANCED = 0,        // Default: shift +-2 px / 20s, dim 2 min (25%), sleep 15 min
  MAX_PROTECTION = 1,  // Aggressive: shift +-2 px / 15s, dim 1 min (20%), sleep 5 min
  ALWAYS_ON = 2,       // Never auto-sleeps: shift +-2 px / 20s, dim 5 min (35%), sleep off
};

enum class OledPowerState : uint8_t {
  OFF_POWERING_DOWN = 0,
  OFF_MANUAL = 1,
  OFF_NIGHT = 2,
  OFF_SLEEP = 3,
  ON_DIMMED = 4,
  ON_NOTIFY_WAKE = 5,
  ON_ACTIVE = 6,
  ON_OTA = 7,
};

// Versioned POD struct stored as ONE single NVS global key (16 bytes, zero NVS key bloat).
static constexpr uint16_t UI_PREFS_MAGIC = 0x5549;  // "UI"
static constexpr uint8_t UI_PREFS_VERSION = 1;
static constexpr uint16_t PAGE_MASK_ALL = 0x01FF;       // All 9 pages (0..8)
static constexpr uint16_t PAGE_MASK_ESSENTIAL = 0x01EB; // Clock, Assistant, PM2.5, CO2, Temp, Humi, Info
static constexpr uint16_t PAGE_MASK_COMPACT = 0x012B;   // Clock, Assistant, PM2.5, CO2, Info
static constexpr uint16_t PAGE_MASK_MINIMAL = 0x0103;   // Clock, Assistant, Info

struct UiPrefs {
  uint16_t magic{UI_PREFS_MAGIC};
  uint8_t version{UI_PREFS_VERSION};
  uint8_t clock_24h{0};          // 0 = 12-hour AM/PM (default), 1 = 24-hour
  uint8_t shift_interval_s{20};  // 10..60 s (default 20 s)
  uint8_t dim_ratio_pct{25};     // 10..60 % (default 25%)
  uint8_t home_page{0};          // 0..8 (0=Clock, 1=Assistant, 3=PM2.5, 5=CO2)
  uint8_t home_return_min{2};    // 0..15 min (0 = disabled, default 2 min)
  uint8_t auto_rotate{0};        // 0 = off, 1 = on
  uint8_t reserved{0};
  uint16_t rotate_interval_s{60};  // 15..300 s (default 60 s)
  uint16_t page_mask{PAGE_MASK_ALL};
  uint16_t pad{0};
};
static_assert(std::is_trivially_copyable<UiPrefs>::value && sizeof(UiPrefs) == 16, "UiPrefs: 16B POD");

inline UiPrefs sanitize_ui_prefs(const UiPrefs &raw) {
  if (raw.magic != UI_PREFS_MAGIC || raw.version != UI_PREFS_VERSION)
    return UiPrefs{};
  UiPrefs p = raw;
  p.clock_24h = p.clock_24h ? 1 : 0;
  p.shift_interval_s = static_cast<uint8_t>(std::max<int>(10, std::min<int>(60, p.shift_interval_s)));
  p.dim_ratio_pct = static_cast<uint8_t>(std::max<int>(10, std::min<int>(60, p.dim_ratio_pct)));
  p.home_page = p.home_page < 9 ? p.home_page : 0;
  p.home_return_min = static_cast<uint8_t>(std::min<int>(15, p.home_return_min));
  p.auto_rotate = p.auto_rotate ? 1 : 0;
  p.rotate_interval_s = static_cast<uint16_t>(std::max<int>(15, std::min<int>(300, p.rotate_interval_s)));
  p.page_mask = static_cast<uint16_t>((p.page_mask & PAGE_MASK_ALL) | (1u << p.home_page));
  return p;
}

inline bool page_visible(uint16_t mask, int page, int count = 9) {
  if (page < 0 || page >= count)
    return false;
  return (mask & (1u << page)) != 0u;
}

/// Find next/prev visible page index in ring [0..count-1] according to page_mask.
/// Always returns a valid index in [0..count-1] (falls back to current if only 1 visible).
inline int step_visible_page(int current, int dir, uint16_t mask, int count = 9) {
  if (count <= 1)
    return 0;
  const int step = dir >= 0 ? 1 : -1;
  for (int i = 1; i <= count; ++i) {
    const int cand = ((current + step * i) % count + count) % count;
    if (page_visible(mask, cand, count))
      return cand;
  }
  return current;
}

/// Format clock time into time_buf (e.g. "3:45" or "15:45") and ampm_buf ("AM"/"PM" or "").
inline void format_clock_time(int hour24, int minute, bool use_24h, char *time_buf, size_t time_sz,
                              char *ampm_buf, size_t ampm_sz) {
  const int h = ((hour24 % 24) + 24) % 24;
  const int m = ((minute % 60) + 60) % 60;
  if (use_24h) {
    std::snprintf(time_buf, time_sz, "%02d:%02d", h, m);
    if (ampm_sz > 0)
      ampm_buf[0] = '\0';
  } else {
    const bool pm = h >= 12;
    int h12 = h % 12;
    if (h12 == 0)
      h12 = 12;
    std::snprintf(time_buf, time_sz, "%d:%02d", h12, m);
    std::snprintf(ampm_buf, ampm_sz, "%s", pm ? "PM" : "AM");
  }
}

struct OledProtectionConfig {
  ProtectionMode mode{ProtectionMode::BALANCED};
  uint32_t shift_interval_ms{20000u};  // 20 s default (configurable 10-60 s)
  int shift_range_px{2};               // bounded [0..2]
  uint32_t dim_after_ms{120000u};      // 2 min (0 = disabled)
  float dim_ratio_pct{25.0f};          // % of configured brightness (10-60%)
  uint32_t sleep_after_ms{900000u};    // 15 min (0 = disabled)
  bool auto_rotate{false};
  uint32_t rotate_interval_ms{60000u};
  uint32_t home_return_ms{120000u};    // 2 min inactivity return to home page (0 = disabled)
  int home_page{0};
  bool touch_to_wake{true};
  // Automatic safety expiration for OLED test patterns (white/checkerboard/orientation)
  uint32_t test_pattern_max_ms{120000u};  // 2 min
  // Anti-permanent-wake guard for notifications while user is idle:
  uint32_t notify_wake_max_ms{30000u};       // single notification wake cap
  uint32_t notify_wake_cooldown_ms{120000u}; // minimum 2 min gap between non-urgent wakes
  uint32_t notify_wake_window_ms{900000u};   // 15 min rolling window
  uint8_t notify_wake_max_in_window{3};      // max 3 non-urgent wakes per 15 min while absent
};

inline OledProtectionConfig preset_config(ProtectionMode mode) {
  OledProtectionConfig c{};
  c.mode = mode;
  switch (mode) {
    case ProtectionMode::MAX_PROTECTION:
      c.shift_interval_ms = 15000u;  // 15 s
      c.shift_range_px = 2;
      c.dim_after_ms = 60000u;       // 1 min
      c.dim_ratio_pct = 20.0f;
      c.sleep_after_ms = 300000u;    // 5 min
      c.rotate_interval_ms = 45000u;
      c.touch_to_wake = true;
      break;
    case ProtectionMode::ALWAYS_ON:
      c.shift_interval_ms = 20000u;  // 20 s
      c.shift_range_px = 2;
      c.dim_after_ms = 300000u;      // 5 min
      c.dim_ratio_pct = 35.0f;
      c.sleep_after_ms = 0u;         // auto-sleep disabled; dimming & pixel shift stay active
      c.rotate_interval_ms = 60000u;
      c.touch_to_wake = true;
      break;
    case ProtectionMode::BALANCED:
    default:
      c.shift_interval_ms = 20000u;  // 20 s
      c.shift_range_px = 2;
      c.dim_after_ms = 120000u;      // 2 min
      c.dim_ratio_pct = 25.0f;
      c.sleep_after_ms = 900000u;    // 15 min
      c.rotate_interval_ms = 60000u;
      c.touch_to_wake = true;
      break;
  }
  return c;
}

struct OledProtectionInputs {
  uint32_t now_ms{0};
  float configured_brightness_pct{100.0f}; // user Display brightness (0..100%)
  bool powering_off{false};
  bool ota_active{false};
  bool night_dark{false};       // true when night_engine wants display dark
  bool notify_active{false};    // true while notification card is on screen
  bool test_pattern_active{false};
  bool pages_begun{false};
  bool page_animating{false};
  int current_page{0};
};

struct OledProtectionDecision {
  OledPowerState state{OledPowerState::ON_ACTIVE};
  bool panel_on{true};
  float effective_brightness_pct{100.0f};
  int shift_x{0};
  int shift_y{0};
  bool request_page_advance{false};
  bool request_home_return{false};
  bool request_clear_test_pattern{false};
};

/// Verify a rendered bounding box [x0, x1) x [y0, y1) stays strictly inside [0, W) x [0, H)
/// for every bounded pixel shift (dx, dy) in [-range, +range]^2.
inline bool rect_safe_for_shift(int x0, int y0, int x1, int y1, int W, int H, int range_px) {
  const int r = std::max(0, range_px);
  return x0 - r >= 0 && y0 - r >= 0 && x1 + r <= W && y1 + r <= H;
}

class OledProtectionEngine {
 public:
  OledProtectionEngine() { this->cfg_ = preset_config(ProtectionMode::BALANCED); }

  void set_config(const OledProtectionConfig &cfg) {
    this->cfg_ = cfg;
    this->cfg_.shift_range_px = std::max(0, std::min(2, this->cfg_.shift_range_px));
    this->cfg_.shift_interval_ms = std::max<uint32_t>(10000u, std::min<uint32_t>(60000u, this->cfg_.shift_interval_ms));
    this->cfg_.dim_ratio_pct = std::max(10.0f, std::min(60.0f, this->cfg_.dim_ratio_pct));
  }
  const OledProtectionConfig &config() const { return this->cfg_; }

  /// Explicit user activity (touch, rear button wake, manual display switch ON).
  void note_user_activity(uint32_t now_ms) {
    this->last_user_activity_ms_ = now_ms;
    this->last_rotate_ms_ = now_ms;
    this->manual_off_ = false;
    this->notify_wake_until_ms_ = 0;
    this->notify_wake_count_ = 0;
  }

  /// Rear button click or Web UI Display switch toggled OFF.
  void set_manual_off(bool off, uint32_t now_ms) {
    this->manual_off_ = off;
    if (!off) {
      this->note_user_activity(now_ms);
    } else {
      this->notify_wake_until_ms_ = 0;
    }
  }
  bool manual_off() const { return this->manual_off_; }

  /// Touch event while display may be asleep/dimmed/manual-off.
  /// Returns true if the touch woke the display (caller MUST consume the gesture rather than
  /// flipping pages or dismissing notifications on the wake tap).
  bool on_touch(uint32_t now_ms, bool panel_currently_on) {
    if (!panel_currently_on) {
      if (!this->cfg_.touch_to_wake)
        return false;
      this->note_user_activity(now_ms);
      return true;
    }
    const bool was_dimmed = (this->last_state_ == OledPowerState::ON_DIMMED);
    this->note_user_activity(now_ms);
    return was_dimmed;
  }

  /// Request a temporary wake for a newly displayed notification WITHOUT resetting the user
  /// inactivity sleep clock. Enforces cooldown & rolling window cap so repeated alerts cannot
  /// hold the OLED permanently awake.
  bool request_notify_wake(uint32_t now_ms, uint32_t duration_ms, bool urgent, bool quiet_night) {
    if (this->manual_off_ || (quiet_night && !urgent))
      return false;
    if (this->notify_window_start_ms_ == 0 ||
        (now_ms - this->notify_window_start_ms_ >= this->cfg_.notify_wake_window_ms)) {
      this->notify_window_start_ms_ = now_ms;
      this->notify_wake_count_ = 0;
    }
    if (!urgent) {
      if (this->notify_wake_count_ >= this->cfg_.notify_wake_max_in_window)
        return false;
      if (this->last_notify_wake_ms_ != 0 &&
          (now_ms - this->last_notify_wake_ms_ < this->cfg_.notify_wake_cooldown_ms))
        return false;
    }
    const uint32_t cap = std::min(duration_ms, this->cfg_.notify_wake_max_ms);
    if (cap == 0)
      return false;
    this->notify_wake_until_ms_ = now_ms + cap;
    this->last_notify_wake_ms_ = now_ms;
    if (!urgent)
      this->notify_wake_count_++;
    return true;
  }

  void clear_notify_wake() { this->notify_wake_until_ms_ = 0; }

  OledProtectionDecision tick(const OledProtectionInputs &in) {
    if (!this->started_) {
      this->started_ = true;
      this->last_user_activity_ms_ = in.now_ms;
      this->last_shift_ms_ = in.now_ms;
      this->last_rotate_ms_ = in.now_ms;
    }

    // Track display test-pattern duration and expire automatically after test_pattern_max_ms (2 min).
    bool clear_test_pat = false;
    if (in.test_pattern_active) {
      if (!this->test_pat_active_) {
        this->test_pat_active_ = true;
        this->test_pat_start_ms_ = in.now_ms;
      } else if (this->cfg_.test_pattern_max_ms > 0u &&
                 (in.now_ms - this->test_pat_start_ms_ >= this->cfg_.test_pattern_max_ms)) {
        clear_test_pat = true;
        this->test_pat_active_ = false;
      }
    } else {
      this->test_pat_active_ = false;
    }

    // Expire temporary notification wake once card clears or duration elapses.
    if (!in.notify_active) {
      this->notify_wake_until_ms_ = 0;
    } else if (this->notify_wake_until_ms_ != 0 &&
               static_cast<int32_t>(in.now_ms - this->notify_wake_until_ms_) >= 0) {
      this->notify_wake_until_ms_ = 0;
    }

    const float cfg_b = std::isnan(in.configured_brightness_pct)
                            ? 100.0f
                            : std::max(0.0f, std::min(100.0f, in.configured_brightness_pct));
    const float dim_b = std::max(5.0f, std::min(cfg_b, cfg_b * (this->cfg_.dim_ratio_pct / 100.0f)));
    const uint32_t idle_ms = in.now_ms - this->last_user_activity_ms_;
    const bool notify_temp_wake = in.notify_active && this->notify_wake_until_ms_ != 0;

    OledProtectionDecision out{};
    out.request_clear_test_pattern = clear_test_pat;

    // Strict, predictable state priority hierarchy:
    if (in.powering_off) {
      out.state = OledPowerState::OFF_POWERING_DOWN;
      out.panel_on = false;
      out.effective_brightness_pct = cfg_b;
    } else if (in.ota_active) {
      out.state = OledPowerState::ON_OTA;
      out.panel_on = true;
      out.effective_brightness_pct = cfg_b;
    } else if (this->manual_off_) {
      out.state = OledPowerState::OFF_MANUAL;
      out.panel_on = false;
      out.effective_brightness_pct = cfg_b;
    } else if (in.night_dark && !notify_temp_wake) {
      out.state = OledPowerState::OFF_NIGHT;
      out.panel_on = false;
      out.effective_brightness_pct = dim_b;
    } else if (notify_temp_wake) {
      out.state = OledPowerState::ON_NOTIFY_WAKE;
      out.panel_on = true;
      out.effective_brightness_pct = cfg_b;
    } else if (this->cfg_.sleep_after_ms > 0u && idle_ms >= this->cfg_.sleep_after_ms) {
      out.state = OledPowerState::OFF_SLEEP;
      out.panel_on = false;
      out.effective_brightness_pct = dim_b;
    } else if (this->cfg_.dim_after_ms > 0u && idle_ms >= this->cfg_.dim_after_ms) {
      out.state = OledPowerState::ON_DIMMED;
      out.panel_on = true;
      out.effective_brightness_pct = dim_b;
    } else {
      out.state = OledPowerState::ON_ACTIVE;
      out.panel_on = true;
      out.effective_brightness_pct = cfg_b;
    }

    // Periodic bounded pixel shift (advances while panel is ON and no test pattern).
    if (out.panel_on && !in.test_pattern_active && this->cfg_.shift_range_px > 0 && this->cfg_.shift_interval_ms > 0) {
      const uint32_t steps = (in.now_ms - this->last_shift_ms_) / this->cfg_.shift_interval_ms;
      if (steps > 0) {
        this->last_shift_ms_ += steps * this->cfg_.shift_interval_ms;
        const uint32_t side = static_cast<uint32_t>(2 * this->cfg_.shift_range_px + 1);
        const uint32_t total = side * side;
        this->shift_idx_ = (this->shift_idx_ + steps) % total;
      }
      this->decode_shift_(this->shift_idx_, this->cfg_.shift_range_px, out.shift_x, out.shift_y);
    } else {
      out.shift_x = 0;
      out.shift_y = 0;
      this->last_shift_ms_ = in.now_ms;
    }

    // Navigation: optional auto-rotate OR automatic return to home page after inactivity.
    const bool nav_ready = out.panel_on && in.pages_begun && !in.notify_active && !in.page_animating &&
                           !in.test_pattern_active && !in.ota_active;
    if (nav_ready && this->cfg_.auto_rotate && this->cfg_.rotate_interval_ms > 0) {
      if (in.now_ms - this->last_rotate_ms_ >= this->cfg_.rotate_interval_ms) {
        this->last_rotate_ms_ = in.now_ms;
        out.request_page_advance = true;
      }
    } else {
      this->last_rotate_ms_ = in.now_ms;
      if (nav_ready && !this->cfg_.auto_rotate && this->cfg_.home_return_ms > 0u &&
          in.current_page != this->cfg_.home_page && idle_ms >= this->cfg_.home_return_ms) {
        out.request_home_return = true;
      }
    }

    this->last_state_ = out.state;
    this->last_decision_ = out;
    return out;
  }

  const OledProtectionDecision &last() const { return this->last_decision_; }
  OledPowerState state() const { return this->last_state_; }
  uint32_t idle_ms(uint32_t now) const { return now - this->last_user_activity_ms_; }

  static const char *state_label(OledPowerState s) {
    switch (s) {
      case OledPowerState::ON_ACTIVE: return "Active";
      case OledPowerState::ON_DIMMED: return "Dimmed";
      case OledPowerState::ON_NOTIFY_WAKE: return "Notify wake";
      case OledPowerState::ON_OTA: return "OTA active";
      case OledPowerState::OFF_SLEEP: return "Asleep (burn-in)";
      case OledPowerState::OFF_NIGHT: return "Off (night)";
      case OledPowerState::OFF_MANUAL: return "Off (manual)";
      default: return "Powering off";
    }
  }

 protected:
  static void decode_shift_(uint32_t idx, int r, int &dx, int &dy) {
    if (r <= 0) {
      dx = dy = 0;
      return;
    }
    const uint32_t side = static_cast<uint32_t>(2 * r + 1);
    const uint32_t total = side * side;
    const uint32_t centre_idx = static_cast<uint32_t>(r) * side + static_cast<uint32_t>(r);
    const uint32_t pos = (idx + centre_idx) % total;
    const uint32_t row = pos / side;
    uint32_t col = pos % side;
    if ((row & 1u) != 0u)
      col = side - 1u - col;
    dx = static_cast<int>(col) - r;
    dy = static_cast<int>(row) - r;
  }

  OledProtectionConfig cfg_{};
  bool started_{false};
  bool manual_off_{false};
  bool test_pat_active_{false};
  uint32_t test_pat_start_ms_{0};
  uint32_t last_user_activity_ms_{0};
  uint32_t last_shift_ms_{0};
  uint32_t last_rotate_ms_{0};
  uint32_t shift_idx_{0};

  uint32_t notify_wake_until_ms_{0};
  uint32_t last_notify_wake_ms_{0};
  uint32_t notify_window_start_ms_{0};
  uint8_t notify_wake_count_{0};

  OledPowerState last_state_{OledPowerState::ON_ACTIVE};
  OledProtectionDecision last_decision_{};
};

}  // namespace esphome::cgdn1_display
