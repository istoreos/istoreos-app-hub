#!/bin/sh
# Run only on this task's dedicated final-acceptance data directories.
set -eu
base="$(uci -q get 'dsh.@main[0].native_base_dir')"
work="$(uci -q get 'dsh.@main[0].workspace_path')"
case "$base" in /mnt/*/Configs/DSH-Native-Final-20261202) ;; *) exit 2 ;; esac
[ "$(uci -q get 'dsh.@main[0].backend')" = native ]
[ ! -e "$base/data/.dsh/.env" ]
[ ! -e /etc/dsh/backend-transaction ]
[ ! -e "$base/transaction" ]
runtime="$(jsonfilter -i "$base/current/runtime.json" -e '@.storage_root')"
instance="$(jsonfilter -i "$base/current/runtime.json" -e '@.instance')"
[ -n "$runtime" ] && [ -n "$instance" ]
binding="$(cat "$base/current/runtime.json")"
printf DSH_M4_RETAIN_DATA >"$base/data/m4-retention-marker"
printf DSH_M4_RETAIN_WORK >"$work/m4-retention-marker"
chown dsh:dsh "$base/data/m4-retention-marker" "$work/m4-retention-marker"
opkg remove luci-i18n-dsh-zh-cn luci-app-dsh dsh >/etc/dsh/m4-package-remove.log 2>&1
[ "$(cat "$base/data/m4-retention-marker")" = DSH_M4_RETAIN_DATA ]
[ "$(cat "$work/m4-retention-marker")" = DSH_M4_RETAIN_WORK ]
[ ! -L "$base/current" ] && [ ! -L "$base/previous" ]
[ -d "$runtime" ]
[ -f "$runtime/environments/$instance/receipt.json" ]
# The shared SDK must still execute the exact retained binding without repair.
mkdir -p "$base/log/m4-retained"; chmod 700 "$base/log/m4-retained"
printf '%s' "$binding" >"$base/log/m4-retained/runtime.json"
lua /usr/share/dsh-tests-runtime.lua inspect "$base/log/m4-retained/runtime.json" >/dev/null
lua /usr/share/dsh-tests-runtime.lua run "$base/log/m4-retained/runtime.json" "$base/data" "$work" \
  node -e 'if(process.getuid()===0||process.version!=="v24.22.1")process.exit(1)'
# No remaining process may use the exclusive service UID.
uid="$(id -u dsh)"
for status in /proc/[0-9]*/status; do
  [ "$(awk '/^Uid:/{print $2}' "$status" 2>/dev/null || true)" != "$uid" ]
done
printf 'PASS package uninstall retains data/workspace/shared SDK and removes release pointers\n'
opkg install /tmp/dsh-native-final-packages/dsh_0.2.1-4_all.ipk \
  /tmp/dsh-native-final-packages/luci-app-dsh_1.1.0-1_all.ipk \
  /tmp/dsh-native-final-packages/luci-i18n-dsh-zh-cn_1.1.0-1_all.ipk \
  >/etc/dsh/m4-package-reinstall.log 2>&1
[ "$(cat "$base/data/m4-retention-marker")" = DSH_M4_RETAIN_DATA ]
[ "$(cat "$work/m4-retention-marker")" = DSH_M4_RETAIN_WORK ]
printf 'PASS package reinstall retains data/workspace and installed dependencies\n'
