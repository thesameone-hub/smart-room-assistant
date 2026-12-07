"""Write a compile-only secrets.yaml for CI or a clean checkout.

Every value is a placeholder or freshly random. Images built with this file must
never be flashed: their Wi-Fi, API, OTA and web credentials are not yours.
Refuses to touch an existing secrets.yaml.
"""
import base64
import secrets
import sys
from pathlib import Path


def values() -> dict[str, str]:
    return {
        "wifi_ssid": "ci-ssid",
        "wifi_password": secrets.token_urlsafe(16),
        "api_key": base64.b64encode(secrets.token_bytes(32)).decode(),
        "ota_password": secrets.token_urlsafe(16),
        "ap_password": secrets.token_urlsafe(16),
        "web_username": "ci-web-user",
        "web_password": secrets.token_urlsafe(16),
        "mqtt_broker": "192.0.2.1",  # RFC 5737: never a real host
        "mqtt_username": "ci-mqtt-user",
        "mqtt_password": secrets.token_urlsafe(16),
    }


def main(root: Path) -> int:
    target = root / "secrets.yaml"
    try:
        with target.open("x", encoding="utf-8", newline="\n") as out:
            out.write("# Compile-only placeholders. Do not flash images built with these.\n")
            out.writelines(f'{key}: "{value}"\n' for key, value in values().items())
    except FileExistsError:
        print(f"{target} already exists; left unchanged", file=sys.stderr)
        return 1
    print(f"wrote compile-only {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(__file__).resolve().parent.parent))
