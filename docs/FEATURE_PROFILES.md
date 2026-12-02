# Feature profiles

Standalone operates without broker, router services or HA. Connected composes the same firmware with optional MQTT; weather/AQI/forecast and dedicated dashboard are individually enabled. Infrastructure uses the same bounded MQTT interfaces but requires neither weather nor the dedicated dashboard; each collector is an independent opt-in experimental module.

Retain all page kinds, visual ordering/visibility/conditional settings, clock layouts, lighting and message composition. Missing data means unavailable or conditionally hidden, never healthy. One device per configured namespace is the initial claim until multi-device tests pass. Network targets are user configured within current protocol bounds; owning four routers is never required.

Community dashboard auth is required. Maintenance/calibration/reboot/slot/OTA/factory reset are not exposed by its backend. Runtime TLS/auth and hardware claims must match evidence. Experimental infrastructure does not waive licensing/privacy/authentication.
