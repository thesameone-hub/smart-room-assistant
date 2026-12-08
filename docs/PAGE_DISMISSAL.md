# Smart page dismissal, snooze and touch semantics

## Touch rules

* **Swipes (`swipe_left` / `swipe_right`)** are the only way to move between pages.
* **Taps never navigate directly:**
  * **Left tap:** Dismiss current page (acknowledge its current underlying condition).
  * **Centre tap:** Page-specific detail card (`9 s` auto-expiring; second centre tap closes it) on the six sensor pages, Air Assistant, Forecast, and Network; Pause / Resume (or Reset on a completed Timer) on Productivity (no-op on Agenda); no-op on all other pages.
  * **Right tap:** Snooze current page for 5 minutes (on Air Assistant: 30-minute advice snooze only).
  * Legacy `Next` / `Previous` tap mappings remain accepted on the wire for API compatibility, but fall back to that slot's default (`Dismiss` / `Context` / `Snooze`) and never navigate.
* The only visual page change caused by a tap is that a dismissed or snoozed page disappears from the navigable ring, so the next eligible page is shown.
* The first touch on a sleeping or dimmed display only wakes it.

## Dismissal and snooze visibility

* **Dismiss** removes a page from automatic rotation, **manual swipe**, and attention visits until its underlying condition escalates or a new actionable event occurs, or until restored (`Restore dismissed screens` web button, dashboard `restore_dismissed`, or reboot).
* **Snooze** removes a page from automatic rotation, **manual swipe**, and attention visits for 5 minutes (or until `resurface_page` or reboot). Note that `restore_dismissed` clears dismissed (`acked_`) pages and leaves active 5-minute snooze timers alone.
* **Exempt pages** (**Clock**, **Air Assistant**, **Forecast**) are never dismissed or snoozed; Left and Right taps never navigate away from them.
* **Always-eligible invariant:** Navigation always keeps at least one eligible page (even if exempt pages were disabled in preferences); the last remaining navigable page cannot be dismissed/snoozed, and a deterministic fallback guarantees a valid destination without altering stored preferences.
* **Dashboard inspection:** Dismissed and snoozed pages remain reachable only through dashboard management (**Show on device**, 30 s lease) without clearing their dismissed/snoozed state. Swiping away from a leased page cancels the lease immediately.
* **RAM only:** Dismiss/snooze state uses zero NVS keys and clears on device reboot. Stored page-enable, order, home, and rotation preferences are never modified by dismiss, snooze, or restore.

## Resurface rules (monotone baseline & router-restart safety)

A dismissed page returns only on a new actionable event, meaningful condition change, severity escalation, or explicit restore — **never** on repeated MQTT messages, timestamps, progress/speed, value noise, stale/unavailable data, or recovery/decrease alone. Recovery lowers (re-arms) the acknowledged baseline so a subsequent recurrence resurfaces the page.

| Page | Dismiss / Snooze | Resurface condition (and re-arming) | Centre tap |
| --- | --- | --- | --- |
| Clock | Exempt | N/A | No-op |
| Air Assistant | Exempt (R = 30 m advice snooze) | N/A | 9 s Advice detail (limits, outdoor, guidance) |
| Forecast | Exempt | N/A | 9 s Hours +5..+8 (or outdoor AQI/PM2.5 fallback) |
| PM1.0, PM2.5, PM10, CO2, Temperature, Humidity | Yes | Debounced (30 s enter / 60 s recover, 2 samples) band exit, opposite-side crossing (Temp/RH), or severity-tier escalation (reusing regional PM / advisor / LED bands). Recovery/decrease lowers baseline without resurfacing. | 9 s shared Sensor detail (deltas, target, 6h sparkline for CO2/PM2.5, raw/comp for T/RH) |
| Downloads | Yes | Failed count rising, different failed set (`fid`) while `failed > 0` at same count, or `active + queued` rising. Completion/decrease requires 180 s persistence to re-arm. `avail=false` or stale data freezes baselines and never resurfaces. | No-op |
| NAS | Yes | New fault bit (`!mounted`, `!disk_ok`, `smart=failed`) or higher usage tier (85 / 90 / 95 %, 2 % recovery hysteresis). Unavailable SMART/capacity or stale topic freezes that field; decreases require 180 s persistence to re-arm. | No-op |
| Backups | Yes | Newly entering `FAILED`, `OVERDUE`, or a newly failed router (`r1..r4`). Routine `RUNNING`/`COMPLETED` never resurfaces (re-arms after 180 s). `UNKNOWN` or stale topic freezes baselines. | No-op |
| Network | Yes | Newly down router/gateway/internet/DNS/Tailscale/MQTT/service persisting continuously for **180 s** (ignores `restarted` flag so daily router restarts never resurface). Independent freshness for `routers` and `network` topics; recovery re-arms after 180 s. | 9 s Network detail (R1–R4 latency/fails, links, host temp/RAM/uptime) |
| Outlook | Yes | Newly entering `APPROACHING` (or new approaching metric). `INSUFFICIENT_DATA` freezes. | No-op |
| Ventilation | Yes | Newly entering an actionable state (`FAVORABLE`/`OPPORTUNITY`, `CAUTION`, or conflict). `UNAVAILABLE` freezes. | No-op |
| Action | Yes | New action ID, or current action newly entering `WORSENING` or `TARGET_REACHED`. | No-op |
| Productivity | Yes (never cancels sessions/reminders) | New active reminder ID, new session started (`start_seq`), or timer/focus finishing. Pause/resume/cancel/expiry re-arms without resurfacing. | Pause / Resume / Reset completed Timer (no-op on Agenda) |
| Info | Yes (unless last page) | New low condition (`nvs < 20`, re-arms `>= 24`; battery `<= 15 %` off USB, re-arms on USB or `>= 18 %`). | No-op |
| Custom pages (18–19) | Yes | Derived from mapped widget sources (`c..h`, `i`, `j`, `k/l`, `m..o`, `r/s`, `t`, `u`, `v/w`, `y/z/0/1`); passive-only pages stay dismissed until restore or reboot. | No-op |

## Limits

* The notification overlay and page dismissal are separate: urgent alerts retain their override behaviour, and page dismissal never resets notification latches or causes re-firing.
* Without `fid` (older Router package), a different failed download with the same failed count does not resurface Downloads.
* A failed or active count that drops must stay lower for 180 s before the baseline follows it. If one download finishes and a different one is added within that time, the count never rises above the baseline and a dismissed Downloads page does not resurface. Accepted so that short data gaps do not resurface pages.
