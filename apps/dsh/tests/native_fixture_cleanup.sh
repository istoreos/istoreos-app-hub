#!/bin/sh
set -eu
base="$(uci -q get 'dsh.@main[0].native_base_dir')"
case "$base" in /mnt/*/Configs/DSH-Native-Final-20261202) ;; *) exit 2 ;; esac
private=/etc/dsh/m4-model-private.env
[ ! -e "$private" ]
trap 'rm -f "$private"' EXIT HUP INT TERM
umask 077
mv "$base/data/.dsh/.env" "$private"
rm -f "$base/data/.dsh/profiles/web/cordis.patch.yml"
if [ -e "$base/log/m4-model-original/cordis.patch.yml" ]; then
  cp -p "$base/log/m4-model-original/cordis.patch.yml" "$base/data/.dsh/profiles/web/cordis.patch.yml"
fi
/usr/libexec/istorec/dsh.sh restart >/dev/null
runtime="$(jsonfilter -i "$base/current/runtime.json" -e '@.storage_root')"
instance="$(jsonfilter -i "$base/current/runtime.json" -e '@.instance')"
MISE_RUNTIME_ROOT="$runtime" ISTORE_RUNTIME_HOME="$base/log/gateway-home" \
  mise-runtime exec "$instance" node /usr/share/dsh/tests/scan_private_fixture.cjs \
  "$base/data" "$base/backups" <"$private"
