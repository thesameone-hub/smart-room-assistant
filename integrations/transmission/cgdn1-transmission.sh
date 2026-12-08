#!/bin/sh
set -eu
umask 027
export XDG_CONFIG_HOME=/etc/cgdn1-transmission
state_dir=/tmp/cgdn1-transmission
view_dir=/tmp/cgdn1-transmission-view

case "${1:---once}" in --once|--service) mode="${1:---once}" ;; *) exit 2 ;; esac
test -r "$XDG_CONFIG_HOME/mosquitto_pub"
test -r "$XDG_CONFIG_HOME/rpc.json"
awk '$2=="/tmp" && $3=="tmpfs"{ok=1} END{exit !ok}' /proc/mounts
[ ! -L "$state_dir" ] || exit 1
[ ! -L "$view_dir" ] || exit 1
mkdir -p "$state_dir"
chmod 0700 "$state_dir"

exec ucode /usr/libexec/cgdn1-transmission.uc "$mode"
