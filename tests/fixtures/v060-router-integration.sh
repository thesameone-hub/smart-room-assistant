#!/bin/sh
# Run as root in a fresh /tmp/cgdn1-v060-preflight.* directory containing
# the packaged router files. Requires the two dashboard service users.
set -eu
d=$PWD
case "$d" in /tmp/cgdn1-v060-preflight.*) ;; *) exit 2 ;; esac
umask 077
chmod 711 "$d"
chmod 644 ./*.uc
cp /bin/busybox "$d/sh"
chmod 755 "$d/sh"
mkdir -m 700 private
chown cgdn1-dashboard:cgdn1-dashboard private
mkdir private/mqtt
printf '1\n' > private/enabled
touch private/mqtt/mosquitto_pub
chown -R cgdn1-dashboard:cgdn1-dashboard private
chmod 600 private/enabled private/mqtt/mosquitto_pub
chmod 700 private/mqtt
start-stop-daemon -S -c cgdn1-dashfeed -x "$d/sh" -- -c "test ! -r '$d/private/enabled' && test ! -x '$d/private'"
start-stop-daemon -S -c cgdn1-dashboard -x "$d/sh" -- -c "test -r '$d/private/enabled'"
mkdir -m 2750 cache
chown cgdn1-dashfeed:cgdn1-dashboard cache
mkdir control
# Exercise the real init decisions with mocked network/procd only.
mkdir -m 0750 fixture-config
printf 'fixture-cert\n' > fixture-config/tls.crt
printf 'fixture-key\n' > fixture-config/tls.key
chown root:cgdn1-dashboard fixture-config
chmod 0640 fixture-config/tls.crt fixture-config/tls.key
sed -e "s|/etc/cgdn1-dashboard/auth.json|$d/fixture-config/auth.json|g" -e "s|/tmp/cgdn1-dashboard-control|$d/control|g" auth.uc > auth.uc.tmp
mv auth.uc.tmp auth.uc
chmod 644 auth.uc
mkdir -p control/sessions
chown cgdn1-dashboard:cgdn1-dashboard control control/sessions
chmod 0700 control control/sessions
printf 'v060-synthetic-pass-123\n' | CGDN1_AUTH_USER=admin CGDN1_AUTH_FILE="$d/fixture-config/auth.json" \
    CGDN1_SESSION_DIR="$d/control/sessions" CGDN1_AUTH_ITERATIONS=10000 ucode "$d/set_password.uc"
chown root:cgdn1-dashboard fixture-config/auth.json
chmod 0640 fixture-config/auth.json
sed -e "s|/tmp/cgdn1-dashboard-control|$d/control|g" -e "s|/tmp/cgdn1-dashboard|$d/cache|g" -e "s|/etc/cgdn1-productivity|$d/private|g" \
    -e "s|/etc/cgdn1-dashboard-control|$d/fixture-control|g" -e "s|/etc/cgdn1-history|$d/history-config|g" \
    -e "s|/etc/cgdn1-dashboard/|$d/fixture-config/|g" -e "s|/etc/cgdn1-dashboard|$d/fixture-config|g" -e "s|/tmp/cgdn1-history-restore|$d/history-restore|g" cgdn1-dashboard.init > init-fixture
cat >> init-fixture <<'INIT'
ubus() { echo '{"up":true,"l3_device":"br-lan","ipv4-address":[{"address":"192.0.2.1","mask":24}]}'; }
procd_open_instance() { instance=$1; }
procd_set_param() { if [ "$1" = env ]; then printf '%s %s\n' "$instance" "$2"; fi; }
procd_close_instance() { :; }
start_service
INIT
sh init-fixture | grep -qx 'feed CGDN1_PRODUCTIVITY_ENABLED=0'
printf 'fixture' > private/mqtt/mosquitto_pub
sh init-fixture | grep -qx 'feed CGDN1_PRODUCTIVITY_ENABLED=1'
printf '0\n' > private/enabled
sh init-fixture | grep -qx 'feed CGDN1_PRODUCTIVITY_ENABLED=0'
printf '1\n' > private/enabled
sh init-fixture | grep -qx 'feed CGDN1_PRODUCTIVITY_ENABLED=1'

broker_port=$((42300 + $$ % 700))
printf 'listener %s 127.0.0.1\nallow_anonymous true\npersistence false\nmessage_size_limit 512\nuser root\n' "$broker_port" > broker.conf
mosquitto -c broker.conf > broker.log 2>&1 &
broker=$!
trap 'kill "$broker" ${collector:-} 2>/dev/null || :; wait 2>/dev/null || :; case "$d" in /tmp/cgdn1-v060-preflight.*) rm -rf -- "$d";; esac' EXIT
sed -e "s|/etc/cgdn1-dashboard|$d/fixture-config|" -e "s|/usr/share/cgdn1-dashboard/router|$d|" -e "s|/tmp/cgdn1-dashboard|$d/cache|" -e "s|-h 127.0.0.1|-h 127.0.0.1 -p $broker_port|" -e "s|/etc/cgdn1-history|$d/history-config|g" -e "s|/tmp/cgdn1-history-restore|$d/history-restore|g" collector.sh > feed-fixture
chmod 755 feed-fixture
# Native HTTP CGI under the real dashboard UID, with the isolated cache.
sed -e "s|/tmp/cgdn1-dashboard'|$d/cache'|" -e "s|/etc/cgdn1-productivity|$d/private|g" -e "s|/tmp/cgdn1-dashboard-control|$d/control|g" http.uc > isolated_http.uc
chmod 644 isolated_http.uc
cat > send-fixture.uc <<'UC'
const ts=time()-4;
print(sprintf('%J\n',{v:1,ts,rev:1,phase:0,cycle:1,sessions:[[1,4,60,'Fixture'],[0,0,0,''],[0,0,0,''],[0,0,0,''],[0,0,0,'']],policy:[7,7,7,7,15,15,15]}));
print(sprintf('%J\n',{v:1,ts,rev:1,events:[['d1-1704068400',ts+5,0,3]]}));
UC
ucode send-fixture.uc > packets
pub() {
    sleep 1
    mosquitto_pub -h 127.0.0.1 -p "$broker_port" -t cgdn1/status -m '{"v":1,"ts":null,"fw":"0.6.0","state":"online"}'
    mosquitto_pub -h 127.0.0.1 -p "$broker_port" -t cgdn1/productivity/sessions -m "$(sed -n '1p' packets)"
    mosquitto_pub -h 127.0.0.1 -p "$broker_port" -t cgdn1/productivity/events -m "$(sed -n '2p' packets)"
    sleep 1
}
CGDN1_PRODUCTIVITY_ENABLED=0 timeout 4 start-stop-daemon -S -c cgdn1-dashfeed -x "$d/sh" -- "$d/feed-fixture" &
collector=$!
pub
test -s cache/status
test ! -e cache/productivity_sessions
wait "$collector" || :
CGDN1_PRODUCTIVITY_ENABLED=1 timeout 8 start-stop-daemon -S -c cgdn1-dashfeed -x "$d/sh" -- "$d/feed-fixture" &
collector=$!
pub
test -s cache/productivity_sessions
test -s cache/productivity_events
export SERVER_ADDR=192.0.2.1 REMOTE_ADDR=192.0.2.2 SERVER_PORT=8089 HTTP_HOST=192.0.2.1:8089 HTTPS=on
mkdir -m 755 http-bin
cp "$d/sh" http-bin/sh
chmod 755 http-bin/sh
fixture_word=v060-synthetic-pass-123
login_body=$(printf '{"username":"admin","password":"%s"}' "$fixture_word")
# The pipe is created as the dashboard user: ucode cannot reopen a pipe that root owns.
cookie=$(REQUEST_METHOD=POST PATH_INFO=/api/v1/auth/login HTTP_ORIGIN=https://192.0.2.1:8089 \
    CONTENT_TYPE=application/json CONTENT_LENGTH=${#login_body} \
    start-stop-daemon -S -c cgdn1-dashboard -x "$d/http-bin/sh" -- -c "printf '%s' '$login_body' | ucode '$d/isolated_http.uc'" |
    sed -n 's/^Set-Cookie: cgdn1_session=\([0-9a-f]\{64\}\).*/cgdn1_session=\1/p')
[ -n "$cookie" ] || { echo 'FAIL v060 login cookie missing'; exit 1; }
export REQUEST_METHOD=GET PATH_INFO=/api/v1/productivity/state HTTP_COOKIE="$cookie"
query() {
    printf '%s\n' "$1" > private/enabled
    start-stop-daemon -S -c cgdn1-dashboard -x "$d/http-bin/sh" -- -c "ucode '$d/isolated_http.uc'" > response
}
check_empty() {
    ucode -e 'import {readfile} from "fs";const x=json(split(readfile("response"),"\r\n\r\n")[1]);assert(x.sessions==null && x.events==null);'
}
query 0
check_empty
query 1
ucode -e 'import {readfile} from "fs";const x=json(split(readfile("response"),"\r\n\r\n")[1]);const packet=json(split(readfile("packets"),"\n")[0]);assert(x.sessions.ts==packet.ts && x.events.ts==packet.ts && x.ts>packet.ts);print(sprintf("%J\n",x));'
ucode -e 'import {readfile,writefile} from "fs";for(let n in ["sessions","events"]){let p="cache/productivity_"+n;let x=json(readfile(p));x.ts=n=="sessions"?time()-45:null;writefile(p,sprintf("%J",x));}'
query 1
check_empty
wait "$collector" || :
sh init-fixture >/dev/null
test ! -e cache/productivity_sessions
test ! -e cache/productivity_events
echo 'Native service UID, init, MQTT, cache, HTTP timestamps and stale/missing checks passed.'




