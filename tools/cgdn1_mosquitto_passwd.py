"""Create a private Mosquitto 2.0 hashed password file on Windows."""
from base64 import b64encode
from getpass import GetPassWarning, getpass
from hashlib import pbkdf2_hmac
import os
from pathlib import Path
from secrets import token_bytes
import warnings

USERS = ("cgdn1", "cgdn1_service")
ITERATIONS = 200_000


def encode_entry(username: str, password: str) -> str:
    salt = token_bytes(12)
    digest = pbkdf2_hmac("sha512", password.encode("utf-8"), salt, ITERATIONS, dklen=64)
    salt_text = b64encode(salt).decode("ascii")
    digest_text = b64encode(digest).decode("ascii")
    return f"{username}:$7${ITERATIONS}${salt_text}${digest_text}\n"


def main() -> None:
    appdata = os.environ.get("LOCALAPPDATA")
    if not appdata:
        raise SystemExit("Run this from your Windows user session.")
    output = (Path(appdata) / "CGDN1" / "Mosquitto" / "cgdn1.passwd").resolve()
    repo = Path(__file__).resolve().parents[1]
    if repo in output.parents or output.exists():
        raise SystemExit("Use a new password file outside the checkout. Existing files are preserved.")

    warnings.simplefilter("error", GetPassWarning)
    passwords = []
    try:
        for user in USERS:
            password = getpass(f"New password for {user}: ")
            if len(password) < 24 or not password.isascii() or not password.isprintable() or " " in password:
                raise SystemExit("Use at least 24 random printable ASCII characters without spaces.")
            if password in passwords or password != getpass(f"Confirm password for {user}: "):
                raise SystemExit("Passwords must be distinct and match their confirmations.")
            passwords.append(password)
    except (GetPassWarning, EOFError, KeyboardInterrupt):
        raise SystemExit("Stopped. Run from a private interactive terminal.")

    entries = [encode_entry(user, password) for user, password in zip(USERS, passwords, strict=True)]
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="ascii", newline="\n") as handle:
        handle.writelines(entries)
    print("Hashed password file created under %LOCALAPPDATA%\\CGDN1\\Mosquitto.")


if __name__ == "__main__":
    main()
