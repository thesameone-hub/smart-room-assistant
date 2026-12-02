# Architecture

One canonical firmware implementation supplies Standalone plus optional MQTT adapters. Local sensors/compensation/advice/page state/touch/LED/power are independent of connected hosts. The existing 160×128 framebuffer and panel transforms consume original assets through the same page API and centralized protection.

Connected hosts run the generic Python authenticated dashboard and/or provider publisher on a computer/server; OpenWrt is optional. Dashboard frontend and operation schema are shared with the optional router adapter. Infrastructure collectors normalize optional local services into bounded v1 feeds. Missing/expired feeds are not healthy.

Preserve page IDs/preference migration, source/result correlation, TTL/bounds, no reconnect command replay and limited control allowlist. No maintenance action passthrough. Public/private deployments use separate local configuration, not separate renderer implementations.

Keep original partitions/bootloader, NVS/factory-data guards, RTC Safe Mode and budgets: image≤0x1E0000, segments≤8, IRAM<0x400A0000, keys≤24. OLED mitigation cannot guarantee no burn-in. Canonical changes are reviewed once and deterministically exported; private operational files never enter public history.
