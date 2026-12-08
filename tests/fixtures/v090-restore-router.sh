#!/bin/sh
# Native ucode check of configuration restoration with a fake device.
# Run in an empty private directory holding the router sources under ./router.
set -eu
d=$PWD
case "$d" in /tmp/cgdn1-v090-*) ;; *) echo 'run inside /tmp/cgdn1-v090-*' >&2; exit 2 ;; esac
umask 077
mkdir -p control library work
cp router/control.uc router/custom_library.uc router/productivity_schedule.uc router/restore.uc work/
for file in work/*.uc; do
    sed -i -e "s|/usr/share/cgdn1-dashboard/router|$d/work|g" -e "s|/tmp/cgdn1-dashboard-control|$d/control|g" \
        -e "s|/etc/cgdn1-productivity|$d/library|g" "$file"
done
printf '1\n' > control/enabled

# Fake device: keeps a revision and answers with the contract's receipt fields.
cat > work/control.sh <<FAKE
set -eu
cmd=$d/control/pending/command
get() { jsonfilter -i "\$cmd" -e "@.\$1"; }
revision=\$(cat $d/revision)
status=applied
reason=
if [ "\$(get op)" = custom_set ]; then
    if [ -f $d/drop ] && [ "\$(get kind)" = dwell ]; then exit 0; fi
    if [ "\$(get revision)" != "\$revision" ] || [ "\$(get boot)" != 77 ] || [ -f $d/refuse ]; then
        status=blocked; reason=conflict
    elif [ -f $d/unsupported ] && [ "\$(get kind)" = dwell ]; then
        status=blocked; reason=invalid
    else
        revision=\$((revision + 1))
        echo \$revision > $d/revision
        echo "\$(get kind)/\$(get key)" >> $d/writes
    fi
fi
printf '{"v":1,"ts":%s,"id":"%s","op":"%s","status":"%s","reason":"%s","boot":77,"revision":%s}' \
    "\$(date +%s)" "\$1" "\$(get op)" "\$status" "\$reason" "\$revision" > $d/control/receipt
FAKE

cat > library/applied.json <<'JSON'
{"schema":1,"objects":[{"schema":1,"kind":"clock","key":0,"footer":2,"show_time":true},{"schema":1,"kind":"dwell","key":3,"seconds":30,"pinned":false},{"schema":1,"kind":"palette","key":1,"rgb":255,"enabled":true},{"schema":1,"kind":"bogus","key":0}]}
JSON
run() { rm -f writes; ucode work/restore.uc; }
check() { [ "$1" = "$2" ] || { echo "FAIL $3: got '$1' want '$2'"; exit 1; }; }

echo 0 > revision
check "$(run)" restored 'fresh device is restored'
check "$(tr '\n' ' ' < writes)" 'clock/0 dwell/3 palette/1 ' 'order, and the invalid object is skipped'
check "$(jsonfilter -i control/restore.json -e '@.restored')" 3 'report'

check "$(run)" unchanged 'a changed device is left alone'
check "$(test -f writes && echo yes || echo no)" no 'no writes to a changed device'

echo 0 > revision; : > refuse
check "$(run)" conflict 'a refused write stops the run'
check "$(jsonfilter -i control/restore.json -e '@.restored')" 0 'nothing claimed'
rm refuse

rm control/restore.json; echo 0 > revision; : > unsupported
check "$(run)" partial 'an unsupported item is skipped, not fatal'
check "$(tr '\n' ' ' < writes)" 'clock/0 palette/1 ' 'later items still restored'
rm unsupported

echo 0 > revision; : > drop
check "$(run)" incomplete 'a lost reply is reported'
rm drop
check "$(run)" restored 'the same boot and revision resume'
check "$(tr '\n' ' ' < writes)" 'dwell/3 palette/1 ' 'only the remainder is sent'

echo 0 > revision; : > drop
check "$(run)" incomplete 'first unanswered attempt'
check "$(run)" incomplete 'second unanswered attempt'
check "$(run)" stopped 'third attempt gives up'
check "$(run)" unchanged 'and nothing more is sent'
rm drop

printf '{"schema":1,"objects":[]}' > library/applied.json
check "$(run)" nothing 'empty snapshot sends nothing'

# An acknowledged write is remembered; a repeat does not rewrite the file.
cat > work/remember.uc <<'UC'
import { dispatch, parse_settings, load_applied } from './control.uc';
const rev = +ARGV[0];
const data = parse_settings(sprintf('%J', {op:'custom_set',schema:1,kind:'dwell',key:5,seconds:45,pinned:true,revision:rev,boot:77}), null);
const result = dispatch(data);
print(substr(result[0], 0, 3), ' ', length(load_applied()), ' ', load_applied()[0].seconds, ' ', 'revision' in load_applied()[0], '\n');
UC
echo 0 > revision; sleep 3
check "$(ucode work/remember.uc 0)" '200 1 45 false' 'applied write remembered without lease fields'
# The service runs one pass per device boot, however often the status file is rewritten.
mkdir -p cache/history
sed -e "s|/tmp/cgdn1-dashboard/|$d/cache/|g" -e "s|ucode /usr/share/cgdn1-dashboard/router/restore.uc|sh $d/fake-pass|" \
    -e "s|logger -t cgdn1-restore|: |" -e 's|sleep 20|sleep 0|' -e 's|sleep 30|sleep 1|' router/restore.sh > work/service.sh
echo 'echo x >> '"$d"'/passes; cat '"$d"'/answer' > fake-pass
service() {
    : > passes
    timeout "$1" sh work/service.sh || :
}
echo restored > answer
echo '{"feed":{"boot":11}}' > cache/history/state.json
echo '{"value":{"state":"online"}}' > cache/status
( sleep 2; touch cache/status; sleep 2; rm cache/status; echo '{"value":{"state":"online"}}' > cache/status ) &
service 6; wait
check "$(wc -l < passes)" 1 'status rewrites do not start another pass'
( sleep 2; echo '{"feed":{"boot":12}}' > cache/history/state.json ) &
service 5; wait
check "$(wc -l < passes)" 2 'a new device boot starts one more pass'
echo unreachable > answer
service 9
check "$(wc -l < passes)" 5 'an unanswering device is given up on'
echo '{"value":{"state":"offline"}}' > cache/status
service 3
check "$(wc -l < passes)" 0 'nothing is sent while the device is offline'
echo 'V0.9 configuration restoration fixture passed.'
