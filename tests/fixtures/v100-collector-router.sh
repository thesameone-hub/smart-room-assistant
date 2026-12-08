#!/bin/sh
# A1 native check: the shipped collector.sh and collect.uc against a private loopback broker.
# Run as root in a fresh /tmp/cgdn1-a1.* directory holding ./router. All paths are rewritten
# into that directory; no production service, broker, configuration or drive is touched.
# SOAK (seconds) defaults to 840: ten of the former 82 s subscription cycles plus margin.
set -eu
d=$PWD
case "$d" in /tmp/cgdn1-a1.*) ;; *) echo 'run inside /tmp/cgdn1-a1.*' >&2; exit 2 ;; esac
soak=${SOAK:-840}
umask 077
mkdir -p app cache config hist restore
port=$((42300 + $$ % 700))
cp router/*.uc app/
sed -i -e "s|/etc/cgdn1-history|$d/hist|g" -e "s|/etc/cgdn1-dashboard/|$d/config/|g" app/*.uc
sed -e "s|/etc/cgdn1-dashboard|$d/config|g" -e "s|/usr/share/cgdn1-dashboard/router|$d/app|g" \
    -e "s|/tmp/cgdn1-history-restore|$d/restore|g" -e "s|/tmp/cgdn1-dashboard|$d/cache|g" \
    -e "s|/etc/cgdn1-history|$d/hist|g" -e "s|-h 127.0.0.1|-h 127.0.0.1 -p $port|g" router/collector.sh > app/collector.sh
export XDG_CONFIG_HOME=$d/config
printf 'listener %s 127.0.0.1\nallow_anonymous true\npersistence false\nuser root\n' "$port" > broker.conf

fail() { echo "FAIL: $*"; exit 1; }
start_broker() { mosquitto -c broker.conf >> broker.log 2>&1 & broker=$!; sleep 1; }
start_collector() { sh app/collector.sh >> collector.log 2>&1 & supervisor=$!; sleep 3; }
subscribers() { pgrep -f "mosquitto_sub -h 127.0.0.1 -p $port .*-k 15" | wc -l; }
readers() { pgrep -f "$d/app/collect.uc" | wc -l; }
rss() { awk '/VmRSS/ {print $2}' "/proc/$(pgrep -f "$d/app/collect.uc" | head -1)/status"; }
cleanup() {
    kill -CONT "$broker" 2>/dev/null || :
    kill "${supervisor:-0}" 2>/dev/null || :
    sleep 2
    kill "$broker" 2>/dev/null || :
    pkill -f "mosquitto_sub -h 127.0.0.1 -p $port " 2>/dev/null || :
}
trap cleanup EXIT

pub() { mosquitto_pub -h 127.0.0.1 -p "$port" "$@" 2>/dev/null; }
online() { pub -r -t cgdn1/status -m '{"v":1,"ts":null,"fw":"0.9.0","state":"online"}'; }
n=400
telemetry() {
    n=$((n + 1))
    pub -t cgdn1/telemetry/summary -m "{\"v\":1,\"ts\":$(date +%s),\"temp\":21.5,\"rh\":48,\"co2\":$n,\"pm25\":18,\"pm10\":25,\"pm1\":9,\"snoozed\":false,\"act\":\"None\",\"rsn\":\"None\",\"heap\":90000,\"sev\":\"OK\"}"
}
seen() { [ "$(jsonfilter -i cache/indoor -e '@.value.co2' 2>/dev/null)" = "$n" ]; }
marked() { [ -e cache/connected ] && [ -e cache/status ]; }
# Seconds until the condition holds, publishing as a live device would.
until_ok() {
    began=$(date +%s)
    while :; do
        if [ "$1" = down ]; then
            [ ! -e cache/connected ] && [ ! -e cache/status ] && break
        else
            online || :; telemetry || :; sleep 1
            marked && seen && break
        fi
        [ $(($(date +%s) - began)) -lt 120 ] || fail "$2: not within 120 s"
        sleep 1
    done
    echo $(($(date +%s) - began))
}

start_broker
online
start_collector
telemetry; sleep 2
marked && seen || fail 'no data at start'
first_sub=$(cat cache/feed.pid)
rss_start=$(rss)

# --- Continuous subscription ---------------------------------------------------------------
sent=0 missed=0 absent=0 samples=0 deleted_at=0 delete_seen=0 first_report=0 report_runs=0 last_report=
began=$(date +%s)
while [ $(($(date +%s) - began)) -lt "$soak" ]; do
    telemetry; sent=$((sent + 1)); sleep 1
    seen || missed=$((missed + 1))
    for i in 1 2 3 4; do
        samples=$((samples + 1)); marked || absent=$((absent + 1)); sleep 1
    done
    elapsed=$(($(date +%s) - began))
    stamp=$(date -r cache/history/reports.json +%s 2>/dev/null) || stamp=
    if [ -n "$stamp" ] && [ "$stamp" != "$last_report" ]; then
        report_runs=$((report_runs + 1)); last_report=$stamp
        [ "$first_report" != 0 ] || first_report=$elapsed
        if [ "$deleted_at" != 0 ] && [ "$delete_seen" = 0 ]; then delete_seen=$((elapsed - deleted_at)); fi
        echo "report written at ${elapsed}s"
    fi
    if [ "$deleted_at" = 0 ] && [ "$elapsed" -ge $((soak / 3)) ] && [ "$report_runs" -gt 0 ]; then
        printf '{"weather":%s}' "$(date +%s)" > hist/deleted.json
        deleted_at=$elapsed
        echo "deletion marker written at ${elapsed}s"
    fi
done
echo "soak=${soak}s sent=$sent missed=$missed marker_samples=$samples marker_absent=$absent"
echo "subscriber pid start=$first_sub end=$(cat cache/feed.pid) collect.uc rss_kb start=$rss_start end=$(rss)"
echo "reports: first_after=${first_report}s writes=$report_runs after_deletion=${delete_seen}s"
[ "$missed" = 0 ] || fail 'telemetry was lost'
[ "$absent" = 0 ] || fail 'false disconnect'
[ "$(cat cache/feed.pid)" = "$first_sub" ] || fail 'the subscription was replaced'
[ "$(subscribers)" = 1 ] || fail 'subscriber count'
[ "$report_runs" -ge 2 ] || fail 'scheduled reports'
[ "$delete_seen" -gt 0 ] && [ "$delete_seen" -le 100 ] || fail 'report after deletion'

# --- Genuine failures ------------------------------------------------------------------------
kill -9 "$broker"
t=$(until_ok down 'broker killed'); echo "broker killed: detected in ${t}s"
[ "$t" -le 90 ] || fail 'detection over 90 s'
sleep 20
[ ! -e cache/connected ] || fail 'marker returned without a broker'
start_broker
t=$(until_ok up 'broker restarted'); echo "broker restarted: recovered in ${t}s"

kill -STOP "$broker"
t=$(until_ok down 'broker hung'); echo "broker hung: detected in ${t}s"
[ "$t" -le 90 ] || fail 'detection over 90 s'
sleep 15
kill -CONT "$broker"
t=$(until_ok up 'broker resumed'); echo "broker resumed: recovered in ${t}s"
sleep 8
[ "$(subscribers)" = 1 ] && [ "$(readers)" = 1 ] || fail "processes after hang: $(subscribers)/$(readers)"

kill -9 "$broker"; sleep 2; start_broker
t=$(until_ok up 'quick broker restart'); echo "quick broker restart: data again in ${t}s"

kill "$(cat cache/feed.pid)"
sleep 12
t=$(until_ok up 'subscriber died'); echo "subscriber killed: recovered"
[ "$(subscribers)" = 1 ] && [ "$(readers)" = 1 ] || fail 'processes after subscriber death'

kill "$(pgrep -f "$d/app/collect.uc" | head -1)"
sleep 12
t=$(until_ok up 'reader died'); echo "reader killed: recovered"
[ "$(subscribers)" = 1 ] && [ "$(readers)" = 1 ] || fail 'processes after reader death'

# --- Service stop and an abandoned supervisor --------------------------------------------------
kill "$supervisor"; wait "$supervisor" 2>/dev/null || :
sleep 1
[ "$(subscribers)" = 0 ] && [ "$(readers)" = 0 ] || fail 'processes left after stop'
[ ! -e cache/connected ] && [ ! -e cache/status ] || fail 'markers left after stop'
echo 'stop: no process or marker left'

start_collector
kill -9 "$supervisor"; sleep 1
start_collector
online; telemetry; sleep 2
marked && seen || fail 'no data after a killed supervisor'
[ "$(subscribers)" = 1 ] && [ "$(readers)" = 1 ] || fail "orphans: $(subscribers)/$(readers)"
echo 'killed supervisor: one subscriber and one reader after restart'
kill "$supervisor"; wait "$supervisor" 2>/dev/null || :
echo 'PASS: A1 collector native checks'
