#!/bin/sh
# Bounded read-only ICS calendar publisher for CGDN1 (OpenWrt Router).
# Writes runtime state only under /tmp; logs nothing sensitive.
set -eu
umask 027
export LC_ALL=C
export XDG_CONFIG_HOME=/etc/cgdn1-calendar

TOPIC="home/calendar/events"
EXPIRY_S=10800
QUIET_REPEAT_S=900
STATE_DIR=/tmp/cgdn1-calendar
CFG_FILE="$XDG_CONFIG_HOME/calendar.conf"
UC_SCRIPT="${CGDN1_CALENDAR_UC:-/usr/libexec/cgdn1-calendar.uc}"

read_poll_seconds() {
    local val
    val=$(awk '
        /^[[:space:]]*option[[:space:]]+poll_seconds[[:space:]]+/ {
            v = $3
            gsub(/[\x27"]/, "", v)
            if (v ~ /^[0-9]+$/ && v >= 120 && v <= 900) print v
        }
    ' "$CFG_FILE" | tail -n 1)
    printf '%s' "${val:-300}"
}

publish_once() {
    local payload fp now last_fp last_ts
    payload=$(ucode "$UC_SCRIPT" --once "$CFG_FILE" 2>/dev/null || true)
    [ -n "$payload" ] || return 0
    [ "${#payload}" -le 512 ] || return 0

    fp=$(printf '%s' "$payload" | sed 's/"ts":[0-9]*,//')
    now=$(date +%s)
    last_fp=""
    last_ts=0
    if [ -r "$STATE_DIR/last_fp" ]; then
        last_fp=$(cat "$STATE_DIR/last_fp" 2>/dev/null || true)
    fi
    if [ -r "$STATE_DIR/last_pub_ts" ]; then
        last_ts=$(cat "$STATE_DIR/last_pub_ts" 2>/dev/null || printf '0')
        case "$last_ts" in *[!0-9]*|"") last_ts=0 ;; esac
    fi

    if [ "$fp" = "$last_fp" ] && [ $((now - last_ts)) -lt "$QUIET_REPEAT_S" ]; then
        return 0
    fi

    if printf '%s' "$payload" | timeout 8 mosquitto_pub -h 127.0.0.1 -V mqttv5 -q 1 -r \
        -D publish message-expiry-interval "$EXPIRY_S" -t "$TOPIC" -s >/dev/null 2>&1; then
        printf '%s' "$fp" > "$STATE_DIR/last_fp.new" && mv "$STATE_DIR/last_fp.new" "$STATE_DIR/last_fp"
        printf '%s' "$now" > "$STATE_DIR/last_pub_ts.new" && mv "$STATE_DIR/last_pub_ts.new" "$STATE_DIR/last_pub_ts"
    fi
}

case "${1:---once}" in --once|--service) mode="${1:---once}" ;; *) exit 2 ;; esac
test -r "$XDG_CONFIG_HOME/mosquitto_pub"
test -r "$CFG_FILE"
awk '$2=="/tmp" && $3=="tmpfs"{ok=1} END{exit !ok}' /proc/mounts
[ ! -L "$STATE_DIR" ] || exit 1
mkdir -p "$STATE_DIR"
chmod 0700 "$STATE_DIR"

poll_seconds=$(read_poll_seconds)
trap 'exit 0' INT TERM

if [ "$mode" = --once ]; then
    publish_once
else
    while :; do
        publish_once || true
        sleep "$poll_seconds"
    done
fi
