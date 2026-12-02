# Optional experimental infrastructure

Select downloads, NAS, backups or network modules independently; broker/device required, dashboard/weather/HA not required. Python publishers can run on a generic supported host; OpenWrt wrappers are an optional deployment adapter.

Configure your own targets/labels/mounts/services/credentials. Empty inventory/disabled modules are valid. No fixed router count or personal schedule. Existing bounded network contract supports up to four selected targets; that is capacity, not topology. The backup monitor reads markers from a job you manage. Keep the existing backup and scheduling configuration under your control.

Keep resource limits, RAM caches, disk standby/no-wake safeguards and unknown/stale/error distinctions. Natural service events/hardware qualification are version-specific and may remain pending. Never install scripts automatically on a router or include personal operational logs.

Set `enabled` and the chosen flag in `modules` in your private copy of [the example](../examples/infrastructure.example.json). Each collector reads its matching entry in `collectors` and can be started explicitly with `python tools/cgdn1_network_publish.py --config PATH_TO_LOCAL_CONFIG --once` or the corresponding Transmission, NAS or backup entry point. Keep account credentials outside the tree. The Network Python publisher accepts 0–4 configured targets and optional explicit endpoint probes. NAS requires Linux proc/sysfs and a standby-aware SMART tool. Backup requires the configured execution markers and schedule.

The OpenWrt sources remain experimental, including the authenticated dashboard CGI, and require locally managed services. Their source syntax and Python protocol fixtures are checked offline. Natural events and live router behavior still need separate qualification.
