#!/bin/sh
# One continuous subscription feeds collect.uc, which removes the connection markers when its
# input ends. The input ends only when the subscription dies or the broker stops answering.
set -eu
umask 027
export XDG_CONFIG_HOME=/etc/cgdn1-dashboard
base=/usr/share/cgdn1-dashboard/router
cache=/tmp/cgdn1-dashboard
[ ! -L "$cache/history" ]
mkdir -p "$cache/history"

set -- -t cgdn1/status -t cgdn1/telemetry/summary -t cgdn1/telemetry/intel -t cgdn1/telemetry/history -t home/outdoor/weather -t home/outdoor/aqi
if [ -f "$XDG_CONFIG_HOME/forecast-enabled" ]; then
    set -- "$@" -t home/outdoor/forecast -t home/outdoor/aqi_forecast
fi
if [ -f "$XDG_CONFIG_HOME/infra-enabled" ]; then
    set -- "$@" -t home/infra/transmission/status -t home/infra/nas/status -t home/infra/backup/status -t home/infra/network/status -t home/infra/routers/status
fi
if [ "${CGDN1_PRODUCTIVITY_ENABLED:-0}" = 1 ]; then
    set -- "$@" -t cgdn1/productivity/sessions -t cgdn1/productivity/events
fi

pidfile=$cache/feed.pid
collect= probe= report=

alive() { [ -n "$1" ] && kill -0 "$1" 2>/dev/null; }

# The subscriber records its own pid so it can be stopped without stopping the reader.
start_feed() {
    rm -f "$pidfile"
    {
        mosquitto_sub -h 127.0.0.1 -V mqttv5 -k 15 -q 1 -F '%j' "$@" --quiet &
        echo $! > "$pidfile"
        wait $!
    } | ucode "$base/collect.uc" "$cache" &
    collect=$!
}

# Ending the subscription gives collect.uc end of input, so it removes the markers itself.
stop_feed() {
    [ -n "$collect" ] || return 0
    [ -s "$pidfile" ] || sleep 1
    sub=$(cat "$pidfile" 2>/dev/null) || sub=
    [ -z "$sub" ] || kill "$sub" 2>/dev/null || :
    wait "$collect" 2>/dev/null || :
    collect=
    rm -f "$pidfile"
}

shutdown() {
    if alive "$probe"; then kill "$probe" 2>/dev/null || :; fi
    if alive "$report"; then wait "$report" 2>/dev/null || :; fi
    stop_feed
    exit 0
}
trap shutdown INT TERM

# A subscriber left behind by a killed supervisor must not keep writing next to the new one.
old=$(cat "$pidfile" 2>/dev/null) || old=
if [ -n "$old" ] && grep -q mosquitto_sub "/proc/$old/cmdline" 2>/dev/null; then
    kill "$old" 2>/dev/null || :
    sleep 1  # let the old reader remove its markers first
fi

tick=0 failures=0 cycle=0
start_feed "$@"
while :; do
    # Background plus wait keeps the traps responsive.
    sleep 5 &
    wait $! || :
    tick=$((tick + 1))

    # The reader ends when the subscriber does.
    if ! alive "$collect"; then
        stop_feed
        sleep 2
        start_feed "$@"
        continue
    fi

    # mosquitto_sub reconnects silently and an idle topic looks the same as a lost broker,
    # so ask the broker every 30 s. Two misses in a row (about 70 s at worst) are a failure.
    if [ $((tick % 6)) = 0 ]; then
        mosquitto_sub -h 127.0.0.1 -V mqttv5 -t cgdn1/status -E -W 5 --quiet > /dev/null 2>&1 &
        probe=$!
        if wait "$probe"; then
            failures=0
        else
            failures=$((failures + 1))
            if [ "$failures" -ge 2 ]; then
                stop_feed
                start_feed "$@"
                failures=0
            fi
        fi
        probe=
    fi

    # Scheduled reports run beside the subscription, with no browser involved: after 80 s,
    # then about every 11 minutes, and within 80 s of a window change or a deletion.
    if [ $((tick % 16)) = 0 ] && ! alive "$report"; then
        reports=$cache/history/reports.json
        if [ $((cycle % 8)) = 0 ] || [ /etc/cgdn1-history/report.json -nt "$reports" ] ||
           [ /etc/cgdn1-history/deleted.json -nt "$reports" ]; then
            ucode "$base/history_report_run.uc" "$cache/history" /tmp/cgdn1-history-restore &
            report=$!
        fi
        cycle=$((cycle + 1))
    fi
done
