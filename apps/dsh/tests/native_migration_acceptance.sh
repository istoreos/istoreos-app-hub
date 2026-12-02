#!/bin/sh
set -eu
base="$(uci -q get 'dsh.@main[0].native_base_dir')"
case "$base" in /mnt/*/Configs/DSH-Native-Final-20261202) ;; *) exit 2;; esac
fixture="$(mktemp -d "$base/log/migration.XXXXXX")"
trap 'rm -rf "$fixture"' EXIT HUP INT TERM
mkdir "$fixture/bin"
mkdir "$fixture/delta"
cat >"$fixture/bin/uci" <<EOF
#!/bin/sh
exec /sbin/uci -c '$fixture' -t '$fixture/delta' "\$@"
EOF
chmod 755 "$fixture/bin/uci"
cat >"$fixture/dsh" <<'EOF'
config main 'main'
 option image_profile 'advanced'
 option port '13090'
 option data_path '/mnt/test/Configs/LegacyDSH'
 option workspace_path '/mnt/test/Public/LegacyDSH'
EOF
PATH="$fixture/bin:$PATH" sh /etc/uci-defaults/99-dsh-native
[ "$(uci -c "$fixture" -q get 'dsh.@main[0].backend')" = docker ]
[ "$(uci -c "$fixture" -q get 'dsh.@main[0].target_backend')" = docker ]
[ "$(uci -c "$fixture" -q get 'dsh.@main[0].image_profile')" = advanced ]
[ "$(uci -c "$fixture" -q get 'dsh.@main[0].port')" = 13090 ]
[ "$(uci -c "$fixture" -q get 'dsh.@main[0].data_path')" = /mnt/test/Configs/LegacyDSH ]
[ "$(uci -c "$fixture" -q get 'dsh.@main[0].workspace_path')" = /mnt/test/Public/LegacyDSH ]
printf 'PASS legacy Docker profile, port and paths preserved\n'
/usr/libexec/tar-gnu -xOzf /tmp/dsh-native-final-packages/dsh_0.2.1-4_all.ipk ./data.tar.gz | /usr/libexec/tar-gnu -xOzf - ./etc/config/dsh >"$fixture/dsh"
PATH="$fixture/bin:$PATH" sh /etc/uci-defaults/99-dsh-native
[ "$(uci -c "$fixture" -q get 'dsh.@main[0].backend')" = native ]
[ "$(uci -c "$fixture" -q get 'dsh.@main[0].target_backend')" = native ]
[ "$(uci -c "$fixture" -q get 'dsh.@main[0].native_install_source')" = oci ]
[ "$(uci -c "$fixture" -q get 'dsh.@main[0].native_enabled')" = 0 ]
printf 'PASS fresh package defaults to unprepared Standard Native\n'
