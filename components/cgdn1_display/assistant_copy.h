#pragma once

#include "esphome/components/cgdn1_advisor/advisor.h"
#include "esphome/components/cgdn1_display/ui_icons.h"

namespace esphome::cgdn1_display {

struct AssistantCopy {
  const char *headline;
  const char *detail;
  const UiIcon *icon;
};

inline AssistantCopy assistant_copy(cgdn1_advisor::AdviceCode code,
                                    cgdn1_advisor::OutdoorAir outdoor = cgdn1_advisor::OutdoorAir::UNKNOWN) {
  using cgdn1_advisor::AdviceCode;
  using cgdn1_advisor::OutdoorAir;
  const char *ventilation = outdoor == OutdoorAir::FAVORABLE ? "Ventilation may help" :
                            outdoor == OutdoorAir::UNKNOWN ? "Check outdoor air" : "Filtered fresh air";
  switch (code) {
    case AdviceCode::ALL_GOOD: return {"Air looks good", "Readings normal", &UI_ICON_CHECK_CIRCLE};
    case AdviceCode::SENSORS_WARMING: return {"Warming up", "Wait for sensors", &UI_ICON_HOURGLASS};
    case AdviceCode::SENSORS_UNAVAILABLE: return {"Air sensors offline", "Check sensors", &UI_ICON_HOURGLASS};
    case AdviceCode::SENSORS_INCOMPLETE: return {"Partial air data", "Waiting for data", &UI_ICON_HOURGLASS};
    case AdviceCode::SENSORS_STALE: return {"Air data stale", "Waiting for data", &UI_ICON_HOURGLASS};
    case AdviceCode::CO2_VERY_HIGH: return {"CO2 very high", ventilation, &UI_ICON_ALERT};
    case AdviceCode::CO2_HIGH: return {"CO2 high", ventilation, &UI_ICON_WIND};
    case AdviceCode::CO2_ELEVATED: return {"CO2 elevated", ventilation, &UI_ICON_WIND};
    case AdviceCode::PM25_ALERT: return {"PM2.5 very high", "Run purifier", &UI_ICON_PURIFIER};
    case AdviceCode::PM25_HIGH_CLOSE_WINDOW: return {"PM2.5 high", "Keep windows shut", &UI_ICON_PURIFIER};
    case AdviceCode::PM25_HIGH_OPEN_WINDOW: return {"PM2.5 high", "Ventilation may help", &UI_ICON_PURIFIER};
    case AdviceCode::PM25_HIGH_PURIFY: return {"PM2.5 high", "Run purifier", &UI_ICON_PURIFIER};
    case AdviceCode::PM25_ELEVATED: return {"PM2.5 elevated", "Consider purifier", &UI_ICON_PURIFIER};
    case AdviceCode::TEMP_HIGH: return {"Room is warm", "Cool room or use fan", &UI_ICON_THERMO_HOT};
    case AdviceCode::TEMP_LOW: return {"Room is cool", "Consider heating", &UI_ICON_THERMO_COLD};
    case AdviceCode::HUMI_HIGH: return {"High humidity", "Dehumidify", &UI_ICON_DROPLET_LG};
    case AdviceCode::HUMI_LOW: return {"Air is dry", "Consider humidifier", &UI_ICON_DROPLET_LG};
    case AdviceCode::CONFLICT_CO2_OUTDOOR_PM: return {"CO2 vs outdoor PM", "Brief air or filter", &UI_ICON_WIND};
    case AdviceCode::CONFLICT_BOTH_PM: return {"In & out PM high", "Prefer indoor filter", &UI_ICON_WINDOW_SHUT};
    case AdviceCode::ACTION_IN_PROGRESS: return {"Action tracked", "Monitoring change", &UI_ICON_WIND};
    case AdviceCode::ACTION_TARGET_REACHED: return {"Target reached", "Action goal met", &UI_ICON_CHECK_CIRCLE};
    case AdviceCode::PRED_CO2_APPROACHING: return {"CO2 rising soon", "Plan fresh air", &UI_ICON_WIND};
    case AdviceCode::PRED_PM25_APPROACHING: return {"PM2.5 rising", "Watch indoor sources", &UI_ICON_PURIFIER};
    case AdviceCode::VENT_OPPORTUNITY: return {"Good air window", "Outdoor PM is lower", &UI_ICON_WIND};
  }
  return {"Air status", "Waiting for data", &UI_ICON_HOURGLASS};
}

/// True when the advice text or its numbers were chosen using outdoor PM2.5.
inline bool advice_uses_outdoor(cgdn1_advisor::AdviceCode code, cgdn1_advisor::OutdoorAir outdoor) {
  using cgdn1_advisor::AdviceCode;
  switch (code) {
    case AdviceCode::CO2_VERY_HIGH: case AdviceCode::CO2_HIGH: case AdviceCode::CO2_ELEVATED:
    case AdviceCode::PM25_ALERT: case AdviceCode::PM25_HIGH_CLOSE_WINDOW:
    case AdviceCode::PM25_HIGH_OPEN_WINDOW: case AdviceCode::PM25_HIGH_PURIFY:
    case AdviceCode::PM25_ELEVATED: case AdviceCode::CONFLICT_CO2_OUTDOOR_PM:
    case AdviceCode::CONFLICT_BOTH_PM: case AdviceCode::VENT_OPPORTUNITY:
      return outdoor != cgdn1_advisor::OutdoorAir::UNKNOWN;
    default:
      return false;
  }
}

/// Hint for the actual slider position that snoozes the advice (0 left, 1 centre, 2 right).
/// Returns "" when no position snoozes, so nothing is advertised that the slider cannot do.
inline const char *assistant_hint(bool snoozed, int snooze_position = 2) {
  if (snoozed) return "Snoozed";
  switch (snooze_position) {
    case 0: return "Tap left: snooze";
    case 1: return "Tap centre: snooze";
    case 2: return "Tap right: snooze";
    default: return "";
  }
}

}  // namespace esphome::cgdn1_display
