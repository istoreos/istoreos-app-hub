#!/bin/sh
# Exercise the local npm branch with no usable Docker socket and an empty,
# offline npm cache. Success means a real npm failure preserves the old service.
set -eu
base="$(uci -q get 'dsh.@main[0].native_base_dir')"
case "$base" in /mnt/*/Configs/DSH-Native-Acceptance-20261201) ;; *) exit 2;; esac
helper=/usr/libexec/istorec/dsh-native.sh
original="$(readlink "$base/current")"
source="$(uci -q get 'dsh.@main[0].native_install_source')"
saved="$base/cache/npm-before-source-test"
[ ! -e "$saved" ]
if [ -d "$base/cache/npm" ]; then mv "$base/cache/npm" "$saved"; fi
cleanup() {
	uci set "dsh.@main[0].native_install_source=$source"; uci commit dsh
	rm -rf "$base/cache/npm"
	[ ! -d "$saved" ] || mv "$saved" "$base/cache/npm"
}
trap cleanup EXIT HUP INT TERM
uci set 'dsh.@main[0].native_install_source=npm-ci'; uci commit dsh
if DOCKER_HOST=unix:///tmp/dsh-native-absent-docker.sock npm_config_offline=true "$helper" upgrade >"$base/log/test-local-npm.log" 2>&1; then exit 1; fi
grep -q ENOTCACHED "$base/log/dependencies.log"
[ "$(readlink "$base/current")" = "$original" ]
[ ! -d "$base/transaction" ]
"$helper" health
printf '{"check":"local-npm-source-runs-without-docker-and-preserves-old-service-on-failure","ok":true}\n' | tee "$base/log/npm-source-acceptance.json"
