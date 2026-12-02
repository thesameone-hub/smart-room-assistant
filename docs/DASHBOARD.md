# Set up the local dashboard

The dedicated dashboard runs on a Python host. It shows indoor readings, controls ordinary device settings, and optionally displays weather or infrastructure feeds. To explore the interface with sample data, start with the [browser demo](../README.md#try-the-dashboard-without-a-device).

## Connect a monitor

1. Run the Connected firmware (`cgdn1_prod_mqtt.yaml`) and have a working local MQTT broker. Install the [locked Python dependencies](../README.md#1-prepare-the-build-tools) on the dashboard host.
2. Copy [the dashboard example](../examples/dashboard.example.json) to a private location outside the repository. Set `dashboard.username` and `dashboard.password` (at least 16 characters), and fill in the `mqtt` broker address, port, and credentials. Use a separate dashboard login and a broker account scoped to the needed topics. See the [broker ACL example](../integrations/dashboard/mosquitto-dashboard.acl.example).
3. Set `mqtt.device_namespace` to the firmware's `mqtt_device_namespace`. For an unchanged firmware namespace, replace the example's `sra/example-device` with `cgdn1`.
4. From the repository root, start the dashboard with the local config file.

   ```text
   python integrations/dashboard/backend.py --config PATH_TO_PRIVATE_CONFIG
   ```

5. Open `http://127.0.0.1:8768` on the host and sign in. Check the indoor readings on Overview and the broker and device status on System. Leave the optional modules off until their publishers are configured. Start with [weather](WEATHER_AQI.md) or [infrastructure](INFRASTRUCTURE.md) when ready.

## Controls and troubleshooting

| What you see | What to check |
| --- | --- |
| Startup rejects configuration | Supply valid dashboard and broker credentials and an external config file. For a LAN bind, supply the TLS settings as well. |
| Dashboard loads but device readings are missing | Check broker connectivity, ACLs, and the namespace on both the firmware and host. |
| An optional card is stale or unavailable | Check that the corresponding module and publisher are enabled and that the host and firmware use the same feed topics. |
| A change is pending or expires | Wait for the device's acknowledgement. If the request expires, check device and broker connectivity and refresh current settings before retrying. |

Page Manager controls OLED order, visibility, and rotation. Other tabs handle clock and display settings, lighting, and notifications. Device calibration, restart, Safe Mode, and slot switching use the authenticated embedded device interface where available. Firmware updates use native OTA.

## Access from another computer

The default bind address is loopback and authentication is required. For LAN access, configure a locally trusted TLS certificate and key, and set the base URL to match the scheme, host, and port. Use [the security policy](../SECURITY.md) for the transport and trust model. The optional OpenWrt CGI requires authenticated HTTPS hosting and remains experimental.

## Control contract and validation

The Python and OpenWrt hosts use a shared frontend and bounded [operation schema](../integrations/dashboard/control_schema.json). The browser talks to the host over the same origin. The host validates allowed operations, authorization, origin and CSRF for mutations, and payload bounds. Broker ACLs limit publication to device topics. Maintenance, arbitrary topics, shell execution, and filesystem actions are outside this contract.

Controls use paced requests, bounded pending state, and device results matched to each request. A server acknowledgement can mean the request is pending. The dashboard shows device confirmation, rejection, or expiry separately. Reconnects do not replay earlier mutations.

Offline tests cover startup policy, authentication and control denials, result matching, and desktop and mobile views with synthetic feeds. See [Testing](TESTING.md) for reproducible checks and evidence limits.
