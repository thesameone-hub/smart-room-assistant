#!/bin/sh
set -eu
umask 027

: "${CFG:=/etc/cgdn1-nas/nas.json}"
: "${OUT_DIR:=/tmp/cgdn1-nas-smart}"
: "${PROC_MOUNTS:=/proc/mounts}"
: "${SYS_BLOCK:=/sys/block}"
OUT_FILE="$OUT_DIR/probe.json"

test -r "$CFG"
[ "$(jsonfilter -i "$CFG" -e '@.enabled')" = 'true' ] || exit 0
awk '$2=="/tmp" && $3=="tmpfs"{ok=1} END{exit !ok}' "$PROC_MOUNTS"
[ ! -L "$OUT_DIR" ] || exit 1
mkdir -p "$OUT_DIR"
[ "${CGDN1_SKIP_CHOWN:-0}" = 1 ] || chown root:cgdn1-nas "$OUT_DIR"
chmod 0750 "$OUT_DIR"

mount_point=$(jsonfilter -i "$CFG" -e '@.mount_point')
expected_vendor=$(jsonfilter -i "$CFG" -e '@.expected_vendor')
expected_model=$(jsonfilter -i "$CFG" -e '@.expected_model')
smart_type=$(jsonfilter -i "$CFG" -e '@.smart_type')
poll_seconds=$(jsonfilter -i "$CFG" -e '@.smart_poll_seconds' || echo 1800)

probe_once() {
    local now src dev vendor model out rc upper power smart detail
    now=$(date +%s)
    src=$(awk -v mp="$mount_point" '$2 == mp {print $1; exit}' "$PROC_MOUNTS")
    dev=""
    case "$src" in
        /dev/sd[a-z]*)
            dev=${src#/dev/}
            dev=${dev%%[0-9]*}
            ;;
        /dev/nvme[0-9]*n[0-9]*p[0-9]*)
            dev=${src#/dev/}
            dev=${dev%p*}
            ;;
    esac

    if [ -z "$dev" ] || [ ! -r "$SYS_BLOCK/$dev/device/vendor" ] || [ ! -r "$SYS_BLOCK/$dev/device/model" ]; then
        printf '{"ts":%s,"dev":"","disk_ok":false,"rc":2,"power":"unavailable","smart":"unavailable","detail":"unmounted"}\n' "$now" > "$OUT_FILE.new"
        [ "${CGDN1_SKIP_CHOWN:-0}" = 1 ] || chown root:cgdn1-nas "$OUT_FILE.new"
        chmod 0640 "$OUT_FILE.new"
        mv "$OUT_FILE.new" "$OUT_FILE"
        return 0
    fi

    vendor=$(sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' "$SYS_BLOCK/$dev/device/vendor")
    model=$(sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' "$SYS_BLOCK/$dev/device/model")
    if [ "$vendor" != "$expected_vendor" ] || [ "$model" != "$expected_model" ]; then
        printf '{"ts":%s,"dev":"%s","disk_ok":false,"rc":0,"power":"unknown","smart":"unavailable","detail":"identity_mismatch"}\n' "$now" "$dev" > "$OUT_FILE.new"
        [ "${CGDN1_SKIP_CHOWN:-0}" = 1 ] || chown root:cgdn1-nas "$OUT_FILE.new"
        chmod 0640 "$OUT_FILE.new"
        mv "$OUT_FILE.new" "$OUT_FILE"
        return 0
    fi

    rc=0
    out=$(smartctl -n standby,3,5 -d "$smart_type" -H "/dev/$dev" 2>&1) || rc=$?
    upper=$(printf '%s' "$out" | tr 'a-z' 'A-Z')
    power="unknown"
    smart="unavailable"
    detail="probe_error"

    if [ "$rc" -eq 3 ] && printf '%s' "$upper" | grep -Eq 'STANDBY|SLEEP'; then
        power="standby"; smart="unknown"; detail="standby"
    elif [ "$rc" -eq 5 ]; then
        power="unknown"; smart="unavailable"; detail="power_mode_unsupported"
    elif printf '%s' "$upper" | grep -q 'PERMISSION DENIED'; then
        power="unknown"; smart="unavailable"; detail="permission_denied"
    elif printf '%s' "$upper" | grep -Eq 'NO SUCH FILE|NO SUCH DEVICE|NOT FOUND'; then
        power="unavailable"; smart="unavailable"; detail="disconnected"
    elif printf '%s' "$upper" | grep -q 'UNKNOWN USB BRIDGE'; then
        power="unknown"; smart="unavailable"; detail="unsupported_bridge"
    elif [ "$rc" -eq 0 ] && printf '%s' "$upper" | grep -q 'PASSED'; then
        power="active"; smart="passed"; detail="ok"
    elif printf '%s' "$upper" | grep -q 'FAILED' || { [ "$rc" -ne 0 ] && [ "$rc" -ne 2 ] && [ "$rc" -ne 3 ] && [ "$rc" -ne 5 ] && [ $((rc & 8)) -ne 0 ]; }; then
        power="active"; smart="failed"; detail="smart_error"
    elif [ "$rc" -eq 2 ]; then
        power="unavailable"; smart="unavailable"; detail="open_failed"
    fi

    printf '{"ts":%s,"dev":"%s","disk_ok":true,"rc":%d,"power":"%s","smart":"%s","detail":"%s"}\n' \
        "$now" "$dev" "$rc" "$power" "$smart" "$detail" > "$OUT_FILE.new"
    [ "${CGDN1_SKIP_CHOWN:-0}" = 1 ] || chown root:cgdn1-nas "$OUT_FILE.new"
    chmod 0640 "$OUT_FILE.new"
    mv "$OUT_FILE.new" "$OUT_FILE"
}

trap 'exit 0' INT TERM
case "${1:---service}" in
    --once)
        probe_once
        ;;
    --service)
        while :; do
            probe_once || :
            sleep "$poll_seconds"
        done
        ;;
    *)
        exit 2
        ;;
esac
