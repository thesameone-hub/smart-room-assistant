# Install or update Smart Room Assistant

| Your starting point | Where to begin |
| --- | --- |
| You want to see how it works | Try the [dashboard demo](../README.md#try-the-dashboard-without-a-device). You can do this without a monitor or MQTT broker. |
| Your monitor still runs Qingping firmware | Read the [stock installation status](STOCK_INSTALLATION.md). A first installation from stock into this project is still unqualified. |
| Your monitor runs a compatible ESPHome build | Check the [hardware matrix](HARDWARE_COMPATIBILITY.md) and [recovery limits](OTA_AND_RECOVERY.md), then follow the build and update steps below. |

## Build on Windows x64

1. Extract the source and open PowerShell in the folder containing `cgdn1_prod.yaml`.
2. Follow the [README build setup](../README.md#1-prepare-the-build-tools) to install the locked dependencies with Python 3.12. The first compile downloads the ESPHome toolchain.
3. Create `secrets.yaml` from [the example](../secrets.example.yaml). Add 2.4 GHz Wi-Fi details, a generated API encryption key, and unique OTA, fallback AP, and device web credentials. Connected also requires broker details. Keep the file and your built images private.
4. Select `cgdn1_prod.yaml` for Standalone or `cgdn1_prod_mqtt.yaml` for Connected and optional Infrastructure. Run `esphome config` and `esphome compile` for that same file using the [README commands](../README.md#3-check-the-configuration-and-build). These commands only build and validate locally.

## Update an existing compatible ESPHome device

1. Confirm the hardware, partition layout, and current authenticated native OTA access. Archive your known-good image, credentials, and settings privately before changing anything.
2. Run the [image, link, and NVS checks](TESTING.md#check-the-exact-build) on the application you compiled. Resolve failures or skips before attempting OTA.
3. Use the existing authenticated native OTA path with stable USB power and the current device's OTA credentials. Select the checked application image. A merged factory image is unsuitable for this update path. The USB-C port supplies power and the retained bootloader and partition table are required.
4. Wait for the monitor to boot. Confirm indoor sensor values, OLED and touch behavior, the authenticated web interface, and the settings you expect. Connected users should also check broker status. For an ambiguous transfer or an unreachable device, follow the [recovery guide](OTA_AND_RECOVERY.md).

The Trial configuration is available for build and research use. A later production OTA can overwrite the remaining stock app.
