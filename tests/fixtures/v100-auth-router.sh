#!/bin/sh
# Native ucode check of Router dashboard auth, sessions, rate limiting, init/TLS guards, and forecast helper.
# Run in a fresh /tmp/cgdn1-auth-native.* directory populated with:
#   ./router   (integrations/dashboard/router)
#   ./www      (integrations/dashboard/*.{html,js,css,svg})
#   ./weather  (integrations/weather)
set -eu
d=$PWD
case "$d" in /tmp/cgdn1-auth-native.*) ;; *) echo 'run inside /tmp/cgdn1-auth-native.*' >&2; exit 2 ;; esac
umask 077
check() { [ "$1" = "$2" ] || { echo "FAIL $3: got '$1' want '$2'" >&2; exit 1; }; }
has_str() { printf '%s' "$1" | grep -Fq "$2" || { echo "FAIL $3: missing '$2'" >&2; exit 1; }; }

mkdir -p work etc control control/sessions cache
chmod 700 control control/sessions
cp router/*.uc router/*.sh router/cgdn1-dashboard.init router/dashboard.cgi work/
for f in work/*.uc work/set_password.sh work/cgdn1-dashboard.init work/dashboard.cgi; do
    sed -i -e "s|/etc/cgdn1-dashboard/auth.json|$d/etc/auth.json|g" \
        -e "s|/etc/cgdn1-dashboard|$d/etc|g" \
        -e "s|/tmp/cgdn1-dashboard-control|$d/control|g" \
        -e "s|/tmp/cgdn1-dashboard|$d/cache|g" \
        -e "s|/usr/share/cgdn1-dashboard/router|$d/work|g" \
        -e "s|/usr/share/cgdn1-dashboard|$d/www|g" -e "s|/etc/cgdn1-productivity|$d/library|g" \
        -e "s|/etc/cgdn1-history|$d/history-config|g" "$f"
done
chmod 644 work/*.uc
chmod 755 work/set_password.sh work/dashboard.cgi

sh -n router/set_password.sh
sh -n router/cgdn1-dashboard.init
echo 'ok - shell syntax'

# --- A. Unconfigured / malformed auth.json fails closed with 503 --------------------------------
run_cgi() {
    SERVER_ADDR=192.0.2.1 REMOTE_ADDR=192.0.2.2 SERVER_PORT=8089 HTTP_HOST=192.0.2.1:8089 \
        HTTPS=on REQUEST_METHOD="$1" PATH_INFO="$2" ucode work/http.uc
}

res_503=$(run_cgi GET /)
has_str "$res_503" 'Status: 503 Service Unavailable' 'unconfigured GET / returns 503'
res_api_503=$(run_cgi GET /api/v1/overview)
has_str "$res_api_503" 'Status: 503 Service Unavailable' 'unconfigured API returns 503'
printf '{bad json' > etc/auth.json
res_bad_503=$(run_cgi GET /style.css)
has_str "$res_bad_503" 'Status: 503 Service Unavailable' 'malformed auth.json returns 503'
rm -f etc/auth.json

# --- B. set_password.sh refuses CLI password, mismatch, short password, and sets 0640 ------------
if sh work/set_password.sh secretpass1234 >/dev/null 2>&1; then
    echo 'FAIL set_password.sh accepted CLI argument' >&2; exit 1
fi
if printf 'short\nshort\n' | CGDN1_AUTH_DIR="$d/etc" CGDN1_SESSION_DIR="$d/control/sessions" \
    CGDN1_SET_PASSWORD_UC="$d/work/set_password.uc" sh work/set_password.sh >/dev/null 2>&1; then
    echo 'FAIL set_password.sh accepted <12 char password' >&2; exit 1
fi
if printf 'valid-long-pass-1\nvalid-long-pass-2\n' | CGDN1_AUTH_DIR="$d/etc" CGDN1_SESSION_DIR="$d/control/sessions" \
    CGDN1_SET_PASSWORD_UC="$d/work/set_password.uc" sh work/set_password.sh >/dev/null 2>&1; then
    echo 'FAIL set_password.sh accepted mismatch' >&2; exit 1
fi

printf 'stale\n' > control/sessions/deadbeef
printf 'test-dashboard-secret-99\ntest-dashboard-secret-99\n' | \
    CGDN1_AUTH_DIR="$d/etc" CGDN1_SESSION_DIR="$d/control/sessions" \
    CGDN1_SET_PASSWORD_UC="$d/work/set_password.uc" CGDN1_AUTH_ITERATIONS=10000 \
    sh work/set_password.sh -u admin >/dev/null
[ -s etc/auth.json ] || { echo 'FAIL auth.json missing' >&2; exit 1; }
[ ! -e control/sessions/deadbeef ] || { echo 'FAIL set_password did not purge old sessions' >&2; exit 1; }
ucode -e 'import {stat, readfile} from "fs"; assert((stat(ARGV[0]).mode & 0777) == 0640); const j = json(readfile(ARGV[0])); assert(j.version == 1 && j.username == "admin" && j.iterations == 10000);' "$d/etc/auth.json"
echo 'ok - set_password.sh validation, permissions, and session purge'

# --- C. Transport, Origin, Host, and unauthenticated gating ---------------------------------------
res_plain=$(SERVER_ADDR=192.0.2.1 REMOTE_ADDR=192.0.2.2 SERVER_PORT=8089 HTTP_HOST=192.0.2.1:8089 \
    REQUEST_METHOD=GET PATH_INFO=/ ucode work/http.uc)
has_str "$res_plain" 'Status: 403 Forbidden' 'non-loopback HTTP rejected with 403'

res_cross=$(SERVER_ADDR=192.0.2.1 REMOTE_ADDR=192.0.2.2 SERVER_PORT=8089 HTTP_HOST=192.0.2.1:8089 \
    HTTPS=on HTTP_SEC_FETCH_SITE=cross-site REQUEST_METHOD=GET PATH_INFO=/ ucode work/http.uc)
has_str "$res_cross" 'Status: 403 Forbidden' 'cross-site Sec-Fetch-Site rejected'

res_root=$(run_cgi GET /)
has_str "$res_root" 'Status: 200 OK' 'unauthenticated GET / serves 200'
has_str "$res_root" 'id="login-form"' 'unauthenticated GET / serves login.html'
res_ljs=$(run_cgi GET /login.js)
has_str "$res_ljs" 'Status: 200 OK' 'unauthenticated GET /login.js serves 200'
res_css=$(run_cgi GET /style.css)
has_str "$res_css" 'Status: 200 OK' 'unauthenticated GET /style.css serves 200'

for p in /index.html /preview.js /api/v1/overview /api/v1/auth/session /api/v1/control/state; do
    r=$(run_cgi GET "$p")
    has_str "$r" 'Status: 401 Unauthorized' "unauthenticated GET $p returns 401"
done

res_forged=$(HTTP_COOKIE='cgdn1_session=../../etc/passwd' run_cgi GET /api/v1/overview)
has_str "$res_forged" 'Status: 401 Unauthorized' 'malformed path-traversal cookie rejected'

# --- D. Login failures, uniform response, rate limiting, success, logout, expiry, cap -------------
post_login() {
    body=$1 peer=$2
    printf '%s' "$body" | SERVER_ADDR=192.0.2.1 REMOTE_ADDR="$peer" SERVER_PORT=8089 \
        HTTP_HOST=192.0.2.1:8089 HTTPS=on HTTP_ORIGIN=https://192.0.2.1:8089 \
        CONTENT_TYPE=application/json CONTENT_LENGTH="${#body}" \
        REQUEST_METHOD=POST PATH_INFO=/api/v1/auth/login ucode work/http.uc
}

bad1=$(post_login '{"username":"nouser","password":"wrong-password-1"}' 192.0.2.10)
bad2=$(post_login '{"username":"admin","password":"wrong-password-1"}' 192.0.2.10)
has_str "$bad1" 'Status: 401 Unauthorized' 'unknown user returns 401'
has_str "$bad2" 'Status: 401 Unauthorized' 'wrong password returns 401'
check "$(printf '%s' "$bad1" | sed '1,/^\r$/d')" "$(printf '%s' "$bad2" | sed '1,/^\r$/d')" 'uniform invalid_credentials body'

post_login '{"username":"admin","password":"wrong-password-2"}' 192.0.2.10 >/dev/null
post_login '{"username":"admin","password":"wrong-password-3"}' 192.0.2.10 >/dev/null
post_login '{"username":"admin","password":"wrong-password-4"}' 192.0.2.10 >/dev/null
limited=$(post_login '{"username":"admin","password":"wrong-password-5"}' 192.0.2.10)
has_str "$limited" 'Status: 429 Too Many Requests' '6th attempt from same IP returns 429'
has_str "$limited" 'Retry-After:' '429 includes Retry-After'

# Different IP still succeeds and receives Secure HttpOnly SameSite=Strict cookie.
good=$(post_login '{"username":"admin","password":"test-dashboard-secret-99"}' 192.0.2.11)
has_str "$good" 'Status: 200 OK' 'valid login succeeds'
has_str "$good" 'HttpOnly' 'cookie sets HttpOnly'
has_str "$good" 'SameSite=Strict' 'cookie sets SameSite=Strict'
has_str "$good" 'Secure' 'HTTPS cookie sets Secure'
token=$(printf '%s' "$good" | sed -n 's/^Set-Cookie: cgdn1_session=\([0-9a-f]\{64\}\).*/\1/p' | tr -d '\r')
[ -n "$token" ] || { echo 'FAIL missing token from Set-Cookie' >&2; exit 1; }
[ ! -e "control/sessions/$token" ] || { echo 'FAIL plaintext token stored on disk' >&2; exit 1; }

res_sess=$(HTTP_COOKIE="cgdn1_session=$token" run_cgi GET /api/v1/auth/session)
has_str "$res_sess" 'Status: 200 OK' 'authenticated session check succeeds'
check "$(jsonfilter -s "$(printf '%s' "$res_sess" | sed '1,/^\r$/d')" -e '@.authenticated')" true \
    'authenticated session returns true'

# A valid session alone cannot control the device: CSRF and Origin are still required.
printf '1\n' > control/enabled
printf '%032d' 1 > control/csrf
post_control() {
    body=$1 origin=$2
    printf '%s' "$body" | SERVER_ADDR=192.0.2.1 REMOTE_ADDR=192.0.2.2 SERVER_PORT=8089 HTTP_HOST=192.0.2.1:8089 \
        HTTPS=on HTTP_ORIGIN="$origin" HTTP_COOKIE="cgdn1_session=$token" CONTENT_TYPE=application/json \
        CONTENT_LENGTH="${#body}" REQUEST_METHOD=POST PATH_INFO=/api/v1/control/set ucode work/http.uc
}
has_str "$(post_control '{"op":"read_settings"}' https://192.0.2.1:8089)" 'Status: 403' 'control without CSRF rejected'
has_str "$(post_control '{"op":"read_settings","csrf":"ffffffffffffffffffffffffffffffff"}' https://192.0.2.1:8089)" \
    'Status: 403' 'control with wrong CSRF rejected'
has_str "$(post_control '{"op":"read_settings","csrf":"00000000000000000000000000000001"}' https://192.0.2.9:8089)" \
    'Status: 403' 'control from another origin rejected'
state_ok=$(HTTP_COOKIE="cgdn1_session=$token" run_cgi GET /api/v1/control/session)
has_str "$state_ok" '00000000000000000000000000000001' 'signed-in browser reads the CSRF token'
rm -f control/enabled

# Authenticated logout deletes server session and clears cookie.
res_out=$(SERVER_ADDR=192.0.2.1 REMOTE_ADDR=192.0.2.2 SERVER_PORT=8089 HTTP_HOST=192.0.2.1:8089 \
    HTTPS=on HTTP_ORIGIN=https://192.0.2.1:8089 HTTP_COOKIE="cgdn1_session=$token" \
    REQUEST_METHOD=POST PATH_INFO=/api/v1/auth/logout ucode work/http.uc)
has_str "$res_out" 'Status: 200 OK' 'logout succeeds'
has_str "$res_out" 'Max-Age=0' 'logout clears cookie'
res_after=$(HTTP_COOKIE="cgdn1_session=$token" run_cgi GET /api/v1/auth/session)
has_str "$res_after" 'Status: 401 Unauthorized' 'session invalidated after logout'

# Exercise session cap (max 8), idle 1h expiry, and absolute 12h expiry natively in auth.uc.
cat > work/auth_edges.uc <<'UC'
import { read_auth_config, auth_login_response, auth_session_check } from './auth.uc';
import { lsdir, readfile, writefile } from 'fs';
const cred = read_auth_config();
const tokens = [];
for (let i = 0; i < 10; i++) {
    const body = '{"username":"admin","password":"test-dashboard-secret-99"}';
    const r = auth_login_response({
        method: 'POST', origin: 'https://192.0.2.1:8089', expected_origin: 'https://192.0.2.1:8089',
        query: '', content_type: 'application/json', content_length: '' + length(body),
        transfer_encoding: null, peer: '192.0.2.' + (30 + i), secure: true, body, now: 1796000000 + i
    });
    const m = match(r.headers, /cgdn1_session=([0-9a-f]{64})/);
    if (!m) exit(1);
    push(tokens, m[1]);
}
const files = filter(lsdir(ARGV[0]), n => n != '.' && n != '..');
if (length(files) != 8) { print('cap=' + length(files)); exit(1); }
if (auth_session_check(cred, 'cgdn1_session=' + tokens[0], 1796000020)) { print('oldest_kept'); exit(1); }
const live = tokens[9];
if (!auth_session_check(cred, 'cgdn1_session=' + live, 1796003600)) { print('before_idle'); exit(1); }
if (auth_session_check(cred, 'cgdn1_session=' + live, 1796007200)) { print('after_idle'); exit(1); }
print('ok\n');
UC
check "$(ucode work/auth_edges.uc "$d/control/sessions")" ok 'session cap, oldest eviction, and idle expiry'

# Absolute lifetime ends a continuously used session; a deleted session is not recreated.
cat > work/auth_absolute.uc <<'UC'
import { read_auth_config, auth_login_response, auth_session_check, auth_delete_session } from './auth.uc';
import { lsdir } from 'fs';
const cred = read_auth_config();
function sign_in(peer, now) {
    const body = '{"username":"admin","password":"test-dashboard-secret-99"}';
    const r = auth_login_response({
        method: 'POST', origin: 'o', expected_origin: 'o', query: '', content_type: 'application/json',
        content_length: '' + length(body), transfer_encoding: null, peer, secure: true, body, now
    });
    return 'cgdn1_session=' + match(r.headers, /cgdn1_session=([0-9a-f]{64})/)[1];
}
const start = 1796100000;
const c = sign_in('192.0.2.60', start);
for (let t = start + 3000; t < start + 43200; t += 3000)
    if (!auth_session_check(cred, c, t)) { print('lost_at_' + (t - start)); exit(1); }
if (auth_session_check(cred, c, start + 43200)) { print('absolute_ignored'); exit(1); }
const d = sign_in('192.0.2.61', start);
auth_delete_session(substr(d, 14));
if (auth_session_check(cred, d, start + 10) || length(lsdir(ARGV[0])) > 8) { print('deleted_session_returned'); exit(1); }
print('ok\n');
UC
check "$(ucode work/auth_absolute.uc "$d/control/sessions")" ok 'absolute expiry and deletion'

# A password change invalidates sessions even if a session file survived the purge.
before=$(post_login '{"username":"admin","password":"test-dashboard-secret-99"}' 192.0.2.70 |
    sed -n 's/^Set-Cookie: cgdn1_session=\([0-9a-f]\{64\}\).*/\1/p' | tr -d '\r')
has_str "$(HTTP_COOKIE="cgdn1_session=$before" run_cgi GET /api/v1/auth/session)" 'Status: 200 OK' 'session before password change'
printf 'another-dashboard-secret-7\nanother-dashboard-secret-7\n' | \
    CGDN1_AUTH_DIR="$d/etc" CGDN1_SESSION_DIR="$d/control/unused" \
    CGDN1_SET_PASSWORD_UC="$d/work/set_password.uc" CGDN1_AUTH_ITERATIONS=10000 sh work/set_password.sh >/dev/null
has_str "$(HTTP_COOKIE="cgdn1_session=$before" run_cgi GET /api/v1/auth/session)" 'Status: 401' 'old session rejected after password change'
has_str "$(post_login '{"username":"admin","password":"test-dashboard-secret-99"}' 192.0.2.71)" 'Status: 401' 'old password rejected'
printf 'test-dashboard-secret-99\ntest-dashboard-secret-99\n' | \
    CGDN1_AUTH_DIR="$d/etc" CGDN1_SESSION_DIR="$d/control/sessions" \
    CGDN1_SET_PASSWORD_UC="$d/work/set_password.uc" CGDN1_AUTH_ITERATIONS=10000 sh work/set_password.sh >/dev/null
echo 'ok - session limits, CSRF with session, password change'

# --- E. Optional live uhttpd + nc round-trip when /usr/sbin/uhttpd is present --------------------
if [ -x /usr/sbin/uhttpd ] && command -v nc >/dev/null 2>&1; then
    port=$((46000 + $$ % 500))
    mkdir -p www/cgi-bin
    cp work/dashboard.cgi www/cgi-bin/dashboard
    # uhttpd serves only world-readable files; everything here is synthetic.
    chmod 755 "$d" www www/cgi-bin www/cgi-bin/dashboard
    /usr/sbin/uhttpd -f -c /dev/null -p "127.0.0.1:$port" -h "$d/www" -x /cgi-bin -y /=/cgi-bin/dashboard -S -D -R -t 4 -T 5 &
    srv=$!
    trap 'kill "$srv" 2>/dev/null || :; wait 2>/dev/null || :' EXIT
    sleep 1
    body='{"username":"admin","password":"test-dashboard-secret-99"}'
    { printf 'POST /api/v1/auth/login HTTP/1.0\r\nHost: 127.0.0.1:%s\r\nOrigin: http://127.0.0.1:%s\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s' \
        "$port" "$port" "${#body}" "$body"; sleep 1; } | nc 127.0.0.1 "$port" > work/uhttpd-login
    has_str "$(cat work/uhttpd-login)" '200 OK' 'live uhttpd login 200'
    cookie=$(sed -n 's/^Set-Cookie: \(cgdn1_session=[0-9a-f]\{64\}\).*/\1/p' work/uhttpd-login | tr -d '\r')
    [ -n "$cookie" ] || { echo 'FAIL no cookie from live uhttpd' >&2; exit 1; }
    # Request path as uhttpd presents it: cookie header, then every kind of path with and without it.
    http_status() {
        { printf '%s %s HTTP/1.0\r\nHost: 127.0.0.1:%s\r\nOrigin: http://127.0.0.1:%s\r\n%sConnection: close\r\n\r\n' \
            "$1" "$2" "$port" "$port" "$3"; sleep 1; } | nc 127.0.0.1 "$port" | head -1 | tr -d '\r' | cut -d' ' -f2
    }
    jar="Cookie: $cookie
"
    jar="${jar%?}$(printf '\r')
"
    for p in /api/v1/overview /api/v1/auth/session /preview.js; do
        check "$(http_status GET "$p" "$jar")" 200 "live GET $p with session"
        check "$(http_status GET "$p" '')" 401 "live GET $p without session"
    done
    for p in /index.html /dashboard.cgi /cgi-bin/dashboard/api/v1/overview /cgi-bin/dashboard/index.html \
             /api/v1/history/co2 /api/v1/intel /api/v1/archive/0 /api/v1/customization /api/v1/transmission/failures; do
        got=$(http_status GET "$p" '')
        case "$got" in 401|403|404) ;; *) echo "FAIL unauthenticated $p returned $got" >&2; exit 1 ;; esac
    done
    for p in /api/v1/control/set /api/v1/intel/action /api/v1/archive-delete /api/v1/productivity/schedule; do
        check "$(http_status POST "$p" '')" 401 "live unauthenticated POST $p"
    done
    check "$(http_status POST /api/v1/auth/logout "$jar")" 200 'live logout'
    check "$(http_status GET /api/v1/overview "$jar")" 401 'live session gone after logout'
    kill "$srv" 2>/dev/null || :
    wait "$srv" 2>/dev/null || :
    echo 'ok - live uhttpd cookie round-trip'
fi

# --- F. Weather forecast script native check ------------------------------------------------------
if [ -f weather/cgdn1-forecast.uc ]; then
    now=1796001234
    base=$(( (now / 3600) * 3600 ))
    times="$base"; temps="12.5"; codes="0"; days="1"; rain="10"
    i=1
    while [ "$i" -lt 25 ]; do
        times="$times,$((base + i * 3600))"; temps="$temps,12.5"; codes="$codes,0"; days="$days,1"; rain="$rain,10"
        i=$((i + 1))
    done
    printf '{"current":{"time":%s,"temperature_2m":12.5},"hourly":{"time":[%s],"temperature_2m":[%s],"weather_code":[%s],"is_day":[%s],"precipitation_probability":[%s]}}\n' \
        "$((now - 60))" "$times" "$temps" "$codes" "$days" "$rain" > work/fc.json
    fc_out=$(ucode weather/cgdn1-forecast.uc "$d/work/fc.json" "$now")
    [ "${#fc_out}" -le 512 ] || { echo "FAIL forecast wire > 512 B" >&2; exit 1; }
    check "$(jsonfilter -s "$fc_out" -e '@.src')" open-meteo 'native cgdn1-forecast.uc output'
    printf '{"current":{"time":1}}\n' > work/fc-bad.json
    if ucode weather/cgdn1-forecast.uc "$d/work/fc-bad.json" "$now" >/dev/null 2>&1; then
        echo 'FAIL cgdn1-forecast.uc accepted invalid input' >&2; exit 1
    fi
    if [ -f weather/cgdn1-aqi-forecast.uc ]; then
        ucode weather/cgdn1-aqi-forecast.uc >/dev/null
    fi
    echo 'ok - native cgdn1-forecast.uc validation'
fi

echo 'PASS: V1.0 native Router auth & forecast checks'
