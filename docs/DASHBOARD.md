# Generic authenticated dedicated dashboard

Preserve the current visual frontend: Page Manager/order/visibility/conditional modes, clock customization, display protection, lighting controls, message composer and feedback. Use existing `integrations/dashboard/` assets. Preserve latest command spacing, lighting autoload and stale-pending cleanup from checkpoint `449245ca514935632cd104a4f45531656a314b5f`. Do not replace working product features with a read-only preview.

## Smallest community deployment

Extend existing `integrations/dashboard/backend.py` (already has authenticated loopback reads) to support the current bounded control contract on an ordinary Python host. Reuse the existing firmware MQTT contracts and the ucode operation validation semantics. Keep one frontend and shared operation schema; use parity fixtures to prevent Python/ucode divergence. This work is required for Connected independence from OpenWrt. The ucode backend remains an optional Infrastructure/OpenWrt host adapter, not the only control-capable implementation.

Default bind is loopback, authentication mandatory even there. Credentials are supplied from an external protected config, distinct from broker credentials, with startup refusal for missing/empty/default credentials. Existing HTTP Basic authentication can be retained for the generic backend, with constant-time comparison and no credential logging. For a network bind require locally configured TLS cert/key and refuse insecure network exposure. A private local CA/self-managed certificate is sufficient; no cloud or paid proxy/auth service. Do not tell users to disable browser certificate validation. Plain HTTP on loopback is a local development mode, not a remote deployment recipe.

Protect static files, overview/feed endpoints, session/CSRF endpoints and every control route. No unauthenticated fixture/demo bypass in production. Missing/bad credentials produce 401 without sensitive state; authenticated but disallowed operations produce denial. Keep CSRF tokens, strict origin/host policy for mutations, input bounds and server-side validation; auth does not replace these. Do not enable wildcard CORS or accept arbitrary forwarding headers. A bounded request concurrency/queue prevents unbounded workers; serve with the existing standard library only if its documented LAN/development limits and TLS/timeouts are accepted, otherwise use a reviewed local host server dependency without paid services.

Private config selects broker host/port, per-role credentials, device command/result/status namespace, optional feed topics, bind/base URL/TLS files and enabled modules. No fixed subnet, interface, router label or personal URL is required. Empty infrastructure target/module configuration is valid. Retain frontend same-origin API calls and generic state; no direct browser connection with broker/admin secrets.

## Control authorization and completion

Allow ordinary controls already represented by the bounded `control.uc` schema: display/brightness/page selection/rotation/protection, clock/page/smart-page settings, read_pages/read_settings/read_lighting, lighting/night, advisory snooze, bounded notification creation/status. Audit exact current firmware handler shape before adding any operation; do not implement an unrestricted passthrough.

Reject calibration/forced calibration, restart/reboot, Safe Mode, slot switching, firmware upload, factory reset, raw API service invocation, arbitrary MQTT topics, shell commands and filesystem access. No generic MQTT publish API. Enforce this in server validation and broker ACLs, not just by hiding buttons. Dashboard System is read-only diagnostics. A link to separately authenticated embedded maintenance controls may be opt-in/local; no embedded credentials or automatic action. Community default does not expose maintenance through this backend.

Use a unique request ID and bounded pending record; publish only allowed device topics. Serialize mutation commands with the validated pacing (preserve current ≥2.3s frontend pacing and server bounded queue/rate control), match result ID/source, expire pending states and release stale locks. Return pending/confirmed/rejected/expired distinctly; “HTTP accepted” is not “saved”. Backend reboot reconnects without replaying old mutations. Never retain commands as durable MQTT state. Bound result cache/logs and use RAM; never store message contents/credentials unnecessarily.

## Preserve existing trusted-LAN deployment

Do all changes in isolated publication preparation. Keep the personal configuration files, services, bind/auth policy and deployed code untouched. Future canonical import retains separate configuration adapters: strict authenticated community defaults apply to community startup; any legacy trusted-LAN behavior requires an explicit local/private configuration and is never the distributed default. Do not secretly convert the running service or create a public unauthenticated switch. No router service/reboot test in this task.

## Files and acceptance

Modify `integrations/dashboard/backend.py`, frontend assets, `router/http.uc`, `router/control.uc`, `router/cgdn1-dashboard.init` and collector wrappers only as needed for config/auth parity. Existing router startup assumptions become configurable in the candidate; no edits on personal routers. Add `examples/dashboard.example.json`, `integrations/dashboard/control_schema.json`, backend-control/auth tests and fixture-based browser tests. Python backend must work without ucode/OpenWrt; router backend is optional.

Tests: 401 for unauthenticated static/API/session/control requests; wrong credentials denied; missing startup creds/TLS for network bind rejected; no secrets in logs; wrong CSRF/origin/host rejected; oversized/unknown/duplicate keys rejected; every forbidden operation rejected server-side; broker ACL scope negative fixtures; command acknowledgement correlation, pacing, stale-lock expiry and no reconnect replay. Test all nine views at desktop/mobile with synthetic optional feeds, including all Page Manager, conditional page, lighting and composer controls. Missing collectors/provider modules must not disable those controls. Prove Python live-control mode is not the old fixture-only implementation. Host tests and fixture checks do not prove real deployed security; document the remaining runtime acceptance without contacting infrastructure.

## Local Python host

Copy [the dashboard example](../examples/dashboard.example.json) to a private location, set separate dashboard and broker credentials, and start the authenticated loopback service with:

```text
python integrations/dashboard/backend.py --config PATH_TO_PRIVATE_CONFIG
```

Set the device topic namespace to `cgdn1` for the stock project topic prefix, or set `mqtt_device_namespace` to the same value in your firmware build. Set `mqtt.feed_topics` to your matching explicit weather feed topics if you override those firmware substitutions. [Exact broker ACL example](../integrations/dashboard/mosquitto-dashboard.acl.example)

For LAN access, configure a local trusted TLS certificate and its key. Set the dashboard base URL to match the scheme, host and port. The optional OpenWrt CGI needs an authenticated HTTPS hosting configuration before use. Its source ships for experimental integration, and the Python host covers the verified fixture control path.
