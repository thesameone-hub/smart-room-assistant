#!/bin/sh
# Fetch and publish the CGDN1 outdoor context & hourly forecast contracts (host/router).
set -e
umask 077
export LC_ALL=C
export XDG_CONFIG_HOME=/etc/cgdn1-weather
. "${JSHN_SH:-/usr/share/libubox/jshn.sh}"

number() {
    local kind value
    json_get_type kind "$1"
    case "$kind" in int|double) ;; *) return 1 ;; esac
    json_get_var value "$1"
    awk -v x="$value" -v lo="$2" -v hi="$3" '
        BEGIN {
            if (x !~ /^-?[0-9]+([.][0-9]+)?([eE][+-]?[0-9]+)?$/ || x < lo || x > hi) exit 1
            printf "%.10g", x
        }'
}

normalize() {
    local feed="$1" now="$2" ts temp humidity wmo pm25 pm10 aqi age kind
    json_load "$(cat "$3")" && json_select current || return 1
    ts=$(number time 1704067200 "$now") || return 1
    json_get_type kind time
    [ "$kind" = int ] || return 1
    age=$((now - ts))
    [ "$age" -lt 7200 ] || return 1

    case "$feed" in
        weather)
            temp=$(number temperature_2m -40 60) &&
            humidity=$(number relative_humidity_2m 0 100) &&
            wmo=$(number weather_code 0 99) || return 1
            case "$wmo" in
                0|1|2|3|45|48|51|53|55|56|57|61|63|65|66|67|71|73|75|77|80|81|82|85|86|95|96|99) ;;
                *) return 1 ;;
            esac
            printf '{"v":1,"ts":%s,"src":"open-meteo","temp_c":%s,"rh":%s,"wmo":%s}' "$ts" "$temp" "$humidity" "$wmo"
            ;;
        aqi)
            pm25=$(number pm2_5 0 1000) &&
            pm10=$(number pm10 0 1000) &&
            aqi=$(number us_aqi 0 500) || return 1
            case "$aqi" in *[!0-9]*) return 1 ;; esac
            printf '{"v":1,"ts":%s,"src":"open-meteo","pm25":%s,"pm10":%s,"us_aqi":%s}' "$ts" "$pm25" "$pm10" "$aqi"
            ;;
        *) return 1 ;;
    esac
}

fetch() {
    local url="$1" output="$2" attempt size
    for attempt in 1 2; do
        if (ulimit -f 64; timeout 12 uclient-fetch -T 7 -q -O "$output" "$url") 2>/dev/null; then
            size=$(wc -c < "$output")
            [ "$size" -gt 0 ] && [ "$size" -le 32768 ]
            return
        fi
        [ "$attempt" = 2 ] || sleep 2
    done
    return 1
}

publish_payload() {
    local topic="$1" body="$2" now ts expiry
    [ "${#body}" -le 512 ] || return 1
    ts=$(jsonfilter -s "$body" -e '@.ts') || return 1
    now=$(date +%s)
    expiry=$((7200 - (now - ts)))
    [ "$expiry" -gt 0 ] && [ "$expiry" -le 7200 ] || return 1
    printf '%s' "$body" | timeout 8 mosquitto_pub -h 127.0.0.1 -V mqttv5 -q 1 -r \
        -D publish message-expiry-interval "$expiry" -t "$topic" -s >/dev/null 2>&1
}

publish_feed() {
    local feed="$1" url="$2" now body fc_body
    fetch "$url" "$scratch/provider.json" || return 1
    now=$(date +%s)
    if [ "$feed" = forecast ]; then
        body=$(ucode /usr/libexec/cgdn1-forecast.uc "$scratch/provider.json" "$now") || return 1
        publish_payload "home/outdoor/forecast" "$body"
        return
    fi
    body=$(normalize "$feed" "$now" "$scratch/provider.json") || return 1
    publish_payload "home/outdoor/$feed" "$body"
    if [ "$feed" = aqi ] && [ "$forecast_enabled" = 1 ] && [ -f /usr/libexec/cgdn1-aqi-forecast.uc ]; then
        if fc_body=$(ucode /usr/libexec/cgdn1-aqi-forecast.uc "$scratch/provider.json" "$now" 2>/dev/null); then
            publish_payload "home/outdoor/aqi_forecast" "$fc_body" || true
        fi
    fi
}

publish_forecast() {
    publish_feed forecast "https://api.open-meteo.com/v1/forecast?$location&timezone=auto&timeformat=unixtime&temperature_unit=celsius&forecast_days=2&current=temperature_2m&hourly=temperature_2m,weather_code,is_day,precipitation_probability&daily=temperature_2m_max,temperature_2m_min"
}

cycle() {
    local rc=0
    publish_feed weather "https://api.open-meteo.com/v1/forecast?$query&temperature_unit=celsius&current=temperature_2m,relative_humidity_2m,weather_code" ||
        { printf '%s\n' 'Weather fetch or publish incomplete' >&2; rc=1; }
    publish_feed aqi "https://air-quality-api.open-meteo.com/v1/air-quality?$query&domains=cams_global&forecast_days=2&current=pm2_5,pm10,us_aqi&hourly=pm2_5,pm10,us_aqi" ||
        { printf '%s\n' 'AQI fetch or publish incomplete' >&2; rc=1; }
    if [ "$forecast_enabled" = 1 ]; then
        publish_forecast ||
            { printf '%s\n' 'Forecast fetch or publish incomplete' >&2; rc=1; }
    fi
    return "$rc"
}

if [ "${CGDN1_WEATHER_LIB:-0}" != "1" ]; then
case "${1:---once}" in --once|--service|--forecast-once) mode="${1:---once}" ;; *) exit 2 ;; esac
test -r "$XDG_CONFIG_HOME/mosquitto_pub"
awk '$2=="/tmp" && $3=="tmpfs"{ok=1} END{exit !ok}' /proc/mounts
json_load "$(cat "$XDG_CONFIG_HOME/location.json")"
latitude=$(number latitude -90 90)
longitude=$(number longitude -180 180)
interval=$(number interval_seconds 900 1800)
case "$interval" in *[!0-9]*) exit 2 ;; esac
json_get_var forecast_enabled forecast_enabled || forecast_enabled=0
location="latitude=$latitude&longitude=$longitude"
query="$location&timezone=GMT&timeformat=unixtime"
scratch=$(mktemp -d /tmp/cgdn1-weather.XXXXXXXX)
trap 'rm -f "$scratch/provider.json"; rmdir "$scratch"' EXIT
trap 'exit 0' INT TERM
if [ "$mode" = --forecast-once ]; then
    publish_forecast
elif [ "$mode" = --once ]; then
    cycle
else
    while :; do
        cycle || true
        sleep "$interval"
    done
fi
fi
