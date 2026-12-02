from pathlib import Path

import esphome.codegen as cg
from esphome.components import esp32, logger
import esphome.config_validation as cv
from esphome.const import CONF_ID, CONF_PLATFORM
import esphome.final_validate as fv

CODEOWNERS = ["@nemethhh"]

CONF_FLASH_LOG = "flash_log"
CONF_TRIAL_MODE = "trial_mode"
CONF_NVS_READ_ONLY = "nvs_read_only"
CONF_PRESERVE_STOCK = "preserve_stock"
CONF_HOLD_POWER_LATCH = "hold_power_latch"
CONF_LOW_BATTERY_CUTOFF = "low_battery_cutoff"
CONF_SENSOR_BUS_RECOVERY = "sensor_bus_recovery"
CONF_FLASH_SIZE = "flash_size"
CONF_PARTITIONS = "partitions"

# The stock CGDN1 partition table. It has to match what is on the device (the
# stock bootloader and the stock firmware in the other slot use it), so this
# component always brings it and `esp32: partitions:` must not be set.
PARTITIONS_CSV = Path(__file__).parent / "cgdn1-partitions.csv"

# GNU linker --wrap symbols always active to prevent ESPHome/IDF recovery paths
# from wiping stock Wi-Fi/MQTT/HomeKit NVS partitions and immutable stock flash.
NVS_ERASE_WRAP_SYMBOLS = (
    "nvs_flash_erase",
    "nvs_flash_erase_partition",
    "nvs_flash_erase_partition_ptr",
)

# Partition-layer write/erase boundary wrappers (always active).
PARTITION_WRITE_WRAP_SYMBOLS = (
    "esp_partition_write",
    "esp_partition_write_raw",
    "esp_partition_erase_range",
)

# Additional linker --wrap symbols active when `nvs_read_only: true` (zero-write Trial mode).
# Blocks nvs_flash_init*() as well as nvs_open*() so IDF's PageManager::load() and
# Storage::init() recovery/cleanup code can never touch stock `nvs` (0x9000).
NVS_READONLY_WRAP_SYMBOLS = (
    "nvs_flash_init",
    "nvs_flash_init_partition",
    "nvs_flash_init_partition_ptr",
    "nvs_open",
    "nvs_open_from_partition",
)

# SDK config flags required to keep the stock 4.0.3 bootloader and stock NVS intact.
REQUIRED_SDKCONFIG = {
    "CONFIG_ESPTOOLPY_FLASHMODE_DIO": "y",
    "CONFIG_ESPTOOLPY_FLASHFREQ_80M": "y",
    "CONFIG_ESPTOOLPY_FLASHSIZE_4MB": "y",
    "CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE": "n",
    "CONFIG_ESP_WIFI_NVS_ENABLED": "n",
    "CONFIG_ESP_PHY_CALIBRATION_AND_DATA_STORAGE": "n",
}

cgdn1_boot_ns = cg.esphome_ns.namespace("cgdn1_boot")
Cgdn1Boot = cgdn1_boot_ns.class_("Cgdn1Boot", cg.Component)

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(Cgdn1Boot),
        # Every boot, mark the other OTA slot (the firmware ESPHome was installed
        # from, e.g. stock) as the next boot, so any reboot, crash or power cycle
        # returns to it. For a first, reversible try-out.
        cv.Optional(CONF_TRIAL_MODE, default=False): cv.boolean,
        # Zero-write Trial safeguard: blocks nvs_flash_init*(), nvs_open*() RW,
        # and all esp_partition_write*/erase_range calls on stock NVS partitions;
        # forbids persistent restore_value/RESTORE_* entities and flash_log.
        cv.Optional(CONF_NVS_READ_ONLY, default=False): cv.boolean,
        # Explicit stock-preservation build profile: forbids ESPHome OTA, browser OTA,
        # captive portal OTA, HA update entities, factory_reset, and flash_log at
        # config validation time AND blocks flash writes/erases to ota_0/ota_1 at link time.
        cv.Optional(CONF_PRESERVE_STOCK, default=False): cv.boolean,
        # Opt-in GPIO23 digital pad hold (gpio_hold_en) across software resets.
        # Disabled in initial trial; forbidden with trial_mode: true.
        cv.Optional(CONF_HOLD_POWER_LATCH, default=False): cv.boolean,
        # Opt-in low-battery runtime shutdown cutoff (< 3300 mV x 3 on battery).
        # Disabled in initial trial (monitor logs warnings only).
        cv.Optional(CONF_LOW_BATTERY_CUTOFF, default=False): cv.boolean,
        # Opt-in bounded automatic I2C0 sensor bus reset after 180 s total silence.
        # Disabled in initial trial to keep hardware behavior minimal and upstream-like.
        cv.Optional(CONF_SENSOR_BUS_RECOVERY, default=False): cv.boolean,
        # Persist the ESPHome log to the top 64 KB of the `test` partition. Opt-in;
        # forbidden under nvs_read_only or preserve_stock.
        cv.Optional(CONF_FLASH_LOG, default=False): cv.All(
            cv.boolean, cv.requires_component("logger")
        ),
    }
).extend(cv.COMPONENT_SCHEMA)


def _check_no_factory_reset(full_cfg):
    if "factory_reset" in full_cfg:
        raise cv.Invalid(
            "factory_reset is forbidden on CGDN1: it would invoke nvs_flash_erase() and threaten stock/HomeKit NVS"
        )
    for domain in ("button", "switch"):
        entries = full_cfg.get(domain) or []
        for entry in entries:
            if isinstance(entry, dict) and entry.get(CONF_PLATFORM) == "factory_reset":
                raise cv.Invalid(
                    f"`{domain}: platform: factory_reset` is forbidden on CGDN1 to protect stock/HomeKit NVS"
                )


def _check_stock_preservation(config, full_cfg):
    if "ota" in full_cfg:
        raise cv.Invalid(
            "`preserve_stock: true` forbids `ota:` (ESPHome / HTTP / web OTA would overwrite stock firmware in the other OTA slot)"
        )
    if "captive_portal" in full_cfg:
        raise cv.Invalid(
            "`preserve_stock: true` forbids `captive_portal:` (captive portal includes browser OTA upload)"
        )
    if "update" in full_cfg:
        raise cv.Invalid(
            "`preserve_stock: true` forbids `update:` (Home Assistant update entities can trigger OTA overwrites)"
        )
    if "web_server" in full_cfg:
        ws = full_cfg.get("web_server") or {}
        if not isinstance(ws, dict) or ws.get("ota") is not False:
            raise cv.Invalid(
                "`preserve_stock: true` forbids browser OTA on `web_server:` (set `ota: false` or remove `web_server:`)"
            )
    if config[CONF_FLASH_LOG]:
        raise cv.Invalid("`preserve_stock: true` forbids `flash_log: true`")


def _check_no_persistent_preferences(full_cfg):
    domains = ("globals", "number", "select", "datetime", "switch", "light", "fan", "climate", "text")
    for domain in domains:
        entries = full_cfg.get(domain) or []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            if entry.get("restore_value") is True:
                ident = entry.get("id") or entry.get("name") or domain
                raise cv.Invalid(
                    f"`nvs_read_only: true` forbids `restore_value: true` on `{domain}` entry `{ident}`"
                )
            restore_mode = entry.get("restore_mode")
            if isinstance(restore_mode, str) and restore_mode.upper().startswith("RESTORE_"):
                ident = entry.get("id") or entry.get("name") or domain
                raise cv.Invalid(
                    f"`nvs_read_only: true` forbids `restore_mode: {restore_mode}` on `{domain}` entry `{ident}`"
                )


def _final_validate(config):
    full_cfg = fv.full_config.get()
    esp32_conf = full_cfg.get("esp32", {})
    if CONF_PARTITIONS in esp32_conf:
        raise cv.Invalid(
            "cgdn1_boot brings the stock CGDN1 partition table: remove `partitions:` from `esp32:`"
        )
    if esp32_conf.get(CONF_FLASH_SIZE) != "4MB":
        raise cv.Invalid("the CGDN1 has 4MB of flash: set `flash_size: 4MB` in `esp32:`")

    framework = esp32_conf.get("framework", {})
    if framework.get("type") != "esp-idf":
        raise cv.Invalid("CGDN1 requires `esp32.framework.type: esp-idf`")

    advanced = framework.get("advanced", {})
    if advanced.get("enable_ota_rollback") is not False:
        raise cv.Invalid(
            "CGDN1 stock bootloader (IDF 4.0.3) has no rollback support: set `enable_ota_rollback: false`"
        )
    if advanced.get("ignore_efuse_mac_crc") is not True:
        raise cv.Invalid(
            "CGDN1 units have non-standard factory MAC eFuse CRC: set `ignore_efuse_mac_crc: true`"
        )

    sdkopts = framework.get("sdkconfig_options", {})
    for key, want in REQUIRED_SDKCONFIG.items():
        if str(sdkopts.get(key, "")).lower() != want:
            raise cv.Invalid(
                f"CGDN1 safety requires `esp32.framework.sdkconfig_options.{key}: \"{want}\"`"
            )

    _check_no_factory_reset(full_cfg)

    if config[CONF_PRESERVE_STOCK]:
        _check_stock_preservation(config, full_cfg)

    if config[CONF_TRIAL_MODE] and config[CONF_HOLD_POWER_LATCH]:
        raise cv.Invalid(
            "`hold_power_latch: true` cannot be combined with `trial_mode: true`: "
            "an unplanned crash returning to stock 4.8.5 would leave GPIO23 pad-held"
        )

    if config[CONF_NVS_READ_ONLY]:
        if config[CONF_FLASH_LOG]:
            raise cv.Invalid("`nvs_read_only: true` cannot be combined with `flash_log: true`")
        _check_no_persistent_preferences(full_cfg)

    return config


FINAL_VALIDATE_SCHEMA = _final_validate


async def to_code(config):
    esp32.add_extra_build_file("partitions.csv", PARTITIONS_CSV)
    cg.add_global(cg.RawStatement('#include "esphome/components/cgdn1_boot/cgdn1_boot.h"'))
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)

    # Always intercept all NVS erase APIs and partition write/erase boundaries at link time.
    for sym in NVS_ERASE_WRAP_SYMBOLS + PARTITION_WRITE_WRAP_SYMBOLS:
        cg.add_build_flag(f"-Wl,--wrap={sym}")
        cg.add_build_flag(f"-Wl,--undefined=__wrap_{sym}")

    if config[CONF_TRIAL_MODE]:
        cg.add_define("CGDN1_TRIAL_MODE")
    if config[CONF_PRESERVE_STOCK]:
        cg.add_define("CGDN1_PRESERVE_STOCK")
    if config[CONF_NVS_READ_ONLY]:
        cg.add_define("CGDN1_NVS_READ_ONLY")
        for sym in NVS_READONLY_WRAP_SYMBOLS:
            cg.add_build_flag(f"-Wl,--wrap={sym}")
            cg.add_build_flag(f"-Wl,--undefined=__wrap_{sym}")
    if config[CONF_HOLD_POWER_LATCH]:
        cg.add_define("CGDN1_HOLD_POWER_LATCH")
    if config[CONF_LOW_BATTERY_CUTOFF]:
        cg.add_define("CGDN1_LOW_BATTERY_CUTOFF")
    if config[CONF_SENSOR_BUS_RECOVERY]:
        cg.add_define("CGDN1_SENSOR_BUS_RECOVERY")
    if config[CONF_FLASH_LOG]:
        logger.request_log_listener()
        cg.add_define("CGDN1_FLASH_LOG")
        cg.add(var.start_flash_log())
