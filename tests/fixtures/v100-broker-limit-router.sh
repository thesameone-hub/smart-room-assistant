#!/bin/sh
# Private loopback Mosquitto broker-limit check (message_size_limit 512, max_packet_size 1024).
# Run in a fresh /tmp/cgdn1-broker.* directory holding:
#   ./router/control_events.uc       (integrations/dashboard/router/control_events.uc)
#   ./mqtt-worst-case-payloads.txt   (tests/fixtures/mqtt-worst-case-payloads.txt)
# Never touches the production broker, its default MQTT port, or any production file.
set -eu
d=$PWD
case "$d" in /tmp/cgdn1-broker.*) ;; *) echo 'run inside /tmp/cgdn1-broker.*' >&2; exit 2 ;; esac
umask 077
export LC_ALL=C

[ -r "$d/router/control_events.uc" ] || { echo 'missing router/control_events.uc' >&2; exit 2; }
[ -r "$d/mqtt-worst-case-payloads.txt" ] || { echo 'missing mqtt-worst-case-payloads.txt' >&2; exit 2; }

broker_port=$((46000 + $$ % 500))
mqtt="-h 127.0.0.1 -p $broker_port"
mkdir -p "$d/broker" "$d/work" "$d/control"

broker=
sub_pid=
listener_pid=
cleanup() {
    kill ${listener_pid:-} ${sub_pid:-} ${broker:-} 2>/dev/null || :
    if [ -r "$d/broker/mosquitto.pid" ]; then
        kill "$(cat "$d/broker/mosquitto.pid")" 2>/dev/null || :
    fi
    wait 2>/dev/null || :
}
trap cleanup EXIT INT TERM

cat > "$d/broker/broker.conf" <<EOF
listener $broker_port 127.0.0.1
allow_anonymous true
persistence false
max_packet_size 1024
message_size_limit 512
pid_file $d/broker/mosquitto.pid
log_dest file $d/broker/broker.log
log_type error
log_type warning
EOF
chmod 644 "$d/broker/broker.conf"

if [ "$(id -u)" -eq 0 ] && id -u mosquitto >/dev/null 2>&1; then
    chmod 711 "$d"
    chmod 755 "$d/broker"
    chown -R mosquitto:mosquitto "$d/broker"
    cp "$(command -v mosquitto)" "$d/mosquitto"
    chmod 755 "$d/mosquitto"
    start-stop-daemon -S -c mosquitto -x "$d/mosquitto" -- -c "$d/broker/broker.conf" >/dev/null 2>&1 &
    broker=$!
else
    mosquitto -c "$d/broker/broker.conf" >/dev/null 2>&1 &
    broker=$!
fi

ready=0
for _ in 1 2 3 4 5; do
    if kill -0 "$broker" 2>/dev/null && mosquitto_pub $mqtt -V mqttv5 -q 0 -t 'probe/ready' -m '1' >/dev/null 2>&1; then
        ready=1
        break
    fi
    sleep 1
done
if [ "$ready" -ne 1 ]; then
    echo 'FAIL private mosquitto did not become ready' >&2
    [ -r "$d/broker/broker.log" ] && head -n 10 "$d/broker/broker.log" >&2
    exit 1
fi

# --- 1. Every representative worst-case payload (<= 512 B) is delivered intact ---
TAB=$(printf '\t')
idx=0
pages_sample=
while IFS="$TAB" read -r topic payload; do
    [ -n "$topic" ] || continue
    idx=$((idx + 1))
    bytes=$(printf '%s' "$payload" | wc -c | tr -d ' ')
    [ "$bytes" -le 512 ] || { echo "FAIL sample #$idx ($topic) is $bytes B (> 512)" >&2; exit 1; }
    printf '%s' "$payload" > "$d/work/send.json"
    printf '%s\n' "$payload" > "$d/work/send.nl"
    test_topic="fixture/s$idx/$topic"
    mosquitto_pub $mqtt -V mqttv5 -q 1 -r -t "$test_topic" -f "$d/work/send.json"
    mosquitto_sub $mqtt -V mqttv5 -q 1 -C 1 -W 5 -t "$test_topic" -F '%p' --quiet > "$d/work/recv.nl"
    cmp -s "$d/work/send.nl" "$d/work/recv.nl" || {
        echo "FAIL sample #$idx ($topic, $bytes B) altered or dropped" >&2
        exit 1
    }
    if [ -z "$pages_sample" ] && [ "$topic" = 'cgdn1/control/result' ]; then
        case "$payload" in
            *'"op":"smart_pages"'*) pages_sample=$payload ;;
        esac
    fi
done < "$d/mqtt-worst-case-payloads.txt"
[ "$idx" -gt 0 ] || { echo 'FAIL no sample payloads read' >&2; exit 1; }
echo "Delivered all $idx worst-case sample payloads intact through private broker."

# --- 2. Boundary check: exact 512 B delivered intact, 513 B dropped ---
z62=$(printf '%062d' 0)
z496="$z62$z62$z62$z62$z62$z62$z62$z62"
printf '{"v":1,"pad":"%s"}' "$z496" > "$d/work/p512.json"
printf '{"v":1,"pad":"%s0"}' "$z496" > "$d/work/p513.json"
[ "$(wc -c < "$d/work/p512.json" | tr -d ' ')" -eq 512 ]
[ "$(wc -c < "$d/work/p513.json" | tr -d ' ')" -eq 513 ]

rm -f "$d/work/boundary.out"
mosquitto_sub $mqtt -V mqttv5 -q 0 -W 8 -t 'boundary/#' -F '%t %p' --quiet > "$d/work/boundary.out" &
sub_pid=$!
sleep 1
mosquitto_pub $mqtt -V mqttv5 -q 1 -t 'boundary/ok512' -f "$d/work/p512.json"
mosquitto_pub $mqtt -V mqttv5 -q 0 -t 'boundary/drop513' -f "$d/work/p513.json" >/dev/null 2>&1 || :
mosquitto_pub $mqtt -V mqttv5 -q 1 -t 'boundary/end' -m 'done'
for _ in 1 2 3 4 5; do
    grep -Fxq 'boundary/end done' "$d/work/boundary.out" 2>/dev/null && break
    sleep 1
done
kill "$sub_pid" 2>/dev/null || :
wait "$sub_pid" 2>/dev/null || :
sub_pid=

grep -Fxq 'boundary/end done' "$d/work/boundary.out" || { echo 'FAIL boundary sentinel missing' >&2; exit 1; }
grep -Fxq "boundary/ok512 $(cat "$d/work/p512.json")" "$d/work/boundary.out" || {
    echo 'FAIL exact 512 B payload was not delivered intact' >&2
    exit 1
}
if grep -q '^boundary/drop513 ' "$d/work/boundary.out"; then
    echo 'FAIL 513 B payload was delivered despite message_size_limit 512' >&2
    exit 1
fi
echo 'Boundary check passed: 512 B delivered intact, 513 B dropped.'

# --- 3. Router control_events.uc records receipt for worst-case pages result via broker ---
[ -n "$pages_sample" ] || { echo 'FAIL smart_pages sample missing from payload file' >&2; exit 1; }
cp "$d/router/control_events.uc" "$d/work/ce.uc"
sed -i -e "s|/tmp/cgdn1-dashboard-control|$d/control|g" "$d/work/ce.uc"
rm -rf "$d/control/pending" "$d/control/receipt"
mkdir -p "$d/control/pending"

now=$(date +%s)
live_pages=$(printf '%s' "$pages_sample" | sed "s/\"ts\":[0-9][0-9]*/\"ts\":$now/")
live_bytes=$(printf '%s' "$live_pages" | wc -c | tr -d ' ')
[ "$live_bytes" -le 512 ] || { echo "FAIL live pages result is $live_bytes B (> 512)" >&2; exit 1; }
rid=$(jsonfilter -s "$live_pages" -e '@.id')
rop=$(jsonfilter -s "$live_pages" -e '@.op')
printf '{"v":1,"ts":%s,"ttl":15,"id":"%s","op":"%s"}' "$now" "$rid" "$rop" > "$d/control/pending/command"
printf '%s' "$live_pages" > "$d/work/live_pages.json"
printf '%s\n' "$live_pages" > "$d/work/live_pages.nl"

{
    mosquitto_sub $mqtt -V mqttv5 -R -q 1 -W 8 -C 1 -t 'cgdn1/control/result' -F '%p' --quiet |
        ucode "$d/work/ce.uc"
} &
listener_pid=$!
sleep 1
mosquitto_pub $mqtt -V mqttv5 -q 1 -t 'cgdn1/control/result' -f "$d/work/live_pages.json"
wait "$listener_pid"
listener_pid=

[ -f "$d/control/receipt" ] || { echo 'FAIL control_events.uc did not record receipt for worst-case pages result' >&2; exit 1; }
cmp -s "$d/work/live_pages.nl" "$d/control/receipt" || {
    echo 'FAIL recorded receipt does not match worst-case pages result' >&2
    exit 1
}
echo "Router listener recorded receipt for ${live_bytes}-byte worst-case pages result."
echo 'V1.0 broker-limit Router fixture passed.'
