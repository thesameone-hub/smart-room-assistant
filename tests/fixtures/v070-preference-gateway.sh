#!/bin/sh
# Run inside a new private fixture directory populated with the router sources.
set -eu
d=$PWD
case "$d" in /tmp/cgdn1-preference.??????) ;; *) exit 2 ;; esac
umask 077
broker_port=$((45000 + $$ % 500))
http_port=$((broker_port + 500))
origin=http://127.0.0.1:$http_port
topic="fixture/${d##*/}/control"
printf '%s %s\n' "$broker_port" "$http_port" > ports
mqtt="-h 127.0.0.1 -p $broker_port"
mkdir -p www/cgi-bin control control/sessions config library
chmod 711 "$d"
chmod 755 www www/cgi-bin
touch config/mosquitto_pub
printf '1\n' > control/enabled
printf '%032d' 1 > control/csrf
chown -R cgdn1-dashboard:cgdn1-dashboard control config library
chmod 0700 control control/sessions
for file in *.uc control.sh dashboard.cgi; do
    sed -i -e "s|cgdn1/control/|$topic/|g" -e "s|/usr/share/cgdn1-dashboard/router|$d|g" -e "s|/etc/cgdn1-dashboard/auth.json|$d/config/auth.json|g" \
        -e "s|/tmp/cgdn1-dashboard-control|$d/control|g" -e "s|/etc/cgdn1-productivity|$d/library|g" \
        -e "s|/etc/cgdn1-dashboard-control|$d/config|g" -e "s|-h 127.0.0.1|$mqtt|g" "$file"
done
printf 'v070-synthetic-pass-123\n' | CGDN1_AUTH_USER=admin CGDN1_AUTH_FILE="$d/config/auth.json" \
    CGDN1_SESSION_DIR="$d/control/sessions" CGDN1_AUTH_ITERATIONS=10000 ucode "$d/set_password.uc"
chown root:cgdn1-dashboard config/auth.json
chmod 0640 config/auth.json
chmod 644 ./*.uc control.sh
cp dashboard.cgi www/cgi-bin/dashboard
chmod 755 www/cgi-bin/dashboard
printf 'listener %s 127.0.0.1\nallow_anonymous true\npersistence false\nmessage_size_limit 512\n' "$broker_port" > broker.conf
chmod 644 broker.conf
cp "$(command -v mosquitto)" "$d/mosquitto"
chmod 755 "$d/mosquitto"
start-stop-daemon -S -c mosquitto -x "$d/mosquitto" -- -c "$d/broker.conf" >broker.log 2>&1 &
broker=$!
trap 'kill "$broker" ${server:-} ${reader:-} ${device:-} 2>/dev/null || :; wait || :' EXIT
cp /usr/sbin/uhttpd "$d/uhttpd"
chmod 755 "$d/uhttpd"
start-stop-daemon -S -c cgdn1-dashboard -x "$d/uhttpd" -- -f -c /dev/null -p "127.0.0.1:$http_port" \
    -h "$d/www" -x /cgi-bin -y /=/cgi-bin/dashboard -S -D -R -t 4 -T 5 &
server=$!
sleep 1
if ! kill -0 "$broker" 2>/dev/null; then
    echo 'Fixture broker exited during startup.'
    head -4 broker.log
    exit 1
fi
kill -0 "$server"
test "$(awk '/^Uid:/ {print $2}' /proc/$broker/status)" = "$(id -u mosquitto)"
test "$(awk '/^Uid:/ {print $2}' /proc/$server/status)" = "$(id -u cgdn1-dashboard)"
# This subscriber emulates only the device side of the contract.
cp /bin/busybox "$d/sh"
chmod 755 "$d/sh"
mkdir device-state
chown cgdn1-dashboard:cgdn1-dashboard device-state
cat > simulate.sh <<'SIMULATE'
set -eu
mqtt="-h 127.0.0.1 -p $1"
topic="$2"
cd device-state
    for op in smart_pages read_pages; do
        mosquitto_sub $mqtt -W 10 -C 1 -t "$topic/set" > command
        test "$(jsonfilter -i command -e '@.op')" = "$op"
        if [ "$op" = smart_pages ]; then
            order=$(jsonfilter -i command -e '@.order')
            test "$order" = 012345679abcdefgh8
            storage=pending
        else
            storage=stored
        fi
        id=$(jsonfilter -i command -e '@.id')
        printf '{"v":1,"ts":%d,"id":"%s","op":"%s","status":"applied","order":"%s","storage":"%s"}' \
            "$(date +%s)" "$id" "$op" "$order" "$storage" > ack
        mosquitto_pub $mqtt -t "$topic/result" -f ack
    done
SIMULATE
chmod 644 simulate.sh
mkdir -m 755 device-bin
cp "$d/sh" "$d/device-bin/sh"
chmod 755 "$d/device-bin/sh"
start-stop-daemon -S -c cgdn1-dashboard -x "$d/device-bin/sh" -- "$d/simulate.sh" "$broker_port" "$topic" &
device=$!
start-stop-daemon -S -c cgdn1-dashboard -x "$d/sh" -- -c "mosquitto_sub $mqtt -W 12 -C 2 -t $topic/result | ucode '$d/control_events.uc'" &
reader=$!
sleep 1
fixture_word=v070-synthetic-pass-123
login_body=$(printf '{"username":"admin","password":"%s"}' "$fixture_word")
{ printf 'POST /api/v1/auth/login HTTP/1.0\r\nHost: 127.0.0.1:%s\r\nOrigin: %s\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s' \
    "$http_port" "$origin" "${#login_body}" "$login_body"; sleep 1; } | nc 127.0.0.1 "$http_port" > login-raw
grep -q '^HTTP/1\.[01] 200' login-raw || { head -5 login-raw; exit 1; }
cookie=$(sed -n 's/^Set-Cookie: cgdn1_session=\([0-9a-f]\{64\}\).*/cgdn1_session=\1/p' login-raw | tr -d '\r')
[ -n "$cookie" ] || { echo 'FAIL missing v070 session cookie'; exit 1; }
get_json() {
    { printf 'GET %s HTTP/1.0\r\nHost: 127.0.0.1:%s\r\nCookie: %s\r\nConnection: close\r\n\r\n' "$1" "$http_port" "$cookie"; sleep 1; } |
        nc 127.0.0.1 "$http_port" > get-raw
    grep -q '^HTTP/1\.[01] 200' get-raw || { head -1 get-raw; return 1; }
    sed '1,/^\r$/d' get-raw
}
csrf=$(get_json /api/v1/control/session | jsonfilter -e '@.csrf')
post() {
    { printf 'POST /api/v1/control/set HTTP/1.0\r\nHost: 127.0.0.1:%s\r\nOrigin: %s\r\nCookie: %s\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s' "$http_port" "$origin" "$cookie" "${#1}" "$1"; sleep 3; } |
        nc 127.0.0.1 "$http_port" > raw
    grep -q "^HTTP/1.[01] 200" raw || { head -1 raw; exit 1; }
    sed '1,/^\r$/d' raw > response
    test "$(jsonfilter -i response -e '@.status')" = applied
    test "$(jsonfilter -i response -e '@.storage')" = "$2"
    get_json /api/v1/control/state > state
    cmp response state
}
post "{\"op\":\"smart_pages\",\"order\":\"012345679abcdefgh8\",\"visible\":262143,\"rotate\":0,\"home\":17,\"return_minutes\":0,\"sensors\":\"4000a020000000000000000000000000000000000000000000000000000000000000000000000000256b\",\"p_mode\":1,\"csrf\":\"$csrf\"}" pending
sleep 2
post "{\"op\":\"read_pages\",\"csrf\":\"$csrf\"}" stored
wait "$device"
wait "$reader"
echo 'Native HTTP, page validation, MQTT transport, correlated fixture receipts and pending/stored readback passed.'

# The production library path above is redirected into this fixture before CGI starts.
get_json /api/v1/customization > library-before
test "$(jsonfilter -i library-before -e '@.revision')" = 0
library_post() {
    body=$(printf '{"revision":%s,"csrf":"%s","object":%s}' "$1" "$csrf" "$2")
    { printf 'POST /api/v1/customization HTTP/1.0\r\nHost: 127.0.0.1:%s\r\nOrigin: %s\r\nCookie: %s\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s' "$http_port" "$origin" "$cookie" "${#body}" "$body"; sleep 1; } |
        nc 127.0.0.1 "$http_port" > lib-response
    grep -q "^HTTP/1.[01] $3" lib-response || { head -1 lib-response; return 1; }
}
dwell='{"schema":1,"kind":"dwell","key":17,"seconds":30,"pinned":true}'
clock='{"schema":1,"kind":"clock","key":0,"footer":7,"show_time":false}'
library_post 0 "$dwell" 200
library_post 0 "$clock" 409
library_post 1 '{"schema":1,"kind":"dwell","key":17,"seconds":1,"pinned":true}' 400
library_post 1 "$clock" 200
library_post 2 "$clock" 200
test "$(jsonfilter -i library/customization.json -e '@.revision')" = 2
test "$(jsonfilter -i library/customization.json -e '@.objects[1].footer')" = 7
ucode -e 'import {stat} from "fs"; assert((stat("library/customization.json").mode & 0777) == 0600);'
test "$(jsonfilter -i library/customization.json -e '@.objects[0].seconds')" = 30
get_json /api/v1/customization > library-after
cmp library/customization.json library-after
echo 'Private library creation, atomic save, revision conflict and validation passed under the dashboard UID.'

sleep 2
library_post 2 '{"schema":1,"kind":"layout","key":18,"name":"Desk","layout":4,"widgets":"fghd","before":8,"visible":true,"rotate":true,"home":false}' 200
sleep 2
library_post 3 '{"schema":1,"kind":"palette","key":0,"rgb":2245734,"enabled":true}' 200
get_json /api/v1/customization > library-after
test "$(jsonfilter -i library-after -e '@.revision')" = 4
test "$(jsonfilter -i library-after -e '@.objects[3].rgb')" = 2245734
cmp library/customization.json library-after
echo 'Widget layout and LED palette persisted and matched independent HTTP readback.'
sleep 2
library_post 4 '{"schema":1,"kind":"led_effect","key":0,"source":9,"effect":3,"period":4,"quiet_pct":25}' 200
get_json /api/v1/customization > library-after
test "$(jsonfilter -i library-after -e '@.objects[4].quiet_pct')" = 25
cmp library/customization.json library-after
echo 'LED behaviour persisted and matched HTTP readback.'
sleep 2
library_post 5 '{"schema":1,"kind":"rule","key":1,"enabled":true,"metric":0,"compare":0,"threshold":1200,"hysteresis":100,"duration":300,"wstart":0,"wend":0,"cooldown":1800,"action":4,"param":1}' 200
sleep 2
library_post 6 '{"schema":1,"kind":"profile","key":1,"name":"Work","values":"-,-,4,-,1,-,-,-,-,-,-,-,-,-"}' 200
sleep 2
library_post 7 '{"schema":1,"kind":"touch","key":0,"left":0,"centre":1,"right":2}' 200
get_json /api/v1/customization > library-after
test "$(jsonfilter -i library-after -e '@.revision')" = 8
cmp library/customization.json library-after
echo 'Rule, room profile and tap mappings persisted under the dashboard UID.'
