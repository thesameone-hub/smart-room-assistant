#!/bin/sh
# Disk copy of the tmpfs history under one of three persistence policies.
#
#   ram    (default) nothing is read from or written to disk.
#   awake  the drive is used only when "smartctl -n standby" reports it is already spinning.
#   daily  as awake, plus one pre-reboot flush that may wake a sleeping drive, and only when
#          unsaved history exists. It requires "daily_wake_approved": true as a second switch;
#          without it this policy behaves exactly like awake.
#
# Configuration /etc/cgdn1-dashboard/history.json (absent means ram):
#   {"policy":"awake","mount_point":"/mnt/usb","directory":"cgdn1-history",
#    "smart_type":"sat","retention_days":90,"daily_wake_approved":false}
#
# The CGDN1_* variables exist so isolated fixtures can substitute RAM directories.
set -eu
umask 027

config=${CGDN1_CONFIG:-/etc/cgdn1-dashboard/history.json}
live=${CGDN1_LIVE:-/tmp/cgdn1-dashboard/history}
restored=${CGDN1_RESTORED:-/tmp/cgdn1-history-restore}
mounts=${CGDN1_MOUNTS:-/proc/mounts}
mount_prefix=${CGDN1_MOUNT_PREFIX:-/mnt}
library=${CGDN1_LIBRARY:-/usr/share/cgdn1-dashboard/router}
cuts=${CGDN1_CUTS:-/etc/cgdn1-history/deleted.json}
group=${CGDN1_GROUP:-cgdn1-dashboard}
interval=21600

mode=${1:---service}
case "$mode" in --service|--once|--final) ;; *) exit 2 ;; esac
awk '$2=="/tmp" && $3=="tmpfs"{ok=1} END{exit !ok}' /proc/mounts
[ ! -L "$restored" ] || exit 1
mkdir -p "$restored"
# Only root writes here. Two unprivileged accounts read it (the report runner and the dashboard
# CGI), so files are readable by name while the directory stays unlistable to other accounts.
chgrp "$group" "$restored"
chmod 2751 "$restored"

[ -r "$config" ] || exit 0
policy=$(jsonfilter -i "$config" -e '@.policy')
case "$policy" in awake|daily) ;; *) exit 0 ;; esac
# The web account cannot read the dashboard configuration directory. Publish a copy of this
# secret-free file where it can, so the History view reports the policy actually in force.
cp "$config" "$restored/policy.json"
chmod 0644 "$restored/policy.json"
approved=$(jsonfilter -i "$config" -e '@.daily_wake_approved' || echo false)
mount_point=$(jsonfilter -i "$config" -e '@.mount_point')
directory=$(jsonfilter -i "$config" -e '@.directory')
smart_type=$(jsonfilter -i "$config" -e '@.smart_type')
retention=$(jsonfilter -i "$config" -e '@.retention_days')
case "$mount_point" in "$mount_prefix"/*) ;; *) exit 2 ;; esac
case "${mount_point#"$mount_prefix"/}" in ''|*[!A-Za-z0-9_-]*) exit 2 ;; esac
case "$directory" in ''|*[!A-Za-z0-9_-]*) exit 2 ;; esac
case "$smart_type" in ''|*[!a-z0-9,]*) exit 2 ;; esac
case "$retention" in ''|*[!0-9]*) exit 2 ;; esac
disk="$mount_point/$directory"

# The block device behind the configured mount point, or failure when it is not mounted.
# Writing without this check could create files on the internal flash.
device() {
    src=$(awk -v mp="$mount_point" '$2 == mp {print $1; exit}' "$mounts")
    case "$src" in /dev/sd[a-z]*) printf '%s' "${src%%[0-9]*}" ;; *) return 1 ;; esac
}

# /proc/mounts and the smartctl power-mode query do not spin up a drive.
disk_awake() {
    dev=$(device) || return 1
    smartctl -n standby,3 -d "$smart_type" -i "$dev" >/dev/null 2>&1
}

run() {
    [ ! -L "$disk" ] || return 1
    mkdir -p "$disk" || return 1
    if [ "$1" = flush ]; then
        # Keep at least 64 MiB free on the target filesystem.
        free_kb=$(df -k "$disk" | awk 'NR==2{print $4}')
        [ "${free_kb:-0}" -ge 65536 ] || return 1
    fi
    ucode "$library/history_archive.uc" "$1" "$live" "$restored" "$disk" "$retention" "$cuts" || return 1
    chgrp "$group" "$restored"/* 2>/dev/null || :
    chmod 0644 "$restored"/* 2>/dev/null || :
    [ "$1" != flush ] || sync
}

# Restores once after a restart, then writes. Callers decide whether the drive may be used.
transfer() {
    if [ ! -e "$restored/.restored" ]; then
        run restore || return 1
        : > "$restored/.restored"
    fi
    run flush || return 1
    : > "$restored/.flushed"
}

attempt() {
    disk_awake || return 1
    transfer
}

# True when a live day file or a deletion is newer than the last successful flush.
unsaved() {
    set -- "$live"/day.*.json
    [ -e "$1" ] || return 1
    [ -e "$restored/.flushed" ] || return 0
    [ -n "$(find "$live" -name 'day.*.json' -newer "$restored/.flushed" 2>/dev/null)" ] ||
        { [ -e "$cuts" ] && [ -n "$(find "$cuts" -newer "$restored/.flushed" 2>/dev/null)" ]; }
}

# The pre-reboot flush. Returns success when nothing further should be tried today.
final() {
    unsaved || return 0
    attempt && return 0
    [ "$policy" = daily ] && [ "$approved" = true ] || return 1
    device >/dev/null || return 1
    # One wake only: success or failure, no retry the same day.
    transfer || echo "cgdn1-history: pre-reboot flush failed" >&2
    return 0
}

# The drive is queried at most every 30 minutes, matching the existing SMART probe cadence, and
# written at most once per interval after the first restore.
checked=0
due() {
    now=$(date +%s)
    [ $((now - checked)) -ge 1800 ] || return 1
    if [ -e "$restored/.restored" ] && [ -e "$restored/.flushed" ]; then
        previous=$(date -r "$restored/.flushed" +%s)
        [ $((now - previous)) -ge "$interval" ] || return 1
    fi
    checked=$now
}

# One scheduler step. $1 is the local time as HH:MM, $2 identifies the day.
final_day=
step() {
    case "$1" in
        03:4[5-9]|03:5*)
            if [ "$final_day" != "$2" ] && final; then final_day=$2; fi
            ;;
        *)
            if due; then attempt || :; fi
            ;;
    esac
}

case "$mode" in
    --once) attempt || exit 3 ;;
    --final) final || exit 3 ;;
    --service)
        trap 'exit 0' INT TERM
        while :; do
            step "$(date +%H:%M)" "$(date +%j)"
            sleep 300 &
            wait $!
        done
        ;;
esac
