# Personal productivity & timers

Both Standalone and Connected firmware profiles run three independent countdowns, one stopwatch, and one focus cycle. Connected firmware also receives scheduled visual alarms and reminders when paired with the experimental OpenWrt productivity scheduler. The timers and stopwatch use monotonic elapsed time and continue when SNTP adjusts, the broker disconnects, or the host restarts. Session state, policy overrides, and the device's schedule cache are volatile. The device starts with empty sessions after reboot.

## Local controls

Use the encrypted Native API action `productivity_control` or the Digest Web UI’s **Productivity command** field. The Web UI also offers quick buttons for a five-minute timer, stopwatch, and Classic focus. Read the command result and session summary in the same view. The local command grammar accepts these examples.

```text
timer start 0 300 Tea
timer pause 0
timer resume 0
timer extend 0 60
timer restart 0
timer cancel 0
stopwatch start
stopwatch pause
stopwatch resume
stopwatch reset
focus start 25 5 15 4 0 1 0 Study
focus skip
focus cancel
view select 4 0
```

Timer slots are `0..2`, and durations range from one second to 24 hours. Dashboard custom timers accept one to 1,440 minutes. The stopwatch stops at 24 hours and shows seconds. Focus arguments are focus, short break and long break minutes, intervals before the long break, auto-progression, phase alerts, environmental behavior, and optional label. Focus and break durations accept 1–180 minutes, and cycles accept 1–12 intervals. The built-in Dashboard presets are Classic 25/5/15, Extended 50/10/20, and Short 15/5/15. The latter two use the editable long-break field. A manual transition waits in **Ready** until resumed. Finishing the long break completes the cycle.

The Productivity OLED page is ID 17. It appears while a session is active or needs attention by default and offers configurable visibility, order, rotation, and typography. The Centre tap pauses or resumes the displayed session. It clears a completed timer. A visible notification takes touch priority, and first touch retains its wake-only behavior. Long-touch and swipe design remain unchanged. The OLED displays up to three cached upcoming or actionable items and the next-event countdown.

## Alerts and environmental context

The dashboard exposes OLED, LED, wake and enable controls for timer, focus, alarm, reminder, environmental advice, infrastructure, and general message categories. Existing master notification settings and quiet hours govern device alerts. A temporary productivity LED request lasts five seconds. OLED alerts use the existing queue, a 15-second display timeout, and a 30-second lease. Urgent environmental alerts keep their existing protection priorities and can preempt a productivity card. In focus, choose ordinary alerts, subtle context, nonurgent advice at the next break, or urgent-only advice. The context comes from the existing Air Assistant. Focus timing continues through advice.

Router alarms are visual. The notification center shows the device’s recent scheduled-event dispositions while the corresponding records remain in RAM. Snooze lasts five minutes and uses monotonic time. Dashboards and physical touches can dismiss active scheduled alerts. Expired events are dropped.

## Connected scheduling and time

The OpenWrt productivity worker stores up to 24 definitions in `/etc/cgdn1-productivity/schedule.json`. Each edit is validated and serialized under a nonblocking lock. The worker computes and publishes a bounded four-record agenda every 30 seconds. Periodic output and the edit rate limiter stay in memory or `/tmp`. The schedule file changes only after an explicit save or delete. The agenda shows up to 16 events over the next 48 hours. Definitions support one-time, daily, weekly, selected weekdays, and 15-minute to seven-day intervals, with optional end date. The selected fixed UTC offset per definition determines its recurrence. Adjust recurring definitions manually when a DST change should move their UTC time.

The device accepts only a fresh complete agenda batch and keeps the next four available occurrences plus bounded recent state. An offline device can fire cached upcoming occurrences while it has valid local time. Router and device compare occurrence IDs derived from the definition ID and scheduled epoch. A restarted device accepts future events and skips events that became due before it refreshed the cache. A still-running device can use its existing cache through a transient outage. A forward clock correction can fire a cached event within its five-minute window. A backward correction leaves acknowledged occurrences acknowledged. The dashboard suppresses stale device telemetry after 45 seconds.

All device labels are limited to 24 printable ASCII bytes. Scheduled bodies are limited to 48 printable ASCII bytes. Session and event MQTT messages use separate nonretained topics. Commands use the Router control gateway's origin check, CSRF token, allowlist, two-second rate limit, and bounded replay protection ([Dashboard architecture](DASHBOARD.md)).

The optional [Windows PowerShell CLI](../tools/cgdn1_productivity.ps1) uses the same trusted-LAN routes and supports state, agenda, countdown, stopwatch, focus, and one-time reminder commands. It runs only when invoked. Room-wide profile bundles, session history, desktop notifications and external calendar synchronization remain follow-up work.

## Development branch stopwatch laps

Both profiles accept `stopwatch lap` while running. The device keeps four cumulative millisecond marks in RAM and rejects further marks at capacity. The Connected dashboard shows each split and total. Windows accepts `-Action Stopwatch -Command lap` and `clear-laps`. The local Productivity command field and encrypted API accept the same verbs. Clearing marks keeps the stopwatch running. The next first lap measures from the start of the session. Reset, restart and device reboot clear the marks. The OLED shows the recorded lap count.
