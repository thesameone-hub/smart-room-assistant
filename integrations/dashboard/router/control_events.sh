#!/bin/sh
set -eu
umask 077
export XDG_CONFIG_HOME=/etc/cgdn1-dashboard-control
while :; do
    mosquitto_sub -h 127.0.0.1 -V mqttv5 -R -k 15 -q 1 -t cgdn1/notify/response -t cgdn1/control/result -F '%p' --quiet |
        ucode /usr/share/cgdn1-dashboard/router/control_events.uc
    sleep 2
done
