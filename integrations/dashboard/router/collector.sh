#!/bin/sh
set -eu
umask 027
export XDG_CONFIG_HOME=/etc/cgdn1-dashboard
base=/usr/share/cgdn1-dashboard/router
cache=/tmp/cgdn1-dashboard

trap 'exit 0' INT TERM
set -- -t cgdn1/status -t cgdn1/telemetry/summary -t home/outdoor/weather -t home/outdoor/aqi
if [ -f "$XDG_CONFIG_HOME/forecast-enabled" ]; then
    set -- "$@" -t home/outdoor/forecast
fi
if [ -f "$XDG_CONFIG_HOME/infra-enabled" ]; then
    set -- "$@" -t home/infra/transmission/status -t home/infra/nas/status -t home/infra/backup/status -t home/infra/network/status -t home/infra/routers/status
fi
while :; do
    mosquitto_sub -h 127.0.0.1 -V mqttv5 -k 15 -q 1 -W 80 -F '%j' \
        "$@" --quiet |
        ucode "$base/collect.uc" "$cache"
    sleep 2
done
