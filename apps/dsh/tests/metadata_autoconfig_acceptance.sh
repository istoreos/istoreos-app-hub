#!/bin/sh
# Real UCI behavior, isolated config/delta directories and an inert action sink.
set -eu
base="$(uci -q get 'dsh.@main[0].native_base_dir')"
case "$base" in /mnt/*/Configs/DSH-Native-Final-20261202) ;; *) exit 2;; esac
fixture="$(mktemp -d "$base/log/autoconfig.XXXXXX")"
trap 'rm -rf "$fixture"' EXIT HUP INT TERM
mkdir "$fixture/bin" "$fixture/delta"
cat >"$fixture/bin/uci" <<EOF
#!/bin/sh
exec /sbin/uci -c '$fixture' -t '$fixture/delta' "\$@"
EOF
cat >"$fixture/action" <<EOF
#!/bin/sh
printf '%s\n' "\$@" >'$fixture/action-result'
EOF
chmod 755 "$fixture/bin/uci" "$fixture/action"
sed "s@/usr/libexec/istorec/dsh.sh@$fixture/action@g" /usr/share/dsh/tests/meta-config.sh >"$fixture/config.sh"
run() { PATH="$fixture/bin:$PATH" ISTORE_CONF_DIR=/mnt/fixture/Configs ISTORE_PUBLIC_DIR=/mnt/fixture/Public ISTORE_DONT_START=1 sh "$fixture/config.sh"; [ "$(cat "$fixture/action-result")" = stop ]; }
value() { "$fixture/bin/uci" -q get "dsh.@main[0].$1"; }
printf "config main 'main'\n option backend 'native'\n" >"$fixture/dsh"
run
[ "$(value native_base_dir)" = /mnt/fixture/Configs/DSH-native ]
[ "$(value workspace_path)" = /mnt/fixture/Configs/DSH-native/workspace ]
printf 'PASS fresh Native metadata storage defaults\n'
printf "config main 'main'\n option backend 'native'\n option native_base_dir '/mnt/custom/Native'\n" >"$fixture/dsh"
run
[ "$(value native_base_dir)" = /mnt/custom/Native ] && [ "$(value workspace_path)" = /mnt/custom/Native/workspace ]
printf 'PASS custom Native base retains a matching workspace default\n'
cat >"$fixture/dsh" <<'EOF'
config main 'main'
 option image_profile 'advanced'
 option data_path '/mnt/custom/DockerData'
 option workspace_path '/mnt/custom/SharedWork'
EOF
run
[ "$(value image_profile)" = advanced ] && [ "$(value data_path)" = /mnt/custom/DockerData ] && [ "$(value workspace_path)" = /mnt/custom/SharedWork ]
printf 'PASS existing legacy Docker profile and custom paths preserved\n'
printf "config main 'main'\n option backend 'docker'\n" >"$fixture/dsh"
run
[ "$(value data_path)" = /mnt/fixture/Configs/DSH ] && [ "$(value workspace_path)" = /mnt/fixture/Public/DSH ]
printf 'PASS unconfigured Docker receives default paths\n'
