#!/bin/sh
set -eu
umask 077
export XDG_CONFIG_HOME=/etc/cgdn1-dashboard-control
while :; do
    set -- -t cgdn1/notify/response -t cgdn1/control/result
    if [ "${CGDN1_PRODUCTIVITY_ENABLED:-0}" = 1 ]; then
        set -- "$@" -t cgdn1/productivity/result
    fi
    mosquitto_sub -h 127.0.0.1 -V mqttv5 -R -k 15 -q 1 "$@" -F '%p' --quiet |
        ucode /usr/share/cgdn1-dashboard/router/control_events.uc
    sleep 2
done
