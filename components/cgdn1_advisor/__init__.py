"""CGDN1 Environmental Recommendation Engine & Sensor Trends (header-only pure C++ core)."""
import esphome.codegen as cg
import esphome.config_validation as cv

CODEOWNERS = ["@cgdn1-assistant"]

CONFIG_SCHEMA = cv.Schema({})


async def to_code(config):
    cg.add_global(cg.RawStatement('#include "esphome/components/cgdn1_advisor/trends.h"'))
    cg.add_global(cg.RawStatement('#include "esphome/components/cgdn1_advisor/advisor.h"'))
    cg.add_global(cg.RawStatement('#include "esphome/components/cgdn1_advisor/automation.h"'))
    cg.add_global(cg.RawStatement('#include "esphome/components/cgdn1_advisor/history_log.h"'))
    cg.add_global(cg.RawStatement('#include "esphome/components/cgdn1_display/room_profiles.h"'))
