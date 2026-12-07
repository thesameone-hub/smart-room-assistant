"""Production shell tests for integrations/weather/cgdn1-weather.sh."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import stat
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
SH = shutil.which("sh")
NODE = shutil.which("node")
WEATHER_SH = ROOT / "integrations" / "weather" / "cgdn1-weather.sh"
NOW = 1795990000


def _setup_env(tmp_path: Path):
    if not SH or not NODE:
        pytest.skip("sh and node are required for cgdn1-weather.sh tests")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    node_posix = Path(NODE).as_posix()
    # Synthetic libubox jshn.sh backed by Node for host testing.
    jshn = tmp_path / "jshn.sh"
    jshn.write_text(
        f"""
JSHN_DOC=""
JSHN_SEL=""
json_load() {{ JSHN_DOC="$1"; JSHN_SEL=""; }}
json_select() {{ JSHN_SEL="$1"; }}
json_get_type() {{
    local _out="$1" _key="$2" _t
    _t=$(printf '%s' "$JSHN_DOC" | "{node_posix}" -e '
      let d; try {{ d = JSON.parse(require("fs").readFileSync(0,"utf8")); }} catch {{ process.exit(1); }}
      const sel = process.argv[1], k = process.argv[2];
      const o = sel ? d[sel] : d;
      if (!o || typeof o !== "object" || !(k in o)) process.exit(1);
      const v = o[k];
      if (v === null) console.log("null");
      else if (typeof v === "boolean") console.log("boolean");
      else if (typeof v === "number") console.log(Number.isInteger(v) ? "int" : "double");
      else if (typeof v === "string") console.log("string");
      else console.log("object");
    ' -- "$JSHN_SEL" "$_key") || return 1
    eval "$_out=\\$_t"
}}
json_get_var() {{
    local _out="$1" _key="$2" _v
    _v=$(printf '%s' "$JSHN_DOC" | "{node_posix}" -e '
      const d = JSON.parse(require("fs").readFileSync(0,"utf8"));
      const sel = process.argv[1], k = process.argv[2];
      const o = sel ? d[sel] : d;
      if (!o || !(k in o)) process.exit(1);
      process.stdout.write(String(o[k]));
    ' -- "$JSHN_SEL" "$_key") || return 1
    eval "$_out=\\$_v"
}}
""",
        encoding="utf-8",
        newline="\n",
    )
    script_copy = tmp_path / "cgdn1-weather.sh"
    script_copy.write_bytes(WEATHER_SH.read_bytes().replace(b"\r\n", b"\n"))
    env = os.environ.copy()
    env.update({
        "JSHN_SH": jshn.as_posix(),
        "CGDN1_WEATHER_LIB": "1",
        "MSYS2_ARG_CONV_EXCL": "*",
    })
    return bin_dir, script_copy, env


def test_maps_modeled_timestamps_and_distinct_units(tmp_path):
    _, script_copy, env = _setup_env(tmp_path)
    w_in = tmp_path / "w.json"
    a_in = tmp_path / "a.json"
    w_in.write_text(json.dumps({"current": {"time": NOW - 60, "temperature_2m": 18.5, "relative_humidity_2m": 60, "weather_code": 2}}), encoding="utf-8")
    a_in.write_text(json.dumps({"current": {"time": NOW - 900, "pm2_5": 5.6, "pm10": 12, "us_aqi": 24}}), encoding="utf-8")

    r_w = subprocess.run([SH, "-c", f'. "{script_copy.as_posix()}" && normalize weather {NOW} "{w_in.as_posix()}"'], env=env, capture_output=True, text=True)
    r_a = subprocess.run([SH, "-c", f'. "{script_copy.as_posix()}" && normalize aqi {NOW} "{a_in.as_posix()}"'], env=env, capture_output=True, text=True)
    assert r_w.returncode == 0, r_w.stderr
    assert r_a.returncode == 0, r_a.stderr
    assert json.loads(r_w.stdout) == {"v": 1, "ts": NOW - 60, "src": "open-meteo", "temp_c": 18.5, "rh": 60, "wmo": 2}
    assert json.loads(r_a.stdout) == {"v": 1, "ts": NOW - 900, "src": "open-meteo", "pm25": 5.6, "pm10": 12, "us_aqi": 24}


@pytest.mark.parametrize("field,value", [
    ("time", NOW + 1), ("time", NOW - 7200), ("time", True),
    ("temperature_2m", "NaN"), ("temperature_2m", 60.1),
    ("relative_humidity_2m", None), ("relative_humidity_2m", False), ("weather_code", 4),
])
def test_rejects_stale_malformed_or_implausible_context(tmp_path, field, value):
    _, script_copy, env = _setup_env(tmp_path)
    current = {"time": NOW - 60, "temperature_2m": 20, "relative_humidity_2m": 50, "weather_code": 0}
    current[field] = value
    inp = tmp_path / "bad.json"
    inp.write_text(json.dumps({"current": current}), encoding="utf-8")
    res = subprocess.run([SH, "-c", f'. "{script_copy.as_posix()}" && normalize weather {NOW} "{inp.as_posix()}"'], env=env, capture_output=True, text=True)
    assert res.returncode != 0


def _run_harness(tmp_path: Path, body: str):
    _, script_copy, env = _setup_env(tmp_path)
    pub_log = tmp_path / "pub.log"
    fetch_log = tmp_path / "fetch.log"
    sleep_log = tmp_path / "sleep.log"
    aqi_doc = json.dumps({"current": {"time": NOW - 900, "pm2_5": 9, "pm10": 12, "us_aqi": 40}})
    node_posix = Path(NODE).as_posix()
    scratch = tmp_path / "scratch"
    scratch.mkdir(exist_ok=True)
    harness = f"""
. "{script_copy.as_posix()}"
date() {{ echo {NOW}; }}
sleep() {{ echo "$1" >> "{sleep_log.as_posix()}"; }}
jsonfilter() {{ "{node_posix}" -e 'const a=process.argv.slice(1);const s=a[a.indexOf("-s")+1];console.log(JSON.parse(s).ts);' -- "$@"; }}
mosquitto_pub() {{ local body; body=$(cat); printf "%s|%s\\n" "$*" "$body" >> "{pub_log.as_posix()}"; }}
fake_uclient_fetch() {{
    local out="" url=""
    while [ $# -gt 0 ]; do
        case "$1" in -O) out="$2"; shift 2;; *) url="$1"; shift;; esac
    done
    echo "$url" >> "{fetch_log.as_posix()}"
    case "$url" in
        *air-quality-api*) printf '%s' '{aqi_doc}' > "$out"; return 0;;
        *) return 1;;
    esac
}}
timeout() {{
    shift
    if [ "$1" = "uclient-fetch" ]; then
        shift
        fake_uclient_fetch "$@"
    else
        "$@"
    fi
}}
scratch="{scratch.as_posix()}"
forecast_enabled=0
query="latitude=0&longitude=0&timezone=GMT&timeformat=unixtime"
{body}
"""
    res = subprocess.run([SH, "-c", harness], env=env, capture_output=True, text=True)
    return res, pub_log, fetch_log, sleep_log


def test_one_feed_network_failure_leaves_other_usable(tmp_path):
    _, pub_log, fetch_log, sleep_log = _run_harness(tmp_path, "cycle || true")
    fetches = fetch_log.read_text(encoding="utf-8").splitlines()
    assert len(fetches) == 3  # 2 weather attempts + 1 AQI attempt
    assert sleep_log.read_text(encoding="utf-8").splitlines() == ["2"]
    pubs = pub_log.read_text(encoding="utf-8").splitlines()
    assert len(pubs) == 1
    assert "-t home/outdoor/aqi" in pubs[0]


def test_publish_uses_remaining_provider_age_and_ignores_expired(tmp_path):
    valid = json.dumps({"v": 1, "ts": NOW - 900, "src": "open-meteo", "temp_c": 15, "rh": 62, "wmo": 2}, separators=(",", ":"))
    expired = json.dumps({"v": 1, "ts": NOW - 7200, "src": "open-meteo", "temp_c": 15, "rh": 62, "wmo": 2}, separators=(",", ":"))
    res, pub_log, _, _ = _run_harness(
        tmp_path,
        f"publish_payload home/outdoor/weather '{expired}' && echo EXPIRED_ACCEPTED || true\n"
        f"publish_payload home/outdoor/weather '{valid}'\n",
    )
    assert res.returncode == 0, res.stderr
    assert "EXPIRED_ACCEPTED" not in res.stdout
    pubs = pub_log.read_text(encoding="utf-8").splitlines()
    assert len(pubs) == 1
    assert "-q 1 -r" in pubs[0] and "message-expiry-interval 6300" in pubs[0] and "-t home/outdoor/weather" in pubs[0]
    assert json.loads(pubs[0].split("|", 1)[1]) == json.loads(valid)


def test_no_public_broker_or_repo_config(tmp_path):
    src = WEATHER_SH.read_text(encoding="utf-8")
    assert "mosquitto_pub -h 127.0.0.1 -V mqttv5 -q 1 -r" in src
    assert "XDG_CONFIG_HOME=/etc/cgdn1-weather" in src
    _, script_copy, env = _setup_env(tmp_path)
    bad_cfg = json.dumps({"latitude": 91, "longitude": 0, "interval_seconds": 1200})
    res = subprocess.run(
        [SH, "-c", f'. "{script_copy.as_posix()}" && json_load \'{bad_cfg}\' && number latitude -90 90'],
        env=env, capture_output=True, text=True,
    )
    assert res.returncode != 0
