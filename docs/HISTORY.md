# V0.8 history: storage, reporting, migration and recovery

## What is stored

History lives on the Router. CGDN1 keeps two six-hour sparkline rings and a 16-record automation ring in RAM and adds no NVS keys.

| Item | Location | Bound |
|---|---|---|
| Live day files `day.<utc-day>.json` | `/tmp/cgdn1-dashboard/history` (collector account) | 48 half-hour rows and 192 events per day, under 48 KiB each |
| Restored day files | `/tmp/cgdn1-history-restore` (written by root) | Same format, retention window only |
| Disk archive | `<mount_point>/<directory>` | Same format, retention window only, 90 days maximum |
| Scheduled reports | `/tmp/cgdn1-dashboard/history/reports.json` | Last 7 day and night periods and 2 weeks |
| Report windows and deletion markers | `/etc/cgdn1-history` (dashboard account) | Written only on an explicit operator action |

Rows hold sample count, minimum, maximum and sum for CO₂, PM1.0, PM2.5, PM10, temperature and humidity, with minutes over four fixed CO₂ and PM2.5 levels, the lowest free heap, and modeled outdoor temperature, humidity, PM2.5, PM10 and US AQI. Missing minutes stay missing. Modeled values are forecasts, not outdoor measurements.

Events cover air status, predictions and scoring, finished device-side actions, rule outcomes (fired, rate limited, queue full), profile activations, focus phases, finished or cancelled timers and sessions, reminder and alarm state changes, infrastructure changes, and device connectivity and firmware. Each kind is limited to 64 per day; the excess is counted and shown as "Events dropped by daily limits". **Known `v1.0.0-rc3` defect:** device-side `rule` and `profile` records depend on `cgdn1/telemetry/history`, which in `packages/prod_mqtt.yaml` currently executes only inside the `daily_briefing_hour` check (`"Off"` by default). Unless a daily briefing is configured and fires, device `rule` and `profile` records do not reach the Router history archive (so History event logs, event CSV exports, and Activity rule/profile counts omit them), while half-hour sensor/outdoor charts (`rows`) and Router-observed events work normally.

## Automation and profile record contract

The firmware builds `cgdn1/telemetry/history` payloads (QoS 0, not retained, at most 512 B; **currently gated inside the `daily_briefing_hour` check in `packages/prod_mqtt.yaml`**, so skipped when `daily_briefing_hour` is `"Off"` or suppressed by notifications/quiet-night):

`{"v":1,"ts":…,"boot":…,"next":…,"night":[start,end],"r":[[sequence,kind,a,b,c,age_s],…]}`

- The newest records of a 16-entry RAM ring are repeated in every message, so a lost publication or a collector restart loses nothing while the record is still in the ring.
- `sequence` is contiguous within one `boot`. The Router identifies a record by boot and sequence, so replays and recovery merges never duplicate it.
- `ts - age_s` gives the event time with one-second device resolution.
- Skipped sequence numbers are stored as a `gap` event with the count. A restart is also a `gap` with an unknown count, because unpublished records disappear with the device's RAM.
- About ten records fit in one message. A burst larger than that between two publications is reported as a gap, not silently dropped.

Both broker accounts need one new ACL line each; see `router/history.acl`. Without them the rest of history works and no rule or profile records arrive.

## Reporting windows and scheduled reports

One Router setting serves the History view, the Overview report and scheduled reports:

- **Device night schedule** (default): night follows the device's night start and end rounded to half hours; day is the rest.
- **Independent windows**: operator-chosen day and night windows in half-hour steps.
- Until the Router has heard the device schedule, day is 00:00–00:00 and night 22:00–07:00.

Times are Router local time. Browser views apply the Router's current UTC offset, so a window that spans a daylight-saving change is computed with one offset in the browser. The collector writes reports on its first cycle, about every 11 minutes, and right after a window change or deletion. No browser is needed. Every report states observed minutes against window minutes.

## Collector process

`router/collector.sh` keeps one MQTT subscription piped into `collect.uc`. The connection markers are removed only when that pipe ends: the subscriber or reader exits, or two broker probes 30 s apart fail (a lost or hung broker is detected within about 70 s). Scheduled reports run as a separate background job after 80 s and then about every 11 minutes; a window change or deletion is picked up within 80 s. The recorder is rebuilt every 80 s and as soon as `deleted.json` changes, so a deletion is not overwritten and cached days do not accumulate. Checks: `tests/test_collector_v100.py` (host) and `tests/fixtures/v100-collector-router.sh` (Router, private broker).

Limit: a broker restart shorter than the probe interval is not seen; the subscriber reconnects by itself. If that broker did not keep retained messages, the last `status` stays until the device publishes again.

## Persistence policies

The experimental OpenWrt host may restart on a daily maintenance schedule. Set the policy in `/etc/cgdn1-dashboard/history.json`, owner root, mode `0644`:

```json
{"policy":"awake","mount_point":"/mnt/usb","directory":"cgdn1-history","smart_type":"sat","retention_days":90,"daily_wake_approved":false}
```

| Policy | Drive behaviour | Loss at the restart |
|---|---|---|
| `ram` (also: no file) | Never queried or written | Everything since the previous restart |
| `awake` | Used only when `smartctl -n standby` reports it is spinning | Minutes since the last successful write |
| `daily` | As `awake`, plus one pre-restart flush that may wake the drive, only with unsaved history | Minutes after that flush |

`daily` wakes the drive only when `daily_wake_approved` is also `true`. Known defect: the History view still shows "RAM only" when the unprivileged web CGI account cannot read `history.json`; check `Last disk run` instead.

The drive is queried at most every 30 minutes and written at most every 6 hours, plus the pre-restart attempt. Writes go to a temporary file and are renamed. A missing or unmounted drive is skipped and nothing is created below the mount point. After a restart, restore waits until the drive is spinning; until then reports show only live data. `smart_type` must match the working value in the existing NAS configuration. Restart `cgdn1-dashboard` after a change.

One-off run: `sh /usr/share/cgdn1-dashboard/router/history_archive.sh --once`. Exit 3 means the drive was asleep, unmounted or the copy failed.

## Deletion

History → Storage and export → Delete history removes one category recorded before now: indoor, outdoor, environment, productivity, automation, infrastructure or device. It uses the same guards as device control (control enabled, same origin, session token) and an explicit confirmation. The data disappears from views and exports at once, is removed from RAM files on the next report run, and from the disk archive at its next write. Deletion cannot be undone.

## Access note

The restored copy is readable by file name by other local Router accounts, because both the collector (reports) and the dashboard CGI must read it. It contains the same data the dashboard serves on the LAN.

## Migration from V0.6

- The display preference record (`IU` v8) and the 24 restored NVS keys are unchanged.
- V0.7 content (dwell and pin overrides, clock summary, widget pages, palette, LED behaviour, rules, profiles, touch mapping) is volatile on the device. Reapply it from the Router library after every device restart.
- No history is imported. Recording starts when the new collector starts.
- A `history.json` from an earlier V0.8 candidate used `"enabled"`; it is now ignored in favour of `"policy"`.

## NVS capacity

History writes no new persistent NVS preferences beyond the 24 restored keys (`IU` v8 record <= 85 B / five 32-byte entries). Read the live NVS available-entry counter on your device before updating and keep healthy headroom (`>= 88` entries recommended; see [Testing](TESTING.md)).

## Recovery

| Problem | Action |
|---|---|
| Corrupt or truncated day file | It is skipped; the dashboard reports the skipped count after a restore. Delete that one file if wanted. |
| History pages unavailable | Restore the backed-up dashboard web assets and `http.uc`. |
| Disk archive causes drive wake-ups | Delete `history.json` and restart `cgdn1-dashboard`. |
| Collector fault | Restore the backed-up `router/` files, init script and ACL. RAM history is discarded on restart; disk files are left untouched. |
| Firmware fault | Follow [OTA and recovery](OTA_AND_RECOVERY.md). Slot switching needs manual verification. |

## Synthetic host & router benchmark notes

90-day synthetic archive benchmarks (4,320 rows, 5,400 events, 1.8 MiB in tmpfs) executed against a RAM stand-in with stubbed `smartctl`:

| Measure | Result |
|---|---|
| Single 90-day query | about 2 s, 15 MiB peak RSS; paged at 15 days per request |
| One 15-day page over HTTP | 0.42 s (0.85 s when merging two copies), 275 KB |
| Four concurrent pages | 4 of 4 |
| Report run | 2.5 s, 3.3 MiB |
| 90-day flush to the RAM stand-in | 5 s |

These do not include real USB drive latency or physical production soak metrics. Keep a verified known-good image backup and measure live free heap/NVS headroom manually after installation.
