#!/bin/sh
# Native check for the V0.8 history stack. Run on the Router as root from the unpacked package:
#   sh checks/v080-history-router.sh ./router ./index.html
# Everything happens inside a fresh /tmp directory on copies with rewritten paths. Synthetic
# data only; the "drive" is a RAM directory with a stub smartctl. No production service, broker,
# configuration or drive is touched. The only listener is a loopback uhttpd, stopped on exit.
set -eu
src=$(cd "${1:?usage: $0 <router-source-directory>}" && pwd)
work=$(mktemp -d /tmp/cgdn1-v080-check.XXXXXX)
port=18089
http_pid=
cleanup() {
    [ -z "$http_pid" ] || kill "$http_pid" 2>/dev/null || :
    rm -rf "$work"
}
trap cleanup EXIT INT TERM
fail() { echo "FAIL: $1" >&2; exit 1; }
pass() { echo "ok - $1"; }

for script in "$src"/*.sh "$src"/cgdn1-dashboard.init; do sh -n "$script" || fail "syntax $script"; done
pass "shell syntax"

chmod 0755 "$work"
cache=$work/cache restored=$work/restored etc=$work/etc app=$work/router bin=$work/bin
mkdir "$app" "$cache" "$cache/history" "$restored" "$etc" "$bin" "$work/control" "$work/control/sessions" "$work/www" "$work/www/cgi-bin"
for module in "$src"/*.uc; do
    sed -e "s#/tmp/cgdn1-dashboard-control#$work/control#g" -e "s#/tmp/cgdn1-history-restore#$restored#g" \
        -e "s#/tmp/cgdn1-dashboard#$cache#g" -e "s#/etc/cgdn1-history#$etc#g" \
        -e "s#/etc/cgdn1-dashboard/auth.json#$work/auth.json#g" \
        -e "s#/etc/cgdn1-dashboard/history.json#$work/history.json#g" -e "s#/usr/share/cgdn1-dashboard#$work/app#g" \
        "$module" > "$app/${module##*/}"
done
chmod -R a+rX "$app"
feed_user=cgdn1-dashfeed web_user=cgdn1-dashboard
chown $feed_user:$web_user "$cache" "$cache/history"
chmod 2750 "$cache" "$cache/history"
chown $web_user:$web_user "$etc" "$work/control" "$work/control/sessions"
chmod 0755 "$etc"
chmod 0700 "$work/control" "$work/control/sessions"
chgrp $web_user "$restored"
chmod 2751 "$restored"

as() {
    user=$1
    shift
    # Match on an absent pidfile so a production process of the same account does not block the start.
    start-stop-daemon -S -q -p "$work/none.$$" -c "$user" -x /bin/sh -- -c 'umask 027; exec "$@"' sh "$@"
}

# --- Ingestion as the collector account ---------------------------------------------------------
now=$(date +%s)
base=$((now - now % 60 - 120))
message() { printf '{"topic":"%s","payload":"%s"}\n' "$1" "$(printf '%s' "$2" | sed 's/"/\\"/g')"; }
{
    message cgdn1/telemetry/summary "{\"v\":1,\"ts\":$base,\"temp\":21.5,\"rh\":48,\"co2\":900,\"pm25\":18,\"pm10\":25,\"pm1\":9,\"snoozed\":false,\"act\":\"None\",\"rsn\":\"None\",\"heap\":90000,\"sev\":\"OK\"}"
    message cgdn1/telemetry/summary "{\"v\":1,\"ts\":$((base + 60)),\"temp\":21.6,\"rh\":48,\"co2\":1100,\"pm25\":40,\"pm10\":55,\"pm1\":20,\"snoozed\":false,\"act\":\"None\",\"rsn\":\"None\",\"heap\":88000,\"sev\":\"HIGH\"}"
    message cgdn1/telemetry/history "{\"v\":1,\"ts\":$base,\"boot\":42,\"next\":3,\"night\":[1350,390],\"r\":[[1,1,2,1,0,30],[2,2,1,1,0,5]]}"
    message home/outdoor/weather "{\"v\":1,\"ts\":$base,\"src\":\"synthetic\",\"temp_c\":31.5,\"rh\":70,\"wmo\":3}"
    message home/outdoor/aqi "{\"v\":1,\"ts\":$base,\"src\":\"synthetic\",\"us_aqi\":151,\"pm25\":55,\"pm10\":90}"
} > "$work/messages"
chmod 0644 "$work/messages"
as $feed_user /bin/sh -c "ucode $app/collect.uc $cache < $work/messages" || fail "collector as $feed_user"
set -- "$cache"/history/day.*.json
[ -s "$1" ] || fail "no day file written"

cat > "$app/check.uc" <<'EOF'
import { query, load_cuts } from './history_store.uc';
const out = query([ARGV[0], ARGV[1]], time(), 90, 90, load_cuts(ARGV[2]));
const totals = { stored_days: out.stored_days, minutes: 0, pm10: 0, out_temp: 0, out_aqi: 0, events: length(out.events), dropped: out.dropped };
for (let row in out.rows) {
    totals.minutes += row[1];
    totals.pm10 += row[8] ? row[8][0] : 0;
    totals.out_temp += row[9]?.[0] ? row[9][0][0] : 0;
    totals.out_aqi += row[9]?.[4] ? row[9][4][0] : 0;
}
for (let e in out.events) totals[e[1]] = (totals[e[1]] || 0) + 1;
printf('%J\n', totals);
EOF
chmod 0644 "$app/check.uc"
view() { ucode "$app/check.uc" "$cache/history" "$restored" "$etc/deleted.json"; }
field() { view | jsonfilter -e "@.$1"; }
[ "$(field minutes)" = 2 ] || fail "indoor minutes: $(view)"
[ "$(field pm10)" = 2 ] || fail "PM10 not recorded: $(view)"
[ "$(field out_temp)" = 1 ] || fail "outdoor weather not recorded: $(view)"
[ "$(field out_aqi)" = 1 ] || fail "outdoor AQI not recorded: $(view)"
[ "$(field rule)" = 1 ] && [ "$(field profile)" = 1 ] || fail "device record feed: $(view)"
as $feed_user /bin/sh -c "ucode $app/collect.uc $cache < $work/messages" || fail "second collector run"
[ "$(field rule)" = 1 ] && [ "$(field minutes)" = 2 ] && [ "$(field out_aqi)" = 1 ] || fail "replay was counted twice: $(view)"
pass "ingestion of six indoor metrics, outdoor values and device records; replay ignored"

# --- Persistence policies with a RAM directory standing in for the drive ------------------------
mnt=$work/mnt
mkdir -p "$mnt/media"
disk=$mnt/media/cgdn1-history
cat > "$bin/smartctl" <<EOF
#!/bin/sh
echo query >> "$work/smartctl.log"
[ "\$(cat "$work/power")" = active ] && exit 0
exit 3
EOF
printf '#!/bin/sh\nexit 0\n' > "$bin/sync"
chmod 0755 "$bin/smartctl" "$bin/sync"
mounted() { echo "/dev/sda1 $mnt/media ext4 rw 0 0" > "$work/mounts"; }
configure() {
    printf '{"policy":"%s","mount_point":"%s","directory":"cgdn1-history","smart_type":"sat","retention_days":90,"daily_wake_approved":%s}' \
        "$1" "$mnt/media" "$2" > "$work/history.json"
}
archive() {
    PATH="$bin:$PATH" CGDN1_CONFIG="$work/history.json" CGDN1_LIVE="$cache/history" CGDN1_RESTORED="$restored" \
        CGDN1_MOUNTS="$work/mounts" CGDN1_MOUNT_PREFIX="$mnt" CGDN1_LIBRARY="$app" CGDN1_CUTS="$etc/deleted.json" \
        CGDN1_GROUP=$web_user sh "$src/history_archive.sh" "$1"
}
stored() { ls "$disk"/day.*.json >/dev/null 2>&1; }
reset_disk() { rm -rf "$disk" "$restored"/* "$restored"/.restored "$restored"/.flushed "$work/smartctl.log"; }

mounted
echo active > "$work/power"
configure ram true
archive --once || fail "ram policy exit"
archive --final || fail "ram policy final"
[ ! -e "$disk" ] && [ ! -e "$work/smartctl.log" ] || fail "ram policy touched the drive"
pass "ram policy never queries or writes the drive"

configure awake true
echo standby > "$work/power"
if archive --once; then fail "wrote to a sleeping drive"; fi
if archive --final; then fail "awake policy woke the drive"; fi
[ ! -e "$disk" ] || fail "sleeping drive modified"
echo active > "$work/power"
archive --once || fail "awake flush"
stored || fail "awake flush wrote nothing"
grep -q '"written": *[1-9]' "$restored/status.json" || fail "status after flush"
archive --once || fail "second flush"
grep -q '"written": *0' "$restored/status.json" || fail "unchanged day was rewritten"
pass "awake policy writes only a spinning drive and skips unchanged days"

reset_disk
echo standby > "$work/power"
configure daily false
if archive --final; then fail "unapproved wake performed"; fi
[ ! -e "$disk" ] || fail "unapproved wake modified the drive"
configure daily true
if archive --once; then fail "periodic path woke the drive"; fi
archive --final || fail "approved pre-reboot flush"
stored || fail "approved flush wrote nothing"
rm -f "$work/smartctl.log"
archive --final || fail "final with nothing unsaved"
[ ! -e "$work/smartctl.log" ] || fail "drive queried although nothing was unsaved"
pass "daily policy wakes only with approval, only before the restart and only with unsaved history"

reset_disk
: > "$work/mounts"
if archive --final; then fail "reported success with the drive missing"; fi
[ ! -e "$disk" ] || fail "wrote below an unmounted mount point"
pass "missing drive: nothing created"

mounted
echo active > "$work/power"
archive --once || fail "flush before restart"
# Interrupted writes and corrupt files leave the good copy in place.
printf '{"v":1,' > "$disk/day.19000.json.new"
printf '{"v":1,' > "$disk/day.$((now / 86400 - 3)).json"
# Simulated 04:00 restart: tmpfs history and restored copy are gone.
rm -rf "$cache"/history/* "$restored"/* "$restored"/.restored "$restored"/.flushed
[ "$(field stored_days)" = 0 ] || fail "history unexpectedly survived the simulated restart"
archive --once || fail "restore after restart"
[ "$(field minutes)" = 2 ] && [ "$(field rule)" = 1 ] || fail "restart recovery: $(view)"
grep -q '"mode": *"flush"' "$restored/status.json" || fail "status mode"
pass "restart recovery, corrupt file skipped, interrupted temporary file ignored"

# Retention: expired day files leave the drive.
sample=$(ls "$disk"/day.*.json | tail -n 1)
cp "$sample" "$disk/day.$((now / 86400 - 200)).json"
archive --once || fail "retention flush"
[ ! -e "$disk/day.$((now / 86400 - 200)).json" ] || fail "expired day kept"
pass "retention removes expired days"

# --- Scheduled reports as the collector account, with only the restored copy --------------------
as $feed_user /usr/bin/ucode "$app/history_report_run.uc" "$cache/history" "$restored" "$etc" || fail "report runner as $feed_user"
[ -s "$cache/history/reports.json" ] || fail "no reports file"
[ "$(jsonfilter -i "$cache/history/reports.json" -e '@.windows.mode')" = device ] || fail "report windows"
# The collector must be able to read the restored copy for reports to span the restart.
as $feed_user /bin/sh -c "cat $restored/day.*.json > /dev/null" 2>/dev/null ||
    as $feed_user /bin/sh -c "cat $restored/$(cd "$restored" && ls day.*.json | head -n 1) > /dev/null" ||
    fail "restored copy unreadable by $feed_user"
cat > "$app/overnight.uc" <<'EOF'
import { query } from './history_store.uc';
printf('%d\n', query([ARGV[0]], time(), 15, 90).stored_days);
EOF
chmod 0644 "$app/overnight.uc"
[ "$(as $feed_user /usr/bin/ucode "$app/overnight.uc" "$restored")" -ge 1 ] || fail "report account cannot query restored days"
pass "scheduled reports run unprivileged and include restored history"

# --- HTTP as the dashboard account --------------------------------------------------------------
printf '#!/bin/sh\nexec /usr/bin/ucode %s/http.uc\n' "$app" > "$work/www/cgi-bin/dashboard"
chmod 0755 "$work/www" "$work/www/cgi-bin" "$work/www/cgi-bin/dashboard"
printf '1\n' > "$work/control/enabled"
token=$(hexdump -vn16 -e '16/1 "%02x"' /dev/urandom)
printf '%s' "$token" > "$work/control/csrf"
chown $web_user:$web_user "$work/control/enabled" "$work/control/csrf"
printf 'v080-synthetic-pass-123\n' | CGDN1_AUTH_USER=admin CGDN1_AUTH_FILE="$work/auth.json" \
    CGDN1_SESSION_DIR="$work/control/sessions" CGDN1_AUTH_ITERATIONS=10000 ucode "$app/set_password.uc"
chown root:$web_user "$work/auth.json"
chmod 0640 "$work/auth.json"
if netstat -lnt | grep -q ":$port "; then fail "test port busy"; fi
start-stop-daemon -S -q -b -m -p "$work/uhttpd.pid" -c $web_user -x /usr/sbin/uhttpd -- \
    -f -c /dev/null -p "127.0.0.1:$port" -h "$work/www" -x /cgi-bin -y /=/cgi-bin/dashboard -S -D -R -n 4 -N 20 -t 4 -T 5
sleep 1
http_pid=$(cat "$work/uhttpd.pid")
origin="http://127.0.0.1:$port"
fixture_word=v080-synthetic-pass-123
login_body=$(printf '{"username":"admin","password":"%s"}' "$fixture_word")
{ printf 'POST /api/v1/auth/login HTTP/1.0\r\nHost: 127.0.0.1:%s\r\nOrigin: %s\r\nContent-Type: application/json\r\nContent-Length: %s\r\nConnection: close\r\n\r\n%s' \
    "$port" "$origin" "${#login_body}" "$login_body"; sleep 1; } | nc 127.0.0.1 "$port" > "$work/login-raw"
grep -q '^HTTP/1\.[01] 200' "$work/login-raw" || fail "login"
cookie=$(sed -n 's/^Set-Cookie: cgdn1_session=\([0-9a-f]\{64\}\).*/cgdn1_session=\1/p' "$work/login-raw" | tr -d '\r')
[ -n "$cookie" ] || fail "login cookie"
get() {
    printf 'GET %s HTTP/1.0\r\nHost: 127.0.0.1:%s\r\nCookie: %s\r\nConnection: close\r\n\r\n' "$1" "$port" "$cookie" |
        { cat; sleep 2; } | nc 127.0.0.1 "$port" > "$work/get-raw"
    grep -q '^HTTP/1\.[01] 200' "$work/get-raw" || return 1
    sed '1,/^\r$/d' "$work/get-raw"
}
# uclient-fetch posts with chunked encoding, which the guards reject; browsers send a length.
post() {
    printf 'POST %s HTTP/1.0\r\nHost: 127.0.0.1:%s\r\nOrigin: %s\r\nCookie: %s\r\nContent-Type: application/json\r\nContent-Length: %s\r\nConnection: close\r\n\r\n%s' \
        "$1" "$port" "$3" "$cookie" "${#2}" "$2" | { cat; sleep 2; } | nc 127.0.0.1 "$port" > "$work/response"
    sed '1,/^\r$/d' "$work/response"
    grep -q '^HTTP/1\.[01] 200' "$work/response"
}
# Production keeps the configuration where only the collector account can read it.
chown root:$feed_user "$work/history.json"
chmod 0640 "$work/history.json"
if as $web_user /bin/cat "$work/history.json" >/dev/null 2>&1; then fail "web account can read the configuration"; fi
get /api/v1/archive/0 > "$work/archive.json" || fail "archive route"
[ "$(jsonfilter -i "$work/archive.json" -e '@.v')" = 1 ] || fail "archive serialization"
[ "$(jsonfilter -i "$work/archive.json" -e '@.rows[0][8][0]')" -ge 1 ] || fail "PM10 missing from HTTP rows"
[ "$(jsonfilter -i "$work/archive.json" -e '@.disk.policy')" = daily ] || fail "policy not reported"
[ -n "$(jsonfilter -i "$work/archive.json" -e '@.report.tz_offset_min')" ] || fail "time zone offset"
get /api/v1/report-config > "$work/config.json" || fail "report-config route"
[ "$(jsonfilter -i "$work/config.json" -e '@.windows.source')" = default ] ||
    [ "$(jsonfilter -i "$work/config.json" -e '@.windows.source')" = device ] || fail "window source"
body="{\"csrf\":\"$token\",\"mode\":\"custom\",\"day\":[540,1080],\"night\":[0,360]}"
post /api/v1/report-config "$body" "$origin" > "$work/config.json" || fail "save windows"
[ "$(jsonfilter -i "$work/config.json" -e '@.windows.source')" = custom ] || fail "windows not applied"
if post /api/v1/report-config "$body" "http://192.0.2.9" >/dev/null 2>&1; then fail "foreign origin accepted"; fi
bad="{\"csrf\":\"00000000000000000000000000000000\",\"category\":\"indoor\",\"confirm\":\"indoor\"}"
if post /api/v1/archive-delete "$bad" "$origin" >/dev/null 2>&1; then fail "wrong token accepted"; fi
sleep 1
post /api/v1/archive-delete "{\"csrf\":\"$token\",\"category\":\"outdoor\",\"confirm\":\"outdoor\"}" "$origin" >/dev/null || fail "delete"
get /api/v1/archive/0 > "$work/archive.json" || fail "archive after delete"
[ "$(field out_temp)" = 0 ] && [ "$(field minutes)" = 2 ] || fail "category deletion: $(view)"
as $feed_user /usr/bin/ucode "$app/history_report_run.uc" "$cache/history" "$restored" "$etc" || fail "scrub as collector"
archive --once || fail "flush after delete"
if grep -l '"wlast"' "$disk"/day.*.json | xargs grep -Eq '\[ *\[ *1, *315, *315, *315' 2>/dev/null; then
    fail "deleted outdoor values remain on the drive"
fi
pass "HTTP serialization, guarded window change and category deletion"

# --- 90-day performance and bounds ----------------------------------------------------------------
cat > "$app/generate.uc" <<'EOF'
import { save_day } from './history_store.uc';
const dir = ARGV[0], today = int(time() / 86400);
const co2 = [30, 4200, 14000, 270000, 30, 20, 10, 2], pm = [30, 40, 600, 5400, 20, 10, 5, 1], plain = [30, 200, 300, 7500];
const out = [[2, 250, 350, 600], [2, 400, 900, 1300], [2, 100, 900, 1100], [2, 200, 1200, 1500], [2, 500, 1900, 2600]];
for (let back = 0; back < 90; back++) {
    const day = today - back, rows = [], events = [];
    for (let i = 0; i < 48; i++)
        push(rows, [day * 86400 + i * 1800, 30, co2, pm, plain, plain, 88000, plain, plain, out]);
    for (let i = 0; i < 60; i++) push(events, [day * 86400 + i * 600, 'rule', [i % 8, 1, 2, back * 100 + i, 7]]);
    if (!save_day(dir, { v: 1, day, last: day * 86400 + 86340, wlast: 0, alast: 0, dropped: 0, rows, events })) exit(1);
}
EOF
cat > "$app/bench.uc" <<'EOF'
import { query } from './history_store.uc';
import { readfile } from 'fs';
const start = clock(true);
const out = query([ARGV[0], ARGV[1]], time(), 90, 90);
const body = sprintf('%J', out);
const end = clock(true);
const peak = match(readfile('/proc/self/status'), /VmHWM:[ \t]*([0-9]+)/);
printf('rows=%d events=%d bytes=%d ms=%d peak_rss_kb=%s\n', length(out.rows), length(out.events), length(body),
       (end[0] - start[0]) * 1000 + (end[1] - start[1]) / 1000000, peak ? peak[1] : '?');
EOF
chmod 0644 "$app/generate.uc" "$app/bench.uc"
rm -rf "$cache"/history/* "$restored"/* "$etc/deleted.json"
as $feed_user /usr/bin/ucode "$app/generate.uc" "$cache/history" || fail "generate 90 days"
echo "storage: $(du -sk "$cache/history" | cut -f1) KiB in tmpfs for 90 days"
echo "query, live only:      $(ucode "$app/bench.uc" "$cache/history" "$restored")"
cp "$cache"/history/day.*.json "$restored"/
chmod 0644 "$restored"/day.*.json
echo "query, live+restored:  $(ucode "$app/bench.uc" "$cache/history" "$restored")"
# Signed-in GET. The request is held open on a FIFO so nc ends when the server closes,
# which keeps the elapsed time meaningful.
archive_get() {
    fifo=$work/request.$1
    rm -f "$fifo"; mkfifo "$fifo"
    nc 127.0.0.1 "$port" < "$fifo" > "$2" &
    client=$!
    exec 3> "$fifo"
    printf 'GET /api/v1/archive/%s HTTP/1.0\r\nHost: 127.0.0.1:%s\r\nCookie: %s\r\nConnection: close\r\n\r\n' "$1" "$port" "$cookie" >&3
    wait "$client"; status=$?
    exec 3>&-
    return $status
}
# Every page must finish inside the 4 s script limit, including the worst case of two copies
# that differ and therefore must be merged.
for variant in identical differing; do
    if [ $variant = differing ]; then
        for f in "$restored"/day.*.json; do sed -i 's/"dropped": 0/"dropped": 1/' "$f"; done
    fi
    page=0 total=0
    while [ $page -lt 6 ]; do
        started=$(cut -d' ' -f1 /proc/uptime)
        archive_get "$page" "$work/archive.raw" || fail "page $page ($variant) exceeded the HTTP limit"
        elapsed=$(awk -v a="$started" -v b="$(cut -d' ' -f1 /proc/uptime)" 'BEGIN { printf "%.2f", b - a }')
        grep -q '^HTTP/1\.[01] 200' "$work/archive.raw" || fail "page $page ($variant) status"
        sed '1,/^\r$/d' "$work/archive.raw" > "$work/archive.json"
        [ -n "$(jsonfilter -i "$work/archive.json" -e '@.rows[700][0]')" ] || fail "page $page truncated"
        echo "http page $page ($variant): ${elapsed}s, $(wc -c < "$work/archive.json") bytes"
        page=$((page + 1))
    done
done
pids=
for i in 0 1 2 3; do
    { archive_get "$i" "$work/parallel.$i" && grep -q '^HTTP/1\.[01] 200' "$work/parallel.$i"; } &
    pids="$pids $!"
done
ok=0
for pid in $pids; do if wait "$pid"; then ok=$((ok + 1)); fi; done
[ $ok = 4 ] || fail "concurrent page requests: $ok/4"
echo "four concurrent page requests completed: $ok/4"
/usr/bin/time -f 'report run: %es wall, %MkB peak' ucode "$app/history_report_run.uc" "$cache/history" "$restored" "$etc" || fail "report run"
echo "reports file: $(wc -c < "$cache/history/reports.json") bytes"
/usr/bin/time -f 'collector pass: %es wall, %MkB peak' ucode "$app/collect.uc" "$cache" < "$work/messages" || fail "collector pass"
PATH="$bin:$PATH"
mounted
echo active > "$work/power"
configure awake false
rm -rf "$disk" "$restored"/.restored "$restored"/.flushed
t0=$(date +%s)
archive --once || fail "90-day flush"
echo "90-day flush: $(($(date +%s) - t0))s, $(du -sk "$disk" | cut -f1) KiB"
echo "PASS: V0.8 history native checks"
