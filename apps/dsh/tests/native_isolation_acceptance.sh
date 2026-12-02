#!/bin/sh
set -eu
helper=/usr/libexec/istorec/dsh.sh
runtime=/usr/share/dsh/native/runtime.lua
base="$(uci -q get 'dsh.@main[0].native_base_dir')"
work="$(uci -q get 'dsh.@main[0].workspace_path')"
docker_data="$(uci -q get 'dsh.@main[0].data_path')"
case "$base" in /mnt/*/Configs/DSH-Native-Final-20261202) ;; *) exit 2;; esac
saved="$base/log/isolation-config.uci"
uci export dsh >"$saved"
alias="$base/log/docker-data-alias"
cleanup() { rm -f "$alias"; uci import dsh <"$saved"; uci commit dsh; }
trap cleanup EXIT HUP INT TERM
[ "$("$helper" health)" = healthy ]
if lua "$runtime" workspace "$base" "$docker_data" >"$base/log/test-data-overlap.log" 2>&1; then exit 1; fi
printf 'PASS workspace cannot expose Docker settings\n'
ln -s "$work" "$alias"
uci set "dsh.@main[0].data_path=$alias/nested-docker"; uci commit dsh
if lua "$runtime" workspace "$base" "$work" >"$base/log/test-alias-overlap.log" 2>&1; then exit 1; fi
cleanup
printf 'PASS physical Docker data alias overlap rejected\n'
uci set 'dsh.@main[0].target_backend=docker'
uci set 'dsh.@main[0].native_base_dir=/mnt/dsh-missing-fixture/app'
uci set 'dsh.@main[0].image_profile=invalid-test'
uci commit dsh
if "$helper" install >"$base/log/test-invalid-native-config.log" 2>&1; then exit 1; fi
[ "$("$helper" backend)" = native ] && [ "$("$helper" health)" = healthy ]
[ "$(uci -q get 'dsh.@main[0].native_base_dir')" = "$base" ]
printf 'PASS running Native restored after invalid pending configuration\n'
