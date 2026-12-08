#!/bin/sh
# Invoked only by control.uc with a locally generated command ID.
set -eu
umask 077
export LC_ALL=C
export XDG_CONFIG_HOME=/etc/cgdn1-dashboard-control
pending=/tmp/cgdn1-dashboard-control/pending
if [ "${1:-}" = "--action" ]; then
    [ -r "$pending/action" ] && [ "$(wc -c <"$pending/action")" -le 512 ]
    test -r "$XDG_CONFIG_HOME/mosquitto_pub"
    timeout 1 mosquitto_pub -h 127.0.0.1 -V mqttv5 -q 1 -D publish message-expiry-interval 1800 \
        -t home/intel/action -f "$pending/action" >/dev/null 2>&1 || :
    exit 0
fi
case "${1:-}" in *[!0-9a-f]*|'') exit 2 ;; esac
[ "${#1}" -eq 32 ]
[ "$(wc -c <"$pending/command")" -le 512 ]
test -r "$XDG_CONFIG_HOME/mosquitto_pub"
topic=cgdn1/control/set
if [ "$(jsonfilter -i "$pending/command" -e '@.op')" = productivity ]; then
    topic=cgdn1/productivity/set
fi
timeout 1 mosquitto_pub -h 127.0.0.1 -V mqttv5 -q 1 -D publish message-expiry-interval 15 \
    -t "$topic" -f "$pending/command" >/dev/null 2>&1 || :
for attempt in 1 2; do
    id=$(jsonfilter -i /tmp/cgdn1-dashboard-control/receipt -e '@.id' 2>/dev/null) || id=
    [ "$id" != "$1" ] || exit 0
    sleep 1
done
