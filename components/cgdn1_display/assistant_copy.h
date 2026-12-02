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
  }
  return {"Air status", "Waiting for data", &UI_ICON_HOURGLASS};
}

inline const char *assistant_hint(bool snoozed) {
  return snoozed ? "Snoozed" : "Tap centre: snooze";
}

}  // namespace esphome::cgdn1_display
