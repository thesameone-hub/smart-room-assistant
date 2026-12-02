# OTA and recovery limitations

Retained stock bootloader has no automatic app rollback. Archive exact known-good firmware/hash privately before updating. Validate the selected app/profile, partitions, linked guards and preference migration. Later production OTA may overwrite the remaining stock app; do not promise permanent stock restoration.

| Path | Prerequisite | Limit |
|---|---|---|
| Previous-slot selection | Running firmware reachable and alternate image known good | Cannot fix early boot/both bad slots |
| Authenticated native OTA of known-good image | Working Wi-Fi/OTA in normal or Safe Mode | Writes inactive slot; needs compatible image/credentials |
| RTC-backed Safe Mode | Boot reaches its startup logic | Cannot fix invalid image/early IDF failure/inaccessible network |

Fallback AP is network recovery, not invalid-image repair. Ambiguous transfer needs independent boot verification, not unattended retry. No NVS/factory erasure, bootloader replacement or guaranteed case-closed recovery. Personalized binaries/backups stay private.

## Preference interruption evidence

The offline ESP-IDF 5.5.6 harness reproduced 4 of 84 legacy interruptions and 1 of 20 transitions to the 62-byte preference format with no usable record. A completed V4 write reopened correctly. Keep a separate settings snapshot before upgrades. Physical interruption behavior remains unverified.
