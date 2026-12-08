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
#include <cstdlib>
#include <string>
#include <string_view>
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

/// Progressive exposure-reduction tiers for long-running static content (RAM-only).
/// Reduces cumulative exposure and differential luminance load; does not claim burn-in prevention.
enum class StaticProtectionTier : uint8_t {
  NONE = 0,        // 0..5 min (or during 15 s touch glance)
  ENHANCED = 1,    // >= 5 min panel-on dwell
  REDUCED = 2,     // >= 15 min panel-on dwell
  SIMPLIFIED = 3,  // >= 30 min panel-on dwell (low-density layout)
};

/// Digit-agnostic FNV-1a structural key so ticking timers ("24:59" -> "24:58") or updating
/// numeric notification text ("42%" -> "43%") keep the same key while page/title/id changes differ.
/// Never returns 0 (0 denotes no key).
inline uint32_t static_content_hash(uint8_t kind, uint32_t subkey, std::string_view text) {
  uint32_t h = 2166136261u;
  auto mix = [&](uint8_t b) {
    h ^= b;
    h *= 16777619u;
  };
  mix(kind);
  mix(static_cast<uint8_t>(subkey & 0xFFu));
  mix(static_cast<uint8_t>((subkey >> 8) & 0xFFu));
  mix(static_cast<uint8_t>((subkey >> 16) & 0xFFu));
  mix(static_cast<uint8_t>((subkey >> 24) & 0xFFu));
  mix(0x1Fu);
  for (char c : text) {
    if (c >= '0' && c <= '9')
      continue;
    mix(static_cast<uint8_t>(c));
  }
  return h ? h : 1u;
}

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
  p.shift_interval_s = static_cast<uint8_t>(std::max<int>(10, std::min<int>(120, p.shift_interval_s)));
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
  int shift_range_px{2};               // baseline range for every page, bounded [0..2]
  // Adaptive ceiling (0 = off). A page that proves more room (`OledProtectionInputs::shift_slack_px`)
  // may move up to min(slack, this) px; every other page keeps the baseline range above.
  int shift_adaptive_max_px{0};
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
  // Progressive exposure reduction for long-running static content (RAM-only, 0 NVS keys):
  uint32_t static_tier1_ms{300000u};           // >= 5 min panel-on dwell -> ENHANCED
  uint32_t static_tier2_ms{900000u};           // >= 15 min -> REDUCED
  uint32_t static_tier3_ms{1800000u};          // >= 30 min -> SIMPLIFIED
  uint32_t static_glance_ms{15000u};           // 15 s full-clarity touch glance without resetting dwell
  uint32_t static_off_reset_ms{300000u};       // 5 min continuous panel-off resets dwell
  uint32_t static_interrupt_grace_ms{120000u}; // 2 min brief-interruption resume window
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
  // Largest +-shift (px) the page being shown tolerates beyond the 2 px safe margin. The default
  // is the conservative baseline; only measured sparse layouts raise it (see shift_slack.h).
  int shift_slack_px{2};
  // Optional wider shift slack when static protection escalates (measured layouts only).
  int enhanced_shift_slack_px{2};
  int simplified_shift_slack_px{2};
  // Digit-agnostic structural identity & eligibility for long-running static exposure reduction.
  uint32_t static_content_key{0};
  bool long_static_eligible{false};
};

/// Hard ceiling for any adaptive shift.
constexpr int MAX_ADAPTIVE_SHIFT_PX = 6;

struct OledProtectionDecision {
  OledPowerState state{OledPowerState::ON_ACTIVE};
  bool panel_on{true};
  float effective_brightness_pct{100.0f};
  int shift_x{0};
  int shift_y{0};
  int shift_range{0};  // range the (shift_x, shift_y) pair was drawn from; <= 2 unless slack was granted
  bool request_page_advance{false};
  bool request_home_return{false};
  bool request_clear_test_pattern{false};
  StaticProtectionTier static_tier{StaticProtectionTier::NONE};
  bool simplified_layout{false};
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
    this->cfg_.shift_adaptive_max_px =
        this->cfg_.shift_range_px == 0 ? 0 : std::max(0, std::min(MAX_ADAPTIVE_SHIFT_PX, this->cfg_.shift_adaptive_max_px));
    this->cfg_.shift_interval_ms = std::max<uint32_t>(10000u, std::min<uint32_t>(120000u, this->cfg_.shift_interval_ms));
    this->cfg_.dim_ratio_pct = std::max(10.0f, std::min(60.0f, this->cfg_.dim_ratio_pct));
    if (this->cfg_.shift_range_px == 0) {
      this->shift_idx_ = 0;
      this->last_decision_.shift_x = 0;
      this->last_decision_.shift_y = 0;
    }
  }
  const OledProtectionConfig &config() const { return this->cfg_; }

  /// Explicit user activity (touch, rear button wake, manual display switch ON).
  /// Grants a brief 15 s full-clarity glance during static escalation without resetting dwell.
  void note_user_activity(uint32_t now_ms) {
    this->last_user_activity_ms_ = now_ms;
    this->last_rotate_ms_ = now_ms;
    this->manual_off_ = false;
    this->notify_wake_until_ms_ = 0;
    this->notify_wake_count_ = 0;
    this->user_action_wake_active_ = false;
    if (this->cfg_.static_glance_ms > 0u) {
      this->static_glance_active_ = true;
      this->static_glance_start_ms_ = now_ms;
    }
  }

  /// Rear button click or Web UI Display switch toggled OFF.
  void set_manual_off(bool off, uint32_t now_ms) {
    this->manual_off_ = off;
    if (!off) {
      this->note_user_activity(now_ms);
    } else {
      this->notify_wake_until_ms_ = 0;
      this->user_action_wake_active_ = false;
      this->static_glance_active_ = false;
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

  /// Request a one-shot temporary wake for an explicit remote/local user action (e.g. starting an
  /// activity) WITHOUT resetting the inactivity clock or consuming notification wake cooldown/budget.
  /// Capped at 15 s; does not extend while already active; respects manual-off, quiet night, OTA,
  /// and power-down; cleared on touch and manual display actions.
  static constexpr uint32_t USER_ACTION_WAKE_MAX_MS = 15000u;
  bool request_user_action_wake(uint32_t now_ms, uint32_t duration_ms, bool quiet_night) {
    if (this->manual_off_ || quiet_night ||
        this->last_state_ == OledPowerState::ON_OTA ||
        this->last_state_ == OledPowerState::OFF_POWERING_DOWN)
      return false;
    if (this->user_action_wake_active_) {
      if (now_ms - this->user_action_wake_start_ms_ < this->user_action_wake_dur_ms_)
        return false;
      this->user_action_wake_active_ = false;
    }
    const uint32_t cap = std::min<uint32_t>(duration_ms, uint32_t{USER_ACTION_WAKE_MAX_MS});
    if (cap == 0)
      return false;
    this->user_action_wake_active_ = true;
    this->user_action_wake_start_ms_ = now_ms;
    this->user_action_wake_dur_ms_ = cap;
    return true;
  }

  OledProtectionDecision tick(const OledProtectionInputs &in) {
    if (!this->started_) {
      this->started_ = true;
      this->last_user_activity_ms_ = in.now_ms;
      this->last_shift_ms_ = in.now_ms;
      this->last_rotate_ms_ = in.now_ms;
      this->last_static_tick_ms_ = in.now_ms;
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
    // Expire temporary user-action wake once duration elapses (or during OTA / power-down).
    if (this->user_action_wake_active_ &&
        (in.powering_off || in.ota_active ||
         (in.now_ms - this->user_action_wake_start_ms_ >= this->user_action_wake_dur_ms_))) {
      this->user_action_wake_active_ = false;
    }

    const float cfg_b = std::isnan(in.configured_brightness_pct)
                            ? 100.0f
                            : std::max(0.0f, std::min(100.0f, in.configured_brightness_pct));
    const float dim_b = std::max(5.0f, std::min(cfg_b, cfg_b * (this->cfg_.dim_ratio_pct / 100.0f)));
    const uint32_t idle_ms = in.now_ms - this->last_user_activity_ms_;
    const bool notify_temp_wake = in.notify_active && this->notify_wake_until_ms_ != 0;
    const bool temp_wake = notify_temp_wake || this->user_action_wake_active_;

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
    } else if (in.night_dark && !temp_wake) {
      out.state = OledPowerState::OFF_NIGHT;
      out.panel_on = false;
      out.effective_brightness_pct = dim_b;
    } else if (temp_wake) {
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

    // Progressive long-running static-content dwell tracking (evaluated AFTER power hierarchy so
    // dimming, sleep, night-off, and temporary wake caps are never delayed or bypassed).
    if (this->static_glance_active_ &&
        (this->cfg_.static_glance_ms == 0u ||
         (in.now_ms - this->static_glance_start_ms_ >= this->cfg_.static_glance_ms))) {
      this->static_glance_active_ = false;
    }

    if (!out.panel_on) {
      if (!this->panel_off_active_) {
        this->panel_off_active_ = true;
        this->panel_off_since_ms_ = in.now_ms;
      } else if (this->cfg_.static_off_reset_ms > 0u &&
                 (in.now_ms - this->panel_off_since_ms_ >= this->cfg_.static_off_reset_ms)) {
        this->reset_all_static_dwell_();
      }
      this->last_static_tick_ms_ = in.now_ms;
    } else {
      if (this->panel_off_active_) {
        if (this->cfg_.static_off_reset_ms > 0u &&
            (in.now_ms - this->panel_off_since_ms_ >= this->cfg_.static_off_reset_ms)) {
          this->reset_all_static_dwell_();
        }
        this->panel_off_active_ = false;
        this->last_static_tick_ms_ = in.now_ms;
      }
      if (in.test_pattern_active || in.ota_active) {
        this->last_static_tick_ms_ = in.now_ms;
      } else if (in.long_static_eligible && in.static_content_key != 0u) {
        if (in.static_content_key != this->active_static_key_) {
          if (this->active_static_key_ != 0u && this->static_on_ms_ > 0u) {
            this->save_static_dwell_(this->active_static_key_, this->static_on_ms_, in.now_ms);
          }
          this->static_on_ms_ = this->take_saved_static_dwell_(in.static_content_key, in.now_ms);
          this->active_static_key_ = in.static_content_key;
          this->last_static_tick_ms_ = in.now_ms;
        } else {
          const uint32_t dt = in.now_ms - this->last_static_tick_ms_;
          this->static_on_ms_ = (UINT32_MAX - this->static_on_ms_ < dt) ? UINT32_MAX : (this->static_on_ms_ + dt);
          this->last_static_tick_ms_ = in.now_ms;
        }
      } else {
        if (this->active_static_key_ != 0u && this->static_on_ms_ > 0u) {
          this->save_static_dwell_(this->active_static_key_, this->static_on_ms_, in.now_ms);
        }
        this->active_static_key_ = 0u;
        this->static_on_ms_ = 0u;
        this->last_static_tick_ms_ = in.now_ms;
      }
    }

    StaticProtectionTier raw_tier = StaticProtectionTier::NONE;
    if (out.panel_on && !in.test_pattern_active && !in.ota_active &&
        in.long_static_eligible && in.static_content_key != 0u) {
      if (this->cfg_.static_tier3_ms > 0u && this->static_on_ms_ >= this->cfg_.static_tier3_ms) {
        raw_tier = StaticProtectionTier::SIMPLIFIED;
      } else if (this->cfg_.static_tier2_ms > 0u && this->static_on_ms_ >= this->cfg_.static_tier2_ms) {
        raw_tier = StaticProtectionTier::REDUCED;
      } else if (this->cfg_.static_tier1_ms > 0u && this->static_on_ms_ >= this->cfg_.static_tier1_ms) {
        raw_tier = StaticProtectionTier::ENHANCED;
      }
    }
    out.static_tier = this->static_glance_active_ ? StaticProtectionTier::NONE : raw_tier;
    out.simplified_layout = (out.static_tier == StaticProtectionTier::SIMPLIFIED);

    // Monotonic hardware contrast cap (applies on both Panel A and Panel B; never brightens).
    if (out.panel_on && out.static_tier != StaticProtectionTier::NONE) {
      const float tier_ratio = out.static_tier == StaticProtectionTier::SIMPLIFIED ? 0.45f
                             : (out.static_tier == StaticProtectionTier::REDUCED ? 0.60f : 0.85f);
      const float tier_cap = std::min(cfg_b, std::max(5.0f, cfg_b * tier_ratio));
      out.effective_brightness_pct = std::min(out.effective_brightness_pct, tier_cap);
    }

    // Periodic bounded pixel shift (advances while panel is ON and no test pattern).
    uint32_t eff_shift_ms = this->cfg_.shift_interval_ms;
    if (out.static_tier == StaticProtectionTier::ENHANCED) {
      eff_shift_ms = std::min<uint32_t>(eff_shift_ms, 15000u);
    } else if (out.static_tier >= StaticProtectionTier::REDUCED) {
      eff_shift_ms = std::min<uint32_t>(eff_shift_ms, 12000u);
    }
    if (out.panel_on && !in.test_pattern_active && this->cfg_.shift_range_px > 0 && eff_shift_ms > 0) {
      const uint32_t steps = (in.now_ms - this->last_shift_ms_) / eff_shift_ms;
      if (steps > 0) {
        this->last_shift_ms_ += steps * eff_shift_ms;
        this->shift_idx_ += steps;  // free-running; each range maps it onto its own cycle
      }
      int r = this->cfg_.shift_range_px;
      int eff_slack = in.shift_slack_px;
      if (out.simplified_layout)
        eff_slack = std::max(eff_slack, in.simplified_shift_slack_px);
      else if (out.static_tier >= StaticProtectionTier::ENHANCED)
        eff_slack = std::max(eff_slack, in.enhanced_shift_slack_px);
      if (this->cfg_.shift_adaptive_max_px > r && !in.page_animating)
        r = std::min(this->cfg_.shift_adaptive_max_px, std::max(r, std::min(eff_slack, MAX_ADAPTIVE_SHIFT_PX)));
      out.shift_range = r;
      if (r <= 2)
        this->decode_shift_(this->shift_idx_, r, out.shift_x, out.shift_y);
      else
        this->decode_phased_(this->shift_idx_, r, out.shift_x, out.shift_y);
    } else {
      out.shift_x = 0;
      out.shift_y = 0;
      if (this->cfg_.shift_range_px == 0)
        this->shift_idx_ = 0;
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
  uint32_t static_on_ms() const { return this->static_on_ms_; }
  StaticProtectionTier static_tier() const { return this->last_decision_.static_tier; }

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

  static const char *state_code(OledPowerState s) {
    switch (s) {
      case OledPowerState::ON_ACTIVE: return "active";
      case OledPowerState::ON_DIMMED: return "dimmed";
      case OledPowerState::ON_NOTIFY_WAKE: return "notify_wake";
      case OledPowerState::ON_OTA: return "ota";
      case OledPowerState::OFF_SLEEP: return "sleep";
      case OledPowerState::OFF_NIGHT: return "night";
      case OledPowerState::OFF_MANUAL: return "manual_off";
      default: return "power_off";
    }
  }

  /// Draw the (dx, dy) pair of step `idx` for a wide range (r > 2) so exposure spreads early.
  /// The (2r+1)^2 grid is split into s*s interleaved lattices of pitch s = (r+1)/2; each lattice is
  /// walked in a serpentine, so a short stay already covers the whole range coarsely instead of
  /// filling one edge first. Every grid point is visited exactly once per cycle.
  static void decode_phased_(uint32_t idx, int r, int &dx, int &dy) {
    const int n = 2 * r + 1;
    const int s = (r + 1) / 2;
    uint32_t k = idx % static_cast<uint32_t>(n * n);
    const int first = (r % s) + (r % s) * s;  // lattice that contains the centre starts the cycle
    int prev_x = 0, prev_y = 0;               // where the previous lattice ended
    for (int i = 0; i < s * s; ++i) {
      const int p = (first + i) % (s * s);
      const int px = p % s, py = p / s;
      const int nx = (n - 1 - px) / s + 1, ny = (n - 1 - py) / s + 1;
      const uint32_t count = static_cast<uint32_t>(nx * ny);
      const int sx0 = px - r, sy0 = py - r;                                   // serpentine start
      const int ex0 = px + (((ny - 1) & 1) ? 0 : (nx - 1) * s) - r, ey0 = py + (ny - 1) * s - r;  // its end
      // Walk the lattice backwards when that begins closer to where the previous one ended.
      const bool backwards = i > 0 && (std::abs(ex0 - prev_x) + std::abs(ey0 - prev_y)) <
                                          (std::abs(sx0 - prev_x) + std::abs(sy0 - prev_y));
      if (k < count) {
        if (backwards) k = count - 1 - k;
        const int row = static_cast<int>(k) / nx;
        int col = static_cast<int>(k) % nx;
        if (row & 1) col = nx - 1 - col;
        dx = px + col * s - r;
        dy = py + row * s - r;
        return;
      }
      k -= count;
      prev_x = backwards ? sx0 : ex0;
      prev_y = backwards ? sy0 : ey0;
    }
    dx = dy = 0;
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

  struct SavedStaticDwell {
    uint32_t key{0};
    uint32_t on_ms{0};
    uint32_t left_ms{0};
  };

  void reset_all_static_dwell_() {
    this->active_static_key_ = 0u;
    this->static_on_ms_ = 0u;
    for (auto &s : this->saved_static_)
      s = {};
  }

  void save_static_dwell_(uint32_t key, uint32_t on_ms, uint32_t now_ms) {
    if (key == 0u || on_ms == 0u || this->cfg_.static_interrupt_grace_ms == 0u)
      return;
    for (auto &s : this->saved_static_) {
      if (s.key == key) {
        s.on_ms = on_ms;
        s.left_ms = now_ms;
        return;
      }
    }
    for (auto &s : this->saved_static_) {
      if (s.key == 0u || (now_ms - s.left_ms > this->cfg_.static_interrupt_grace_ms)) {
        s = {key, on_ms, now_ms};
        return;
      }
    }
    // Preserve the longer-accumulated dwell when both slots are active within the grace window.
    auto &victim = (this->saved_static_[0].on_ms <= this->saved_static_[1].on_ms)
                       ? this->saved_static_[0]
                       : this->saved_static_[1];
    victim = {key, on_ms, now_ms};
  }

  uint32_t take_saved_static_dwell_(uint32_t key, uint32_t now_ms) {
    if (key == 0u)
      return 0u;
    for (auto &s : this->saved_static_) {
      if (s.key == key) {
        const SavedStaticDwell found = s;
        s = {};
        if (this->cfg_.static_interrupt_grace_ms > 0u &&
            (now_ms - found.left_ms <= this->cfg_.static_interrupt_grace_ms)) {
          return found.on_ms;
        }
        return 0u;
      }
    }
    return 0u;
  }

  bool user_action_wake_active_{false};
  uint32_t user_action_wake_start_ms_{0};
  uint32_t user_action_wake_dur_ms_{0};

  uint32_t active_static_key_{0};
  uint32_t static_on_ms_{0};
  uint32_t last_static_tick_ms_{0};
  bool panel_off_active_{false};
  uint32_t panel_off_since_ms_{0};
  bool static_glance_active_{false};
  uint32_t static_glance_start_ms_{0};
  SavedStaticDwell saved_static_[2]{};

  OledPowerState last_state_{OledPowerState::ON_ACTIVE};
  OledProtectionDecision last_decision_{};
};

}  // namespace esphome::cgdn1_display
