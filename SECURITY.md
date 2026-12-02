# Security policy

Experimental public source until exact release acceptance. Enable GitHub private vulnerability reporting and specify supported versions before launch; no invented contact address or response SLA.

Never publish credentials, coordinates, personalized firmware, flash/NVS backups or identifiable infrastructure logs. Use private reporting for vulnerabilities. Public CI has no personal credentials/source checkout or hardware connectivity.

Embedded Web UI requires configured auth; Native API encryption/OTA auth stay enabled. Dedicated dashboard auth protects static/API/session/control routes. Loopback default; network bind requires local TLS. Origin/CSRF checks do not replace auth. Maintenance/firmware/calibration/raw-publish/shell operations are rejected server-side. Plain MQTT and HTTP Digest are not confidential transport; do not expose device/broker/dashboard directly to WAN.

Preserve flash/NVS guards; early invalid firmware may have no wireless recovery. Weather is opt-in and transmits location. Static tests do not establish complete deployed security; runtime evidence must be stated separately.
