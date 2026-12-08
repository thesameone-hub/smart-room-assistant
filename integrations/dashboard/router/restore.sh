#!/bin/sh
# Runs one restoration pass for each device restart. The collector rewrites the status file on
# every resubscribe, so the trigger is the per-boot id in the device's history feed.
status=/tmp/cgdn1-dashboard/status
state=/tmp/cgdn1-dashboard/history/state.json
done_boot=
last_boot=
tries=0
while :; do
    boot=$(jsonfilter -i "$state" -e '@.feed.boot' 2>/dev/null) || boot=
    if [ -n "$boot" ] && [ "$boot" != "$done_boot" ] &&
       grep -Eq '"state": *"online"' "$status" 2>/dev/null; then
        [ "$boot" = "$last_boot" ] || tries=0
        last_boot=$boot
        sleep 20
        result=$(ucode /usr/share/cgdn1-dashboard/router/restore.uc 2>/dev/null) || result=error
        tries=$((tries + 1))
        case "$result" in
            unreachable|incomplete|error) [ "$tries" -lt 5 ] || done_boot=$boot ;;
            *) done_boot=$boot ;;
        esac
        [ "$result" = unchanged ] || [ "$result" = nothing ] || logger -t cgdn1-restore "$result"
    fi
    sleep 30
done
