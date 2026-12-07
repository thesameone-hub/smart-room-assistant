# Optional experimental infrastructure

Infrastructure integration monitors **Transmission downloads**, **USB NAS storage**, **Router backups**, and **Network/Router reachability** alongside Connected firmware (`cgdn1_prod_mqtt.yaml`) and an MQTT broker. Modules can be enabled independently; unconfigured modules stay hidden.

Two host implementations exist:

## 1. OpenWrt router adapters (tailored to maintainer setup, experimental)

Files under `integrations/transmission/`, `integrations/nas/`, `integrations/backup/`, `integrations/network/`, and `integrations/calendar/` are `ucode` + POSIX shell + `procd` services tailored to the maintainer's OpenWrt environment (assuming OpenWrt `/etc/cgdn1-*` config layouts, `mosquitto_pub`, `smartctl`, four named router slots `r1..r4`, and specific service accounts). Source syntax and protocol fixtures are tested offline under Node; natural live-router behavior remains experimental.

## 2. Generic Python publishers (cross-platform baseline)

Copy [infrastructure.example.json](../examples/infrastructure.example.json) outside the repository, set `enabled: true` and the chosen `collectors` block, and run the desired publisher manually or under your host supervisor:

| Script | Supported V1 contract | What it lacks vs. OpenWrt router adapter |
| --- | --- | --- |
| `python tools/cgdn1_transmission_publish.py --config PATH --once` | `home/infra/transmission/status` (`contracts.h` accepted) | Does not publish `/tmp/cgdn1-transmission/failed.json` or support per-torrent failure details / acknowledgement (`fid`, `fname`, `ferr`, `fack`). |
| `python tools/cgdn1_nas_publish.py --config PATH --once` | `home/infra/nas/status` (`contracts.h` accepted) | Uses host Linux sysfs/proc paths directly; lacks the privilege-separated `cgdn1-nas-smart.sh` sudo/wrapper flow. |
| `python tools/cgdn1_backup_publish.py --config PATH --once` | `home/infra/backup/status` (`contracts.h` accepted; `tz_offset_s` defaults to `0`) | Reads local marker JSON files you manage rather than OpenWrt `procd` / backup hooks. |
| `python tools/cgdn1_network_publish.py --config PATH --once` | `home/infra/network/status` & `home/infra/routers/status` (`contracts.h` accepted) | Polls 0–4 configured targets on TCP/DNS without OpenWrt interface/host temp telemetry. |

Keep account credentials outside the repository, respect USB disk standby safeguards, and expect `unknown`/`stale`/`error` states cleanly when a host is offline or sleeping.
