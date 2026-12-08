#!/bin/sh
set -eu
umask 077
export XDG_CONFIG_HOME=/etc/cgdn1-productivity/mqtt
base=/usr/share/cgdn1-dashboard/router
trap 'exit 0' INT TERM

while [ "$(cat /etc/cgdn1-productivity/enabled 2>/dev/null)" = 1 ]; do
    if batch=$(ucode "$base/productivity_publish.uc"); then
        printf '%s\n' "$batch" | timeout 4 mosquitto_pub -h 127.0.0.1 -q 1 -l \
            -t home/productivity/agenda --quiet || :
    fi
    sleep 30
done
