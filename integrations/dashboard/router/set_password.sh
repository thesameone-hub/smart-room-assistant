#!/bin/sh
set -eu

USERNAME="admin"
AUTH_DIR="${CGDN1_AUTH_DIR:-/etc/cgdn1-dashboard}"
SESSION_DIR="${CGDN1_SESSION_DIR:-/tmp/cgdn1-dashboard-control/sessions}"
UC_SCRIPT="${CGDN1_SET_PASSWORD_UC:-/usr/share/cgdn1-dashboard/router/set_password.uc}"

usage() {
    echo "Usage: $0 [-u username]" >&2
    exit 1
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        -u)
            [ "$#" -ge 2 ] || usage
            USERNAME="$2"
            shift 2
            ;;
        -h|--help)
            usage
            ;;
        *)
            echo "Error: unrecognized argument; passwords must never be passed on the command line." >&2
            exit 1
            ;;
    esac
done

case "$USERNAME" in
    ''|-*|*[!A-Za-z0-9_.-]*)
        echo "Error: username may only contain ASCII letters, digits, ., _, -" >&2
        exit 1
        ;;
esac
if [ "${#USERNAME}" -gt 64 ]; then
    echo "Error: username too long." >&2
    exit 1
fi

AUTH_FILE="$AUTH_DIR/auth.json"
if [ "$AUTH_DIR" = "/etc/cgdn1-dashboard" ] && [ "$(id -u)" -ne 0 ]; then
    echo "Error: must run as root." >&2
    exit 1
fi
if [ -L "$AUTH_DIR" ] || [ -L "$AUTH_FILE" ]; then
    echo "Error: refusing symlink path." >&2
    exit 1
fi

umask 027
if [ ! -d "$AUTH_DIR" ]; then
    mkdir -p "$AUTH_DIR"
fi
# The directory stays traversable: the feed user reads history.json here. Secrets are protected per file.
chmod 0755 "$AUTH_DIR"

ECHO_OFF=0
cleanup() {
    if [ "$ECHO_OFF" -eq 1 ]; then
        stty echo 2>/dev/null || true
        printf '\n' >&2
    fi
}
trap cleanup EXIT INT TERM

if [ -t 0 ]; then
    stty -echo
    ECHO_OFF=1
    printf 'New dashboard password for %s (min 12 chars): ' "$USERNAME" >&2
    IFS= read -r pw1 || exit 1
    printf '\nConfirm password: ' >&2
    IFS= read -r pw2 || exit 1
    printf '\n' >&2
    stty echo
    ECHO_OFF=0
else
    IFS= read -r pw1 || exit 1
    IFS= read -r pw2 || exit 1
fi

if [ "$pw1" != "$pw2" ]; then
    pw1=""
    pw2=""
    echo "Error: passwords do not match." >&2
    exit 1
fi
pw2=""

if [ "${#pw1}" -lt 12 ] || [ "${#pw1}" -gt 128 ]; then
    pw1=""
    echo "Error: password must be 12 to 128 characters." >&2
    exit 1
fi

set +e
printf '%s\n' "$pw1" | CGDN1_AUTH_USER="$USERNAME" CGDN1_AUTH_FILE="$AUTH_FILE" CGDN1_SESSION_DIR="$SESSION_DIR" ucode "$UC_SCRIPT"
status="$?"
set -e
pw1=""
if [ "$status" -ne 0 ]; then
    exit "$status"
fi

chmod 0640 "$AUTH_FILE"
if [ "$(id -u)" -eq 0 ] && id -g cgdn1-dashboard >/dev/null 2>&1; then
    chown root:cgdn1-dashboard "$AUTH_FILE"
fi
echo "Dashboard password updated for $USERNAME."
