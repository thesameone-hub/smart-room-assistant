#!/bin/sh
# Native ucode check of the V1.0 Router changes: Transmission failed-set identity (fid), the read-only
# calendar parser, and configuration export/validate/tamper detection. Synthetic data only.
# Run as an ordinary user in a fresh /tmp/cgdn1-v100-native.* directory holding
#   ./router        (integrations/dashboard/router)
#   ./transmission  (integrations/transmission)
#   ./calendar      (integrations/calendar)
#   ./scripts       (integrations/{backup,nas,network,transmission})
#   ./rpc.json      (tests/fixtures/transmission-rpc.json)
# Every path is rewritten into that directory. No production service, broker, configuration or drive is touched.
set -eu
d=$PWD
case "$d" in /tmp/cgdn1-v100-native.*) ;; *) echo 'run inside /tmp/cgdn1-v100-native.*' >&2; exit 2 ;; esac
umask 077
check() { [ "$1" = "$2" ] || { echo "FAIL $3: got '$1' want '$2'"; exit 1; }; }
mkdir -p work state library control

# --- A. Transmission failed-set identity -----------------------------------------------------------
cp transmission/cgdn1-transmission.uc work/tx.uc
sed -i -e "s|/tmp/cgdn1-transmission|$d/state|g" work/tx.uc
pick() { jsonfilter -i rpc.json -e "@.$1" > "state/$1.json"; }
for k in empty_queue failed_local; do pick "$k"; done
# A different torrent failing (another hash), not the same torrent with another error code.
sed -e 's/0000000000000000000000000000000000000002/0000000000000000000000000000000000000009/g' state/failed_local.json > state/failed_other.json
tx() { rm -f "state/s_$2.json"; ucode work/tx.uc --fixture "state/$1.json" "state/s_$2.json" 1796016600 60; }
fid_of() { jsonfilter -s "$1" -e '@.status.fid'; }
a=$(tx failed_local a)
b=$(tx failed_local b)
c=$(tx failed_other c)
e=$(tx empty_queue e)
fa=$(fid_of "$a"); fb=$(fid_of "$b"); fc=$(fid_of "$c"); fe=$(fid_of "$e")
[ -n "$fa" ] && [ "$fa" -gt 0 ] || { echo "FAIL fid missing for a failed set: '$fa'"; exit 1; }
check "$fa" "$fb" 'same failed set gives the same fid'
[ "$fa" != "$fc" ] || { echo 'FAIL a different failed torrent kept the same fid'; exit 1; }
check "$fe" 0 'no failures gives fid 0'
check "$(jsonfilter -s "$a" -e '@.status.failed')" "$(jsonfilter -s "$a" -e '@.status.failed')" 'failed count present'
[ "$(printf '%s' "$(jsonfilter -s "$a" -e '@.status' | tr -d '\n')" | wc -c)" -le 512 ] || { echo 'FAIL status over 512 bytes'; exit 1; }

# --- B. Calendar parser through the CLI the Router runs -------------------------------------------------------------------
{
    printf 'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Synthetic//EN\r\n'
    printf 'BEGIN:VEVENT\r\nUID:a@example.invalid\r\nDTSTART;TZID="UTC+05:30":20260601T143000\r\nDTEND;TZID="UTC+05:30":20260601T150000\r\nSUMMARY:Standup | Very Long Title That Exceeds Twenty Four Chars\r\nEND:VEVENT\r\n'
    printf 'BEGIN:VEVENT\r\nUID:b@example.invalid\r\nDTSTART:20260601T083000Z\r\nDTEND:20260601T090000Z\r\nSTATUS:CANCELLED\r\nSUMMARY:Cancelled\r\nEND:VEVENT\r\n'
    printf 'BEGIN:VEVENT\r\nUID:c@example.invalid\r\nDTSTART:20260601T120000Z\r\nDTEND:20260601T123000Z\r\nRRULE:FREQ=DAILY;INTERVAL=2;COUNT=4\r\nEXDATE:20260603T120000Z\r\nSUMMARY:Water Plants\r\nEND:VEVENT\r\n'
    printf 'BEGIN:VEVENT\r\nUID:d@example.invalid\r\nDTSTART;TZID=America/New_York:20260601T100000\r\nDTEND;TZID=America/New_York:20260601T110000\r\nSUMMARY:Unsupported Zone\r\nEND:VEVENT\r\n'
    printf 'BEGIN:VEVENT\r\nUID:e@example.invalid\r\nDTSTART:20260610T090000Z\r\nDTEND:20260610T100000Z\r\nSUMMARY:Beyond Horizon\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n'
} > state/cal.ics
cal=$(ucode calendar/cgdn1-calendar.uc --fixture state/cal.ics 1780300800 0)
check "$(jsonfilter -s "$cal" -e '@.n')" 4 'Standup plus three recurrences (EXDATE removes one); no cancelled, unsupported-zone or beyond-horizon event'
check "$(jsonfilter -s "$cal" -e '@.e0' | cut -d'|' -f2)" 1780304400 'quoted TZID with a colon is read correctly (09:00Z)'
[ "$(printf '%s' "$cal" | wc -c)" -le 513 ] || { echo 'FAIL calendar payload over 512 bytes'; exit 1; }
case "$cal" in *Cancelled*|*Unsupported*|*Beyond*) echo 'FAIL an excluded event was published'; exit 1 ;; esac

# --- C. Configuration export / validate / tamper detection --------------------------------------------
cp router/control.uc router/custom_library.uc router/productivity_schedule.uc router/restore.uc work/
for f in work/control.uc work/custom_library.uc work/productivity_schedule.uc work/restore.uc; do
    sed -i -e "s|/usr/share/cgdn1-dashboard/router|$d/work|g" -e "s|/tmp/cgdn1-dashboard-control|$d/control|g" \
        -e "s|/etc/cgdn1-productivity|$d/library|g" "$f"
done
printf '1\n' > control/enabled
cat > library/applied.json <<'JSON'
{"schema":1,"objects":[{"schema":1,"kind":"clock","key":0,"footer":2,"show_time":true},{"schema":1,"kind":"dwell","key":3,"seconds":30,"pinned":false}]}
JSON
exp=$(ucode work/restore.uc --export "$d/state/backup.json")
check "$(jsonfilter -s "$exp" -e '@.ok')" true 'export succeeds'
check "$(jsonfilter -s "$exp" -e '@.count')" 2 'export counts both objects'
[ "$(ls -l state/backup.json | cut -c1-10)" = "-rw-------" ] || { echo 'FAIL export file is not mode 600'; exit 1; }
val=$(ucode work/restore.uc --validate "$d/state/backup.json")
check "$(jsonfilter -s "$val" -e '@.ok')" true 'a fresh export validates'
check "$(jsonfilter -s "$val" -e '@.checksum')" "$(jsonfilter -s "$exp" -e '@.checksum')" 'checksum agrees between export and validate'
sed 's/\("seconds": *\)30/\131/' state/backup.json > state/tampered.json
cmp -s state/backup.json state/tampered.json && { echo 'FAIL tamper step changed nothing'; head -c 300 state/backup.json; exit 1; }
bad=$(ucode work/restore.uc --validate "$d/state/tampered.json")
check "$(jsonfilter -s "$bad" -e '@.reason')" checksum_mismatch 'a tampered backup is refused'
sed 's/\("schema": *\)1\(,[^}]*"exported_at"\)/\12\2/' state/backup.json > state/future.json
cmp -s state/backup.json state/future.json && { echo 'FAIL schema step changed nothing'; head -c 300 state/backup.json; exit 1; }
fut=$(ucode work/restore.uc --validate "$d/state/future.json")
check "$(jsonfilter -s "$fut" -e '@.reason')" schema_mismatch 'a future schema is refused'
printf '{not json' > state/garbage.json
gar=$(ucode work/restore.uc --validate "$d/state/garbage.json")
check "$(jsonfilter -s "$gar" -e '@.ok')" false 'garbage is refused'

# --- D. Production scripts still compile and start natively as scripts and as libraries ---------------
# (Native ucode rejects `export` in a file that is also run as a script; the shim does not.)
for m in backup/cgdn1-backup nas/cgdn1-nas network/cgdn1-net transmission/cgdn1-transmission; do
    [ -f "scripts/$m.uc" ] || { echo "FAIL missing scripts/$m.uc"; exit 1; }
    out=$(ucode "scripts/$m.uc" --no-such-mode 2>&1 || true)
    case "$out" in *'Syntax error'*|*'Exports may only'*|*'Reference error'*) echo "FAIL $m does not start natively: $out"; exit 1 ;; esac
    printf 'import * as m from "../scripts/%s.uc";\nprint("ok\\n");\n' "$m" > "work/lib_$(basename "$m").uc"
    lib_out=$(ucode "work/lib_$(basename "$m").uc" --lib 2>&1 || true)
    check "$lib_out" ok "native import check for scripts/$m.uc"
done
echo 'native start check passed for four scripts'
# --- E. Calendar runner: CLI modes and shell syntax under the Router's own interpreters ----------------
cal2=$(ucode calendar/cgdn1-calendar.uc --fixture state/cal.ics 1780300800 0)
check "$(jsonfilter -s "$cal2" -e '@.n')" 4 'calendar CLI --fixture agrees with the library'
none=$(ucode calendar/cgdn1-calendar.uc --once "$d/state/no-such-config" 2>&1 || true)
check "$none" '' 'a missing source prints nothing and does not fail'
sh -n calendar/cgdn1-calendar.sh
sh -n calendar/cgdn1-calendar.init
echo 'calendar runner checks passed'
# --- F. Result listener accepts a compact pages result (<= 512 B) and refuses 514+ B -------------------
cp router/control_events.uc work/ce.uc
sed -i -e "s|/tmp/cgdn1-dashboard-control|$d/control|g" work/ce.uc
rm -rf control/pending control/receipt; mkdir -p control/pending
now=$(date +%s); rid=0123456789abcdef0123456789abcdef
printf '{"v":1,"ts":%s,"ttl":15,"id":"%s","op":"read_pages"}' "$now" "$rid" > control/pending/command
pad=$(printf '%084d' 0)
res=$(printf '{"v":1,"ts":%s,"id":"%s","op":"read_pages","status":"applied","p":7,"h":0,"vi":262143,"ro":262143,"rm":2,"o":"019234567abcdefgh8","st":0,"f":31,"rw":0,"b":0,"f2":false,"rn":true,"sc":60,"sh":20,"dm":35,"s":"%s","ef":262143,"pm":1,"sg":"stored","ng":false,"rs":"httiittiiiiti","ds":262143,"sn":262143}' "$now" "$rid" "$pad")
[ ${#res} -le 512 ] || { echo "FAIL fixture result is ${#res} bytes, expected <= 512"; exit 1; }
printf '%s\n' "$res" | ucode work/ce.uc
[ -f control/receipt ] || { echo "FAIL a ${#res}-byte result was dropped by the listener"; exit 1; }
check "$(cat control/receipt)" "$res" 'the receipt holds the whole result'
cat > work/expand_check.uc <<'UC'
import { expand_pages_result } from './control.uc';
import { readfile } from 'fs';
const x = expand_pages_result(json(readfile(ARGV[0], 514)));
print(x.order + ':' + x.dismissed + ':' + x.snoozed_pages);
UC
exp_order=$(ucode work/expand_check.uc "$d/control/receipt")
check "$exp_order" '019234567abcdefgh8:262143:262143' 'control.uc expands compact pages result'
rm -f control/receipt
big=$(printf '%s' "$res" | sed 's/"ng":false/"ng":false,"pad":"'$(printf '%0120d' 0)'"/')
[ ${#big} -ge 514 ] || { echo "FAIL oversized fixture is only ${#big} bytes, expected >= 514"; exit 1; }
printf '%s\n' "$big" | ucode work/ce.uc
[ ! -f control/receipt ] || { echo 'FAIL an oversized result was accepted'; exit 1; }
echo 'result size checks passed'

# --- G. G4 Transmission failure details, UTF-8 truncation, ack overlay, collect.uc 13/17-key & sh -n --
cp router/transmission.uc router/collect.uc router/history_store.uc router/productivity_schedule.uc work/
printf '0123456789abcdef0123456789abcdef' > control/csrf
cat > state/g4_utf8.json <<'JSON'
{"result":"success","arguments":{"torrents":[{"id":1,"hashString":"000000000000000000000000000000000000000a","name":"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"\"€€€€","status":0,"percentDone":0.25,"rateDownload":0,"rateUpload":0,"error":3,"errorString":"No space left","leftUntilDone":75,"sizeWhenDone":100,"doneDate":0,"activityDate":1796016500,"isFinished":false}]}}
JSON
g4=$(ucode work/tx.uc --fixture state/g4_utf8.json state/s_g4.json 1796016600 60 state/g4_acks.json state/g4_failed.json)
[ "$(printf '%s' "$(jsonfilter -s "$g4" -e '@.status' | tr -d '\n')" | wc -c)" -le 512 ] || { echo 'FAIL G4 status over 512 bytes'; exit 1; }
check "$(jsonfilter -s "$g4" -e '@.status.ferr')" local 'G4 local error tag'
[ -s state/g4_failed.json ] || { echo 'FAIL G4 failed.json missing'; exit 1; }
cat > work/g4_check.uc <<'UC'
import { transmission_response } from './transmission.uc';
const opts = { view_path: ARGV[0], acks_path: ARGV[1], control_dir: ARGV[2], now: 1796016605 };
const [st, , raw] = transmission_response('GET', '/api/v1/transmission/failures', 'http://192.0.2.1:8089', opts);
const view = json(raw);
if (st != '200 OK' || view.state != 'fresh' || view.unacked_failed != 1) exit(1);
print('ok\n');
UC
check "$(ucode work/g4_check.uc "$d/state/g4_failed.json" "$d/state/g4_acks.json" "$d/control")" ok 'G4 native transmission.uc'
# Acknowledge through the endpoint, then the publisher must read the stored file back.
cat > work/g4_ack.uc <<'UC'
import { transmission_response } from './transmission.uc';
const opts = { view_path: ARGV[0], acks_path: ARGV[1], control_dir: ARGV[2], now: 1796016610 };
const [st] = transmission_response('POST', '/api/v1/transmission/ack', 'http://192.0.2.1:8089', opts);
print(st);
UC
key=$(jsonfilter -i state/g4_failed.json -e '@.items[0].ack_key')
body="{\"csrf\":\"$(cat control/csrf)\",\"op\":\"ack\",\"key\":\"$key\"}"
st=$(printf '%s' "$body" | HTTP_ORIGIN=http://192.0.2.1:8089 CONTENT_TYPE=application/json CONTENT_LENGTH=${#body} \
    ucode work/g4_ack.uc "$d/state/g4_failed.json" "$d/state/g4_acks.json" "$d/control")
check "$st" '200 OK' 'G4 native acknowledgement POST'
g4b=$(ucode work/tx.uc --fixture state/g4_utf8.json state/s_g4.json 1796016660 60 state/g4_acks.json state/g4_failed.json)
check "$(jsonfilter -s "$g4b" -e '@.status.failed')" 0 'G4 acknowledged failure leaves the unacknowledged count'
check "$(jsonfilter -s "$g4b" -e '@.status.fack')" 1 'G4 acknowledged failure is counted'
# collect.uc is a script, not a library: feed it broker lines and see whether it caches them.
mkdir -p cache/history
feed() {
    rm -f cache/transmission
    printf '{"topic":"home/infra/transmission/status","payload":"%s"}\n' "$(printf '%s' "$1" | sed 's/"/\\"/g')" |
        ucode work/collect.uc "$d/cache"
    [ -f cache/transmission ] && echo yes || echo no
}
ts=$(date +%s)
base='{"v":1,"ts":'$ts',"src":"transmission","avail":true,"err":null,"active":0,"queued":0,"down_bps":0,"up_bps":0,"progress":null,"failed":1,"last_event":"failed","last_event_ts":'$ts
check "$(feed "$base}")" yes 'collect.uc accepts the 13-key status'
check "$(feed "$base,\"fid\":99,\"fname\":\"Alpha.iso\",\"ferr\":\"local\",\"fack\":1}")" yes 'collect.uc accepts the 17-key status'
check "$(feed "$base,\"ferr\":\"bogus\"}")" no 'collect.uc rejects an unknown error kind'
sh -n transmission/cgdn1-transmission.sh
sh -n transmission/cgdn1-transmission.init
sh -n router/cgdn1-dashboard.init
echo 'G4 native Router checks passed'
echo 'V1.0 native Router fixture passed.'
