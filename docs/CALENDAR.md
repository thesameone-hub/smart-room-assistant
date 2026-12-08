# Read-Only Calendar & Daily Briefings

> **Status:** Disabled by default and **not production verified**. Enable only for experimental local testing.

## Maintainer configuration (Router-side ICS)

`integrations/calendar/cgdn1-calendar.uc` parses a local `.ics` file into a compact retained MQTT payload on `home/calendar/events` (`<= 512 B`, schema `v: 1`), driven by `cgdn1-calendar.sh` and the disabled-by-default procd service `cgdn1-calendar.init`.

### Router install steps (untested on Router; requires explicit approval)

1. Create an unprivileged service account `cgdn1-calendar:cgdn1-calendar` (for example UID/GID `32776:32776`, `/bin/false`, no home login).
2. Install the files with least-privilege modes:
   - `integrations/calendar/cgdn1-calendar.uc` -> `/usr/libexec/cgdn1-calendar.uc` (`root:root`, `0644`)
   - `integrations/calendar/cgdn1-calendar.sh` -> `/usr/libexec/cgdn1-calendar` (`root:root`, `0755`)
   - `integrations/calendar/cgdn1-calendar.init` -> `/etc/init.d/cgdn1-calendar` (`root:root`, `0755`)
3. Create `/etc/cgdn1-calendar/` (`root:cgdn1-calendar`, `0750`) and place:
   - `/etc/cgdn1-calendar/calendar.conf` (`root:cgdn1-calendar`, `0640`), copied from `integrations/calendar/calendar.conf.example`:
     ```text
     config calendar 'main'
         option ics_path '/tmp/cgdn1-calendar/source.ics'
         option tz_offset_min '0'
         option state_dir '/tmp/cgdn1-calendar'
         option src 'ics'
         option poll_seconds '300'
     ```
   - `/etc/cgdn1-calendar/mosquitto_pub` (`root:cgdn1-calendar`, `0640`) using the same `mosquitto_pub` client-credential file format as `cgdn1-weather`, `cgdn1-nas`, and `cgdn1-backup` (kept strictly outside Git).
4. Add Mosquitto ACL lines (text only; apply privately in `/etc/mosquitto/cgdn1.acl` alongside a dedicated publisher password entry in `/etc/mosquitto/cgdn1.passwd`, binding `192.0.2.3:1883` example LAN address):
   ```text
   user calendar-publisher
   topic write home/calendar/events

   # Under the existing CGDN1 device account:
   topic read home/calendar/events
   ```
5. Place or sync the read-only `.ics` export to `ics_path` out of band (for example exported from `calendar.example.invalid` into `/tmp/cgdn1-calendar/source.ics`).
6. The procd service stays **disabled** until the opt-in sentinel file exists:
   ```sh
   touch /etc/cgdn1-calendar/enabled
   chmod 0644 /etc/cgdn1-calendar/enabled
   /etc/init.d/cgdn1-calendar enable
   /etc/init.d/cgdn1-calendar start
   ```
   Remove `/etc/cgdn1-calendar/enabled` and stop/disable the service to revert.

## Home Assistant read-only option (documentation only)

If Home Assistant already holds the calendar, publish the identical flat JSON payload directly to `home/calendar/events` (retained) using `calendar.get_events` — no ICS file or router parser is required:

```yaml
alias: CGDN1 publish read-only calendar
triggers:
  - trigger: time_pattern
    minutes: "/15"
actions:
  - action: calendar.get_events
    target:
      entity_id: calendar.room_example
    data:
      duration: { days: 7 }
    response_variable: cal
  - action: mqtt.publish
    data:
      topic: home/calendar/events
      retain: true
      qos: 1
      payload: >-
        {% set evs = cal['calendar.room_example'].events[:5] %}
        {% set ns = namespace(out={'v': 1, 'ts': now().timestamp()|int, 'src': 'ha', 'n': evs|length}) %}
        {% for e in evs %}
          {% set s = as_timestamp(e.start)|int %}
          {% set en = as_timestamp(e.end)|int %}
          {% set ad = 1 if 'T' not in e.start else 0 %}
          {% set eid = ('%08x' % ((e.summary ~ '|' ~ s)|hash('crc32')|int(base=16) if false else (s % 4294967296))) %}
          {% set t = (e.summary | replace('|', '-') | truncate(24, True, '')) %}
          {% set ns.out = dict(ns.out, **{'e' ~ loop.index0: eid ~ '|' ~ s ~ '|' ~ en ~ '|' ~ ad ~ '|' ~ t}) %}
        {% endfor %}
        {{ ns.out | to_json }}
```

*(In production HA templates, derive the 8-hex event id from a stable hash of `uid`/`summary + start` so repeated refreshes stay idempotent.)*

## Daily Briefings

`components/cgdn1_display/briefing.h` provides pure header-only `morning_briefing()` and `overnight_briefing()` functions that summarize night air quality (CO2 min/max, PM2.5, indoor temperature, alert count), outdoor forecast, next calendar event, and pending reminder count into at most 3 deterministic printable-ASCII lines of `<= 22` characters each, printing `unknown` whenever an input is stale. Briefings add zero NVS keys and no second notification engine: the MQTT profile exposes `daily_briefing_hour` (`select`, `restore_value: false`, default `"Off"`, hours `00:00`–`23:00`; hours `>= 18:00` use `overnight_briefing()`), gates delivery to at most one notification per local day in RAM (`DailyBriefingGate::allow_daily`), respects `notify_enabled` and quiet hours (`notify_quiet_night && night_engine.active()`), and pushes the formatted body into the existing `cgdn1_notify::Queue`.

## What is shown on the OLED

- **Calendar reminders (reused Productivity popup):** Accepted `home/calendar/events` entries are fed into `id(productivity)` via `sync_calendar_reminders()` as `Category::Reminder` occurrences (`cal-<8hex_id>-<8hex_start>`). When due (default 5 minutes before start), `productivity_tick` pushes a standard productivity reminder card into `id(notify_q)`: header is the event title (`<= 24` chars), body is `"Calendar event"` or `"Calendar all-day"`, timeout is 15 s (30 s lease), left tap dismisses (`Disposition::Dismissed`), right tap snoozes 5 minutes (`Disposition::Snoozed`). Upcoming calendar occurrences also appear in the existing Productivity page agenda list.
- **Daily briefing (reused notification card):** At the configured `daily_briefing_hour` (when enabled and outside quiet hours), a single notification is pushed to `id(notify_q)` with title `"Morning"` or `"Overnight"`, the 3-line `<= 22`-char briefing body, 15 s timeout (30 s lease), `urgent: false`, `led: false`, and `wake: notify_wake && !quiet`. `notify_sync` routes any temporary wake through `oled_protect.request_notify_wake(...)` without resetting the user inactivity sleep clock, and clears the wake when the card times out or is dismissed by any touch.

## Security notes and hard limits

- **No network or OAuth in the module:** `cgdn1-calendar.uc` never fetches URLs, holds no credentials or OAuth logic, never touches external USB media mounts, and writes state only under `/tmp/`. Missing config or ICS files degrade silently.
- **Parser caps:** ICS input `<= 128 KiB`, unfolded line `<= 2048 B`, `<= 200` `VEVENT`s, 7-day horizon, `<= 5` output events, title `<= 24` printable ASCII chars, payload `<= 512 B`. Supports UTC and fixed-offset `TZID`s only (DST-dependent IANA zones are rejected), `RRULE` `FREQ=DAILY`/`WEEKLY` with `INTERVAL`/`COUNT`/`UNTIL`/`BYDAY`, `EXDATE`, all-day dates, and skips `STATUS:CANCELLED`.
- **Firmware contract & reminders:** `cgdn1_mqtt::Context::accept_calendar` rejects payloads `> 512 B`, unknown `v`, non-monotonic `ts` or event order, `> 5` events, and past-only payloads; calendar state becomes stale after **3 hours** (`CALENDAR_AGE = 10800 s`). `sync_calendar_reminders` feeds the existing `cgdn1_productivity::Engine` with `cal-<8hex_id>-<8hex_start>` IDs so updates are idempotent and dismissed reminders are not recreated unless the event start changes.

## Verification status

| Scope | Status |
| --- | --- |
| ICS parsing, RRULE/EXDATE, fixed-offset TZID, hostile input, privacy (`tests/test_calendar.py`) | Host-verified via Node `ucode-shim.cjs` |
| C++ `accept_calendar`, 3 h staleness, idempotent reminder sync (`tests/test_calendar.py`) | Host-verified via `g++` |
| Morning/overnight briefings, 3×22 bounds, `DailyBriefingGate`, `cgdn1_notify::Queue` (`tests/test_briefing.py`) | Host-verified via `g++` |
| Native OpenWrt `ucode` execution, Mosquitto ACL publish, `prod_mqtt.yaml` subscription wiring, and physical OLED display | **Untested on Router / device** |
