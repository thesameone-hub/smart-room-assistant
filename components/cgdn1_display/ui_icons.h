// Independently drawn geometric monochrome icons. See assets/oled/icon-provenance.json.
#pragma once

#include <cstdint>

namespace esphome::cgdn1_display {

struct UiIcon {
  uint8_t w;
  uint8_t h;
  const uint16_t *rows;  // bit (15 - col) = pixel lit
};

template <typename Plot>
inline void draw_ui_icon(const UiIcon &icon, int x0, int y0, Plot &&plot) {
  for (int r = 0; r < icon.h; ++r) {
    const uint16_t bits = icon.rows[r];
    for (int c = 0; c < icon.w; ++c) {
      if (bits & (0x8000u >> c))
        plot(x0 + c, y0 + r);
    }
  }
}

// ============================================================================
// 16x16 Contextual Air Assistant Icons (10 icons)
// ============================================================================

// 1. Check circle (Air looks good / OK)
inline constexpr uint16_t UI_CHECK_CIRCLE_ROWS[16] = {
    0x0000, 0x0000, 0x1FF8, 0x2004, 0x4002, 0x4012, 0x4022, 0x4842, 0x4442, 0x4282, 0x4102, 0x4002, 0x2004, 0x1FF8, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_CHECK_CIRCLE{16, 16, UI_CHECK_CIRCLE_ROWS};

// 2. Wind / Ventilate (CO2 high / open window / freshen air)
inline constexpr uint16_t UI_WIND_ROWS[16] = {
    0x0000, 0x0000, 0x0000, 0x003C, 0x0040, 0x7F80, 0x0000, 0x0000, 0x3FFC, 0x0000, 0x0000, 0x7FC0, 0x0020, 0x001E, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_WIND{16, 16, UI_WIND_ROWS};

// 3. Air Purifier / Filter (PM2.5 elevated / high — run purifier)
inline constexpr uint16_t UI_PURIFIER_ROWS[16] = {
    0x0000, 0x0000, 0x1FF8, 0x1008, 0x1008, 0x17E8, 0x1008, 0x1008, 0x17E8, 0x1008, 0x1008, 0x13C8, 0x1008, 0x1FF8, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_PURIFIER{16, 16, UI_PURIFIER_ROWS};

// 4. Window shut / Shield (Keep windows closed — outdoor hazy)
inline constexpr uint16_t UI_WINDOW_SHUT_ROWS[16] = {
    0x0000, 0x0000, 0x0000, 0x3FFC, 0x2104, 0x2104, 0x2104, 0x27C4, 0x2104, 0x2104, 0x2104, 0x2104, 0x3FFC, 0x0000, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_WINDOW_SHUT{16, 16, UI_WINDOW_SHUT_ROWS};

// 5. Alert triangle (ALERT severity — severe CO2 or PM2.5)
inline constexpr uint16_t UI_ALERT_ROWS[16] = {
    0x0000, 0x0100, 0x0280, 0x0440, 0x0930, 0x0908, 0x1104, 0x2102, 0x4104, 0x2008, 0x1010, 0x0D10, 0x0220, 0x0140, 0x0080, 0x0000,
};
inline constexpr UiIcon UI_ICON_ALERT{16, 16, UI_ALERT_ROWS};

// 6. Warm thermometer (Room is warm)
inline constexpr uint16_t UI_THERMO_HOT_ROWS[16] = {
    0x0000, 0x0000, 0x0000, 0x0F04, 0x0918, 0x0920, 0x0900, 0x0906, 0x0938, 0x0900, 0x0900, 0x1080, 0x2040, 0x1080, 0x0F00, 0x0000,
};
inline constexpr UiIcon UI_ICON_THERMO_HOT{16, 16, UI_THERMO_HOT_ROWS};

// 7. Cool snowflake / thermometer (Room is cool)
inline constexpr uint16_t UI_THERMO_COLD_ROWS[16] = {
    0x0000, 0x0000, 0x0540, 0x0380, 0x0910, 0x0520, 0x0340, 0x3FFC, 0x0180, 0x0340, 0x0520, 0x0910, 0x0380, 0x0540, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_THERMO_COLD{16, 16, UI_THERMO_COLD_ROWS};

// 8. Humidity droplet (High or dry humidity)
inline constexpr uint16_t UI_DROPLET_LG_ROWS[16] = {
    0x0000, 0x0080, 0x0140, 0x0140, 0x0220, 0x0410, 0x0410, 0x0808, 0x0808, 0x1008, 0x1208, 0x0A08, 0x09D0, 0x0620, 0x01C0, 0x0000,
};
inline constexpr UiIcon UI_ICON_DROPLET_LG{16, 16, UI_DROPLET_LG_ROWS};

// 9. Hourglass (Sensors warming up / partial / stale)
inline constexpr uint16_t UI_HOURGLASS_ROWS[16] = {
    0x0000, 0x0000, 0x1FF8, 0x0810, 0x0810, 0x0810, 0x0420, 0x0240, 0x0180, 0x0240, 0x0420, 0x07E0, 0x0420, 0x1FF8, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_HOURGLASS{16, 16, UI_HOURGLASS_ROWS};

// 10. Snoozed bell (Advisory acknowledged / snoozed)
inline constexpr uint16_t UI_SNOOZE_ROWS[16] = {
    0x0000, 0x0000, 0x001E, 0x03E4, 0x0424, 0x081E, 0x0808, 0x1008, 0x1008, 0x1008, 0x1008, 0x1008, 0x3FFC, 0x0000, 0x03C0, 0x0000,
};
inline constexpr UiIcon UI_ICON_SNOOZE{16, 16, UI_SNOOZE_ROWS};

// ============================================================================
// 12x12 Compact Inline Metric, Trend & Status Icons (8 icons)
// ============================================================================

// 11. Compact thermometer (12x12 — clear stem + solid bulb)
inline constexpr uint16_t UI_THERMO_SM_ROWS[12] = {
    0x0000, 0x0F00, 0x0900, 0x0900, 0x0D00, 0x0D00, 0x0D00, 0x0D00, 0x1480, 0x2440, 0x1F80, 0x0000,
};
inline constexpr UiIcon UI_ICON_THERMO_SM{12, 12, UI_THERMO_SM_ROWS};

// 12. Compact humidity droplet (12x12 — distinct teardrop + highlight)
inline constexpr uint16_t UI_DROPLET_SM_ROWS[12] = {
    0x0000, 0x0200, 0x0500, 0x0900, 0x0880, 0x1080, 0x1040, 0x2840, 0x2840, 0x1780, 0x0F00, 0x0000,
};
inline constexpr UiIcon UI_ICON_DROPLET_SM{12, 12, UI_DROPLET_SM_ROWS};

// 13. Compact CO2 cloud (12x12)
inline constexpr uint16_t UI_CO2_SM_ROWS[12] = {
    0x0000, 0x0000, 0x1F80, 0x2040, 0x2040, 0x4F20, 0x2020, 0x2440, 0x2080, 0x1F80, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_CO2_SM{12, 12, UI_CO2_SM_ROWS};

// 14. Compact PM particles (12x12)
inline constexpr uint16_t UI_PM_SM_ROWS[12] = {
    0x0000, 0x0000, 0x3000, 0x3180, 0x0180, 0x0000, 0x0600, 0x0600, 0x0060, 0x3000, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_PM_SM{12, 12, UI_PM_SM_ROWS};

// 15. Compact Battery (12x12 — hidden on Clock when USB connected)
inline constexpr uint16_t UI_BATTERY_SM_ROWS[12] = {
    0x0000, 0x0000, 0x0000, 0x7F80, 0x40E0, 0x5EA0, 0x5EA0, 0x40E0, 0x7F80, 0x0000, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_BATTERY_SM{12, 12, UI_BATTERY_SM_ROWS};

// 16. Trend Up arrow (12x12 — stronger 2px shaft + clear arrowhead)
inline constexpr uint16_t UI_TREND_UP_ROWS[12] = {
    0x0000, 0x0000, 0x0000, 0x0FC0, 0x0140, 0x0140, 0x0240, 0x0440, 0x0400, 0x7800, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_TREND_UP{12, 12, UI_TREND_UP_ROWS};

// 17. Trend Down arrow (12x12 — stronger 2px shaft + clear arrowhead)
inline constexpr uint16_t UI_TREND_DOWN_ROWS[12] = {
    0x0000, 0x0000, 0x7800, 0x0400, 0x0440, 0x0240, 0x0140, 0x0140, 0x0FC0, 0x0000, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_TREND_DOWN{12, 12, UI_TREND_DOWN_ROWS};

// 18. Trend Flat / Stable (12x12)
inline constexpr uint16_t UI_TREND_FLAT_ROWS[12] = {
    0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x7FE0, 0x0000, 0x7FE0, 0x0000, 0x0000, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_TREND_FLAT{12, 12, UI_TREND_FLAT_ROWS};

// ============================================================================
// 12x12 Compact Outdoor Weather Icons (6 icons — WMO Open-Meteo ready for V0.3)
// ============================================================================

// 19. Clear Sun (12x12)
inline constexpr uint16_t UI_SUN_ROWS[12] = {
    0x0000, 0x0600, 0x2040, 0x0000, 0x0F00, 0x48A0, 0x50A0, 0x0900, 0x0F00, 0x2040, 0x0600, 0x0000,
};
inline constexpr UiIcon UI_ICON_SUN{12, 12, UI_SUN_ROWS};

// 20. Partly Cloudy (12x12)
inline constexpr uint16_t UI_PARTLY_CLOUDY_ROWS[12] = {
    0x0000, 0x1200, 0x1C00, 0x2200, 0x4200, 0x0000, 0x0780, 0x0840, 0x1020, 0x1FE0, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_PARTLY_CLOUDY{12, 12, UI_PARTLY_CLOUDY_ROWS};

// 21. Overcast Cloud (12x12)
inline constexpr uint16_t UI_CLOUD_ROWS[12] = {
    0x0000, 0x0000, 0x0000, 0x0380, 0x0240, 0x1C20, 0x2020, 0x4020, 0x7FE0, 0x1F80, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_CLOUD{12, 12, UI_CLOUD_ROWS};

// 22. Rain (12x12)
inline constexpr uint16_t UI_RAIN_ROWS[12] = {
    0x0000, 0x0000, 0x0380, 0x0240, 0x3C20, 0x4020, 0x7FE0, 0x0000, 0x1240, 0x2280, 0x2480, 0x0000,
};
inline constexpr UiIcon UI_ICON_RAIN{12, 12, UI_RAIN_ROWS};

// 23. Fog / Haze / Smoke (12x12)
inline constexpr uint16_t UI_HAZE_ROWS[12] = {
    0x0000, 0x0000, 0x0000, 0x7800, 0x07E0, 0x0000, 0x7FE0, 0x0000, 0x03E0, 0x3C00, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_HAZE{12, 12, UI_HAZE_ROWS};

// 24. Clear Night Moon (12x12)
inline constexpr uint16_t UI_MOON_ROWS[12] = {
    0x0000, 0x0000, 0x0E40, 0x14E0, 0x2840, 0x2800, 0x2800, 0x28C0, 0x2740, 0x1080, 0x0F80, 0x0000,
};
inline constexpr UiIcon UI_ICON_MOON{12, 12, UI_MOON_ROWS};

inline constexpr uint16_t UI_PARTLY_CLOUDY_NIGHT_ROWS[12] = {
    0x1800, 0x3000, 0x6000, 0x6000, 0x3400, 0x1980,
    0x3040, 0x6020, 0x4020, 0x7FC0, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_PARTLY_CLOUDY_NIGHT{12, 12, UI_PARTLY_CLOUDY_NIGHT_ROWS};

// ============================================================================
// 16x16 Infrastructure Icons (V0.4.5 OLED pages)
// ============================================================================

// 25. Downloads / Arrow tray (16x16)
inline constexpr uint16_t UI_DOWNLOAD_ROWS[16] = {
    0x0000, 0x0000, 0x0100, 0x0100, 0x0100, 0x0100, 0x1110, 0x0920, 0x0540, 0x0380, 0x2104, 0x2004, 0x2004, 0x3FFC, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_DOWNLOAD{16, 16, UI_DOWNLOAD_ROWS};

// 26. NAS / Drive enclosure (16x16)
inline constexpr uint16_t UI_DRIVE_ROWS[16] = {
    0x0000, 0x0000, 0x0000, 0x3FFC, 0x2004, 0x27E4, 0x2004, 0x2004, 0x3FFC, 0x2004, 0x2CF4, 0x2004, 0x3FFC, 0x0000, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_DRIVE{16, 16, UI_DRIVE_ROWS};

// 27. Backup shield / archive (16x16)
inline constexpr uint16_t UI_BACKUP_ROWS[16] = {
    0x0000, 0x0000, 0x0080, 0x01C0, 0x02A0, 0x3E80, 0x2200, 0x21FC, 0x2004, 0x2004, 0x27E4, 0x2004, 0x2004, 0x3FFC, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_BACKUP{16, 16, UI_BACKUP_ROWS};

// 28. Network / Router nodes (16x16)
inline constexpr uint16_t UI_NETWORK_ROWS[16] = {
    0x0000, 0x0000, 0x03C0, 0x0240, 0x0240, 0x03C0, 0x0100, 0x0100, 0x1FF8, 0x1008, 0x1008, 0x7C3E, 0x4422, 0x7C3E, 0x0000, 0x0000,
};
inline constexpr UiIcon UI_ICON_NETWORK{16, 16, UI_NETWORK_ROWS};

// ============================================================================
// 16x16 Refined Status Icons (V0.5.1 — distinct waiting/unknown/standby/failure)
// ============================================================================

// 29. Waiting / Pending clock (16x16 — neutral clock, never a checkmark)
inline constexpr uint16_t UI_WAITING_ROWS[16] = {
    0x07E0, 0x1818, 0x2004, 0x4182, 0x4182, 0x8181, 0x8181, 0x81F1,
    0x81F1, 0x8001, 0x8001, 0x4002, 0x4002, 0x2004, 0x1818, 0x07E0,
};
inline constexpr UiIcon UI_ICON_WAITING{16, 16, UI_WAITING_ROWS};

// 30. Unknown / Unrecorded state (16x16 — question circle)
inline constexpr uint16_t UI_UNKNOWN_ROWS[16] = {
    0x07E0, 0x1818, 0x2004, 0x43C2, 0x4662, 0x8661, 0x8061, 0x81C1,
    0x8181, 0x8181, 0x8001, 0x4182, 0x4182, 0x2004, 0x1818, 0x07E0,
};
inline constexpr UiIcon UI_ICON_UNKNOWN{16, 16, UI_UNKNOWN_ROWS};

// 31. Standby / Sleep crescent (16x16 — NAS HDD standby is normal)
inline constexpr uint16_t UI_STANDBY_ROWS[16] = {
    0x03C0, 0x0F00, 0x1C00, 0x383E, 0x3004, 0x6008, 0x6010, 0x603E,
    0x6000, 0x6000, 0x3004, 0x381C, 0x1FF8, 0x0FF0, 0x03C0, 0x0000,
};
inline constexpr UiIcon UI_ICON_STANDBY{16, 16, UI_STANDBY_ROWS};

// 32. Explicit Failure / Error (16x16 — X inside circle)
inline constexpr uint16_t UI_FAILURE_ROWS[16] = {
    0x07E0, 0x1818, 0x2004, 0x4002, 0x4662, 0x83C1, 0x8181, 0x8181,
    0x83C1, 0x8661, 0x8001, 0x4002, 0x4002, 0x2004, 0x1818, 0x07E0,
};
inline constexpr UiIcon UI_ICON_FAILURE{16, 16, UI_FAILURE_ROWS};

static constexpr int UI_ICON_COUNT = 33;

/// Map WMO weather code (Open-Meteo standard, -1 = unknown) + day/night to a compact 12x12 icon.
inline const UiIcon &weather_icon_for_wmo(int wmo_code, bool is_night) {
  if (wmo_code < 0)
    return is_night ? UI_ICON_MOON : UI_ICON_SUN;
  if (wmo_code == 0)
    return is_night ? UI_ICON_MOON : UI_ICON_SUN;
  if (wmo_code == 1 || wmo_code == 2)
    return is_night ? UI_ICON_PARTLY_CLOUDY_NIGHT : UI_ICON_PARTLY_CLOUDY;
  if (wmo_code == 3)
    return UI_ICON_CLOUD;
  if (wmo_code == 45 || wmo_code == 48)
    return UI_ICON_HAZE;
  return UI_ICON_RAIN;  // 51..99 drizzle/rain/snow/showers/thunderstorm
}

}  // namespace esphome::cgdn1_display
