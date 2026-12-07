# Customization objects

Schema 1 supports `dwell`, `clock`, `layout` and `palette`. A dwell object's key is the stable OLED page ID (0 through 19), independent of display order. The portable JSON contains exactly five fields.

```json
{"schema":1,"kind":"dwell","key":17,"seconds":45,"pinned":false}
```

Zero seconds inherits the global rotation interval. Overrides accept 15 through 300 seconds. Pinning suspends automatic rotation and idle Home return while viewing that page. The ordinary manual navigation, notification and OLED power controllers continue operating.

## Page Manager

Open the page drawer in Advanced mode. Read the current device value, adjust dwell or pin, then apply. The device checks the boot identifier and revision from the read. A conflict leaves the draft available for review. Another read displays current values. Export produces portable JSON for the selected page. Preview import validates it and stages the draft. Applying affects just that page.

Read Router preset retrieves the library revision and shows the saved values. Load saved values copies them into the draft. Save draft on Router explicitly persists a preset. Applying the draft to the device is a separate operation.

## Storage and recovery

The ESP32 keeps the active dwell values in RAM. They survive broker and Router interruptions while the device stays powered. Device reboot restores inherited dwell and unpinned defaults. The Router keeps at most 33 records in the existing private dashboard-owned productivity directory, in a separate 4096-byte file. Saving checks the library revision under a file lock, validates the complete old library and writes a mode-0600 replacement before rename. An unsupported or damaged library blocks writes. Reboot preserves saved presets. The operator explicitly loads and applies a saved preset after device restart.

## Connected contract

The online status advertises `custom_schema: 1`. The normal correlated, expiring control envelope carries `custom_read` or `custom_set`. Both require schema, kind and key. A set also requires the boot ID, base revision and typed fields. Receipts return RAM ownership, authoritative fields, current revision and boot ID. Device operations retain the 512-byte wire limit. The Router library uses its own revision on `/api/v1/customization` and inherits the dashboard Host, Origin, CSRF and service-account boundaries. Stored library data excludes credentials and device-session identifiers.

### Transfer page presets

In Advanced Page Manager, expand **Transfer page presets** to export the saved Router library. A bundle carries `config_schema_version` 1 and up to 20 dwell objects, one Clock summary two layouts and ten LED colours. Paste a bundle and choose **Preview changes to drafts**. Each checkbox shows the current draft and imported values for one page. **Stage selected changes** updates the checked drafts together. Use the individual page drawers to review, apply to the device or save on the Router. The importer accepts up to 4096 UTF-8 bytes and rejects unsupported fields, duplicate IDs and unknown versions before staging.

### Clock summary

Clock page 0 accepts `{"schema":1,"kind":"clock","key":0,"footer":7,"show_time":true}`. The existing Clock settings continue to select date, weather, battery, format and indoor readings. Footer choices 0–8 select the stored footer, PM1.0, PM2.5, PM10, environmental status, power source, next cached reminder, active focus or timer, or a hidden footer. Active focus has priority over numbered timers. The firmware uses the local agenda, session engine and fresh sensor readings. Reboot restores the stored Clock layout and time visibility. The native API also accepts `configure_clock_summary(footer, show_time)`.

The dashboard offers Clock summary controls when online status includes type mask 3, 7 or 15. Earlier schema-1 devices retain dwell controls. Clock and dwell use the same device revision and Router library as well as the same preview/import flow. Browser Clock previews show unavailable when a source such as the device power supply has no matching dashboard reading.


### Custom OLED pages

In Advanced Page Manager, **Custom OLED pages** exposes two RAM slots (IDs 18 and 19) when the device advertises type mask 7 or 15. Read a slot, select a starting template or copy the other draft, then choose the layout, ordered widgets, title, visibility, insertion point, rotation and Home. Each slot also has a dwell/pin editor. A page can show up to four values in six layouts. Use the native-size preview or either magnification to inspect current, sample or unavailable values. The preview supports dimming and a safe-margin overlay. Browser fonts and data availability can differ from physical rendering.

Applying a visible layout inserts it before its selected built-in page. When that page is hidden, the custom page appears before System Info. Selecting Home transfers the volatile Home override to this slot. Clearing a draft prompts for confirmation. Apply the empty draft to remove the active page. Save it separately to replace its Router preset. The stored built-in order and recovery projection do not encode either custom page.

A portable layout has seven typed fields in addition to schema, kind and key. For example:

```json
{"schema":1,"kind":"layout","key":18,"name":"Desk","layout":4,"widgets":"fghd","before":8,"visible":true,"rotate":true,"home":false}
```

Layout indices 0 to 5 select single, stacked rows, columns, three rows, grid and hero with details. Widget codes a through x follow the dropdown order from Time through Device. The firmware retains two fixed-size records of at most 32 bytes each. MQTT read/set and native API configure_widget_page share validation and RAM ownership. Device reboot clears the runtime pages. Loading a private Router preset and applying it restores a chosen page.

### LED palette

Firmware advertising type mask 15 exposes **LED state colours** in Advanced Lighting. Read an indication, enable its override, select RGB and apply. Schemes stage all ten local drafts. Review each indication before saving or applying. The original scheme disables the overrides. Native API configure_palette_colour and the correlated MQTT command both update RAM. Each object uses schema 1, kind palette, key 0 through 9, integer rgb (0 through 16777215) and boolean enabled. The colour picker and receipts show hexadecimal RGB. To persist a preset, use Save draft on Router.

The stock regional bands determine good, moderate, poor and critical indications. Focus, break, timer completion, reminder, general notification and idle make up the other six keys. An urgent pulse retains its original colour. Manual and Off modes retain their existing priority below permitted notification and hardware indications.


### Automation rules

Eight stable slots (`rule` objects, keys 1-8, schema 1, `custom_types` 63) share the constrained engine in `components/cgdn1_advisor/automation.h`. A rule is plain data: metric (CO2, PM1.0, PM2.5, PM10, temperature, humidity, focus active, timer/reminder needs attention), at-or-above/below comparison, threshold, hysteresis, hold duration (0-3600 s), optional minute-of-day window (equal start/end = always; needs SNTP), cooldown (60-86400 s) and one allowlisted action: notification (template 0-7), LED flash (palette 0-9), OLED wake, or built-in page (0-17). No scripts, shell, network action, rule chaining or sensor feedback exist.

Guards: inputs older than 180 s never count towards a duration; a tripped rule latches until the value crosses back by the hysteresis; one execution per episode; cooldown; four-entry queue; 12 executions per rolling hour across all rules. Evaluation runs every 5 s in `automation_tick` and actions use the existing notification queue, so quiet-night and wake policies still apply. Rules reset on reboot like other customisations; Router library presets (up to 42 objects) and JSON import/export keep them. Each outcome transition is stored in a 16-entry RAM ring (sequence, time, rule, outcome, action, parameter) and logged under `automation`; V0.8 history consumes these records.

The dashboard Automation rules drawer provides five editable templates, a dry run that evaluates a hypothetical reading without contacting the device, revision-checked apply, Router save and JSON transfer. Router and device validation reject out-of-range fields, unknown actions, and extra keys. Verified: host engine and MQTT parser tests, Node editor regression. Not yet verified: native Router fixture and physical behaviour.

## Room profiles and page taps

In Advanced Lighting, open **Room profiles**, read a slot, then choose Work, Sleep, Away, Relax, Focus or Custom. Blank fields retain their current values. Store the definition on the device and review the before/after values before activation. Eight volatile slots share the customization revision. The Router library saves named definitions and tap mappings. Duplicate copies another slot’s draft. To delete, stage deletion and explicitly store it on each destination. Export and import use schema 1. The dashboard can restore saved slots after power loss.

Manual activation requires matching boot, revision and reviewed settings. It clears earlier manual override holds. Subsequent edits to previously applied fields take priority over automated profile changes until another manual activation. Scheduled occurrences and rules use the same activation script in dispatch order. Quiet-hour delivery policy and mandatory OLED, environmental and hardware protections continue to govern outputs. Region-linked PM thresholds and hidden Home targets can block individual changes. The correlated receipt includes the activation sequence, cause, last activated slot and failed-field mask. Rule causes carry the rule slot and schedule causes carry the occurrence ID.

Use the Productivity scheduler’s profile slot type for recurring or one-shot activation, or the rule editor’s **Activate room profile** action. Schedule definitions refer to stable slots. A cleared slot has no effect. Device restart clears RAM definitions and tap mappings. Existing setting persistence follows the ordinary setting owner.

Page taps default to dismiss, contextual action and five-minute snooze. Dismiss leaves the current page and suppresses repeat attention for its current episode. Snooze also excludes the page from automatic rotation for five minutes. Swipes keep manual navigation. Active notification cards handle their own labelled actions. The first touch on a sleeping or dimmed screen only wakes it.
