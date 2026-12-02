#!/bin/sh
# Destructive operations are confined to the named, dedicated M4 fixture.
set -eu
helper=/usr/libexec/istorec/dsh.sh
base="$(uci -q get 'dsh.@main[0].native_base_dir')"
work="$(uci -q get 'dsh.@main[0].workspace_path')"
docker_data="$(uci -q get 'dsh.@main[0].data_path')"
case "$base" in /mnt/*/Configs/DSH-Native-Final-20261202) ;; *) exit 2;; esac
docker_helper=/usr/libexec/istorec/dsh-docker.sh
saved="$base/log/dsh-docker.integration-original"
cleanup() {
	if [ -f "$saved" ]; then cp "$saved" "$docker_helper"; chmod 755 "$docker_helper"; rm "$saved"; "$helper" recover >/dev/null 2>&1 || true; fi
	rm -f "$work/m4-external-link"
}
trap cleanup EXIT HUP INT TERM
[ "$("$helper" health)" = healthy ]
old="$(readlink "$base/current")"
if [ "${1:-}" = native-only ]; then
	printf before-upgrade >"$base/data/m4-native-upgrade"; printf before-upgrade >"$work/m4-native-upgrade"
	chown dsh:dsh "$base/data/m4-native-upgrade" "$work/m4-native-upgrade"
	"$helper" upgrade >"$base/log/test-native-upgrade.log" 2>&1
	[ "$(readlink "$base/current")" != "$old" ] && [ "$(readlink "$base/previous")" = "$old" ]
	printf after-upgrade >"$base/data/m4-native-upgrade"; printf after-upgrade >"$work/m4-native-upgrade"
	"$helper" rollback >"$base/log/test-native-rollback.log" 2>&1
	[ "$(readlink "$base/current")" = "$old" ]
	[ "$(cat "$base/data/m4-native-upgrade")" = before-upgrade ] && [ "$(cat "$work/m4-native-upgrade")" = before-upgrade ]
	printf 'PASS Native upgrade and external workspace/data rollback\n'
	exit 0
fi
printf native-state >"$base/data/m4-backend-state"
printf shared-native >"$work/m4-shared-state"
chown dsh:dsh "$base/data/m4-backend-state" "$work/m4-shared-state"
chmod 600 "$work/m4-shared-state"
shadow="$(sha256sum /etc/shadow | awk '{print $1}')"
ln -s /etc/shadow "$work/m4-external-link"
uci set 'dsh.@main[0].target_backend=docker'; uci set 'dsh.@main[0].image_profile=standard'; uci commit dsh
"$helper" install >"$base/log/test-docker-install.log" 2>&1
[ "$("$helper" backend)" = docker ] && [ "$("$helper" health)" = healthy ]
[ "$(docker exec dsh id -u)" = 1000 ]
[ "$(docker exec dsh cat /home/node/m4-shared-state)" = shared-native ]
docker exec dsh sh -c 'printf docker-state > /home/node/.dsh/m4-backend-state; printf shared-docker > /home/node/m4-docker-state'
[ "$(cat "$base/data/m4-backend-state")" = native-state ]
printf 'PASS Native-to-Docker shared workspace and isolated data\n'
"$helper" switch native >"$base/log/test-switch-native.log" 2>&1
[ "$("$helper" health)" = healthy ] && [ "$(cat "$work/m4-docker-state")" = shared-docker ]
[ "$(cat "$base/data/m4-backend-state")" = native-state ] && [ "$(cat "$docker_data/m4-backend-state")" = docker-state ]
[ "$(stat -c %u "$work/m4-shared-state")" = "$(id -u dsh)" ]
[ "$(sha256sum /etc/shadow | awk '{print $1}')" = "$shadow" ]
printf 'PASS Docker-to-Native ownership and symlink boundary\n'
uci set 'dsh.@main[0].target_backend=docker'; uci set 'dsh.@main[0].image_profile=invalid-test'; uci commit dsh
if "$helper" install >"$base/log/test-switch-docker-failure.log" 2>&1; then exit 1; fi
[ "$("$helper" backend)" = native ] && [ "$("$helper" health)" = healthy ]
[ "$(readlink "$base/current")" = "$old" ]
printf 'PASS failed Docker switch restores Native and config\n'
"$helper" switch docker >"$base/log/test-switch-existing-docker.log" 2>&1
uci set 'dsh.@main[0].target_backend=native'; uci set 'dsh.@main[0].native_base_dir=/mnt/dsh-test-missing-disk/app'; uci commit dsh
if "$helper" start >"$base/log/test-switch-native-failure.log" 2>&1; then exit 1; fi
[ "$("$helper" backend)" = docker ] && [ "$("$helper" health)" = healthy ]
[ "$(uci -q get 'dsh.@main[0].native_base_dir')" = "$base" ]
printf 'PASS failed Native switch restores Docker and config\n'
"$helper" switch native >"$base/log/test-switch-back-native.log" 2>&1
if [ "${1:-}" != switches ]; then
"$helper" upgrade >"$base/log/test-native-upgrade.log" 2>&1
[ "$(readlink "$base/current")" != "$old" ] && [ "$(readlink "$base/previous")" = "$old" ]
printf newer >"$base/data/m4-backend-state"; printf newer >"$work/m4-shared-state"
"$helper" rollback >"$base/log/test-native-rollback.log" 2>&1
[ "$(readlink "$base/current")" = "$old" ]
[ "$(cat "$base/data/m4-backend-state")" = native-state ] && [ "$(cat "$work/m4-shared-state")" = shared-native ]
printf 'PASS Native upgrade and program/data/workspace rollback\n'
fi
# Kill the public manager while its journaled adapter is blocked. Recovery
# must terminate that exact process group, then restore the former backend.
cp "$docker_helper" "$saved"
printf '#!/bin/sh\nsleep 600\n' >"$docker_helper"; chmod 755 "$docker_helper"
uci set 'dsh.@main[0].target_backend=docker'; uci commit dsh
"$helper" start >"$base/log/test-interrupted-switch.log" 2>&1 & manager=$!
i=0; while [ ! -f /etc/dsh/backend-transaction/child.pid ] && [ "$i" -lt 30 ]; do sleep 1; i=$((i+1)); done
child="$(cat /etc/dsh/backend-transaction/child.pid)"
kill -KILL "$manager"; wait "$manager" 2>/dev/null || true
cp "$saved" "$docker_helper"; chmod 755 "$docker_helper"; rm "$saved"
"$helper" recover >"$base/log/test-switch-recovery.log" 2>&1
[ ! -e /etc/dsh/backend-transaction ] && [ ! -e "/proc/$child" ]
[ "$("$helper" backend)" = native ] && [ "$("$helper" health)" = healthy ]
printf 'PASS killed backend switch recovery and child cleanup\n'
flock /var/lock/dsh-backend.lock -c 'sleep 3' & locker=$!
sleep 1
if "$helper" start >"$base/log/test-backend-concurrent.log" 2>&1; then exit 1; fi
wait "$locker"
[ "$("$helper" health)" = healthy ]
printf 'PASS concurrent operation refused\n'
"$helper" restart >"$base/log/test-final-restart.log" 2>&1
[ "$("$helper" health)" = healthy ]
printf 'PASS final Native restart\n'
