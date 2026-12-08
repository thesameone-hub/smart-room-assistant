# OTA and recovery limitations

The retained stock IDF 4.0.3 bootloader and partition table (`components/cgdn1_boot/cgdn1-partitions.csv`: `ota_0` at `0x10000` `0x1E0000`, `ota_1` at `0x1F0000` `0x1E0000`, `otadata` at `0xD000` `0x2000`, `nvs` at `0x9000` `0x4000`) have no automatic application rollback (`enable_ota_rollback: false`, `CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE: "n"`). Archive exact known-good firmware/hash privately before updating. Validate the selected app/profile, partitions, linked guards, and preference migration. Later production OTA may overwrite the remaining stock app; do not promise permanent stock restoration.

| Path | Prerequisite | Limit |
| --- | --- | --- |
| Previous-slot selection (`boot_other_slot()`) | Running firmware reachable (`Switch slot (armed)` in Web UI) and alternate slot holds a known-good image | Writes `otadata` and reboots; cannot fix early boot failure or two bad slots |
| Authenticated native OTA of known-good image | Working Wi-Fi/OTA in normal or Safe Mode (`ota_password`) | Writes inactive slot; needs compatible image and credentials |
| RTC-backed Safe Mode (`safe_mode` in `cgdn1_prod.yaml`) | Boot reaches Safe Mode startup logic (`5` incomplete boots, `boot_is_good_after: 60s`, `5min` reboot timeout, `storage: rtc`) | Zero NVS wear, but cannot fix an invalid image, early IDF failure, or unreachable Wi-Fi |

Fallback AP (`ap_timeout: 1min`, captive portal) is network recovery, not invalid-image repair. Ambiguous transfers need independent boot verification, not unattended retry. No NVS/factory erasure, bootloader replacement, or guaranteed case-closed recovery exists without UART disassembly. Personalized binaries and backups stay private.

## Preference interruption evidence

The offline ESP-IDF 5.5.6 harness (`tests/test_idf_preference_recovery.py`) reproduced `4` of `84` legacy interruptions and `1` of `20` transitions to the `62`-byte preference format with no usable record. A completed write reopened correctly. Keep a separate settings snapshot (`tools/cgdn1_display_settings.py`) before upgrades. Physical interruption behavior remains unverified.
