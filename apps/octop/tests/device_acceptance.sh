#!/bin/sh
# Run only against the dedicated Octop acceptance deployment, never user data.
set -eu
RUNTIME=/usr/libexec/istorec/octop.sh
suite=''
[ "$#" = 2 ] && [ "$1" = --suite ] && suite="$2"
[ "$suite" = runtime ] || { echo 'Supported suite: runtime' >&2; exit 1; }
fail() { printf 'Octop acceptance: %s\n' "$*" >&2; exit 1; }
data="$(uci -q get octop.main.data_path)"
workspace="$(uci -q get octop.main.workspace_path)"
port="$(uci -q get octop.main.port)"
profile="$(uci -q get octop.main.image_profile)"
case "$data" in /mnt/*/Configs/octop-acceptance-*/M2/data) ;; *) fail 'Dedicated test data required' ;; esac
case "$workspace" in /mnt/*/Configs/octop-acceptance-*/M2/workspace) ;; *) fail 'Dedicated test workspace required' ;; esac
temporary="$(mktemp -d /tmp/octop-acceptance.XXXXXX)"
fixture=''
cleanup() {
	uci -q set "octop.main.data_path=$data"
	uci -q set "octop.main.workspace_path=$workspace"
	uci -q set "octop.main.port=$port"
	uci -q set "octop.main.image_profile=$profile"
	uci -q commit octop
	if [ -n "$fixture" ] && [ "$(docker inspect --format '{{index .Config.Labels "io.istoreos.octop.test"}}' "$fixture" 2>/dev/null || true)" = runtime ]; then docker rm -f "$fixture" >/dev/null; fi
	rm -rf "$temporary"
}
trap cleanup EXIT

[ "$($RUNTIME status)" = running ] || fail 'Not running'
[ "$($RUNTIME health)" = healthy ] || fail 'Not healthy'
[ "$($RUNTIME port)" = "$port" ] || fail 'Published port differs'
docker exec -i octop python - <<'PY'
from pathlib import Path
Path('/data/.octop/acceptance-marker').write_text('octop-data-v1\n')
Path('/workspace/acceptance-marker').write_text('octop-workspace-v1\n')
PY
before="$(docker inspect --format '{{.Id}}' octop)"
$RUNTIME stop >"$temporary/stop.log" 2>&1
[ "$(uci -q get octop.main.enabled)" = 0 ] || fail 'Stop did not disable boot'
[ "$($RUNTIME status)" = exited ] || fail 'Stop failed'
[ "$($RUNTIME health)" != healthy ] || fail 'Stopped deployment reports healthy'
$RUNTIME boot >"$temporary/disabled-boot.log" 2>&1
[ "$($RUNTIME status)" = exited ] || fail 'Disabled boot started a container'
$RUNTIME start >"$temporary/start.log" 2>&1
[ "$($RUNTIME health)" = healthy ] || fail 'Start did not reach health'
[ "$(docker inspect --format '{{.Id}}' octop)" = "$before" ] || fail 'Start replaced the deployment'
$RUNTIME halt >"$temporary/halt.log" 2>&1
[ "$(uci -q get octop.main.enabled)" = 1 ] || fail 'System halt changed the enabled setting'
$RUNTIME boot >"$temporary/boot.log" 2>&1
[ "$($RUNTIME health)" = healthy ] || fail 'Boot did not restore the deployment'
$RUNTIME restart >"$temporary/restart.log" 2>&1
after="$(docker inspect --format '{{.Id}}' octop)"
[ "$before" != "$after" ] || fail 'Restart did not recreate the deployment'
docker exec -i octop python - <<'PY'
from pathlib import Path
assert Path('/data/.octop/acceptance-marker').read_text()=='octop-data-v1\n'
assert Path('/workspace/acceptance-marker').read_text()=='octop-workspace-v1\n'
PY
[ "$(docker inspect --format '{{.Config.User}} {{.HostConfig.ReadonlyRootfs}} {{.HostConfig.Privileged}}' octop)" = '1000:1000 true false' ] || fail 'Container identity or isolation differs'
[ "$(docker inspect --format '{{json .HostConfig.CapDrop}}' octop)" = '["ALL"]' ] || fail 'Capabilities are not dropped'
if docker inspect --format '{{range .Mounts}}{{println .Source}}{{end}}' octop | grep -q /var/run/docker.sock; then fail 'Docker socket mounted'; fi

reject() {
	if "$RUNTIME" upgrade >"$temporary/rejection.log" 2>&1; then fail 'Invalid settings were accepted'; fi
	[ "$(docker inspect --format '{{.Id}}' octop)" = "$after" ] || fail 'Rejection replaced a valid deployment'
	[ "$($RUNTIME health)" = healthy ] || fail 'Rejection stopped a valid deployment'
}
uci -q set 'octop.main.port=18088;touch /tmp/octop-command-injection'
reject
[ ! -e /tmp/octop-command-injection ] || fail 'Command injection executed'
uci -q set "octop.main.port=$port"
uci -q set octop.main.image_profile=unknown
reject
uci -q set "octop.main.image_profile=$profile"
uci -q set octop.main.data_path=/mnt/octop-missing-disk/data
reject
[ ! -e /mnt/octop-missing-disk ] || fail 'Created a path on an absent disk'
uci -q set "octop.main.data_path=$data"
uci -q commit octop

! docker container inspect octop-previous >/dev/null 2>&1 || fail 'Unexpected rollback container before foreign-container test'
image="$(docker inspect --format '{{.Image}}' octop)"
fixture="$(docker create --name octop-previous --label io.istoreos.octop.test=runtime --entrypoint true "$image")"
reject
[ "$(docker inspect --format '{{.Id}}' octop-previous)" = "$fixture" ] || fail 'Foreign container was replaced'
docker rm "$fixture" >/dev/null; fixture=''

flock /etc/octop/lock sleep 4 &
holder=$!
sleep 1
if "$RUNTIME" restart >"$temporary/locked.log" 2>&1; then fail 'Concurrent mutation was accepted'; fi
wait "$holder"
[ "$(docker inspect --format '{{.Id}}' octop)" = "$after" ] || fail 'Concurrent request changed the deployment'
if DOCKER_HOST=unix:///tmp/octop-missing-engine.sock "$RUNTIME" status >"$temporary/no-engine.log" 2>&1; then fail 'Missing engine reported success'; fi
[ "$($RUNTIME status)" = running ] && [ "$($RUNTIME health)" = healthy ] || fail 'Final state differs'
printf 'OCTOP_RUNTIME_ACCEPTANCE=PASS lifecycle persistence paths injection foreign-container mutex unavailable-engine\n'
