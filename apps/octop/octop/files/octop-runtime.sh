#!/bin/sh
set -eu

POLICY=/usr/share/octop/runtime-policy.json
STATE=/etc/octop
JOURNAL=$STATE/transaction
LIVE=octop
PREVIOUS=octop-previous
CANDIDATE=octop-candidate
LOCKED=0
RECOVERING=0

fail() { printf 'octop: %s\n' "$*" >&2; return 1; }
save() { printf '%s\n' "$2" > "$JOURNAL/$1"; }
metadata() { printf '%s\n' "$2" > "$building/$1"; }
saved() { cat "$JOURNAL/$1"; }
phase() {
	printf 'Octop: %s\n' "$1"
	save phase.new "$1"; mv "$JOURNAL/phase.new" "$JOURNAL/phase"; sync
}
uget() { uci -q get "octop.main.$1" 2>/dev/null || true; }
engine() {
	local server
	server="$(docker info --format '{{.ServerVersion}}' 2>/dev/null)" || { fail 'Docker is unavailable'; return 1; }
	# Some Docker CLI builds return zero with empty formatted output when the
	# daemon is unreachable. A valid server version is required as well.
	case "$server" in [0-9]*.[0-9]*.[0-9]*) return 0 ;; *) fail 'Docker is unavailable'; return 1 ;; esac
}
exists() {
	local inspected
	if inspected="$(docker container inspect "$1" 2>&1)"; then return 0; fi
	case "$inspected" in
		*'No such container:'*|*'No such object:'*) return 1 ;;
		*) fail 'Container state could not be verified'; exit 1 ;;
	esac
}
label() { docker inspect --format "{{index .Config.Labels \"io.istoreos.octop.$2\"}}" "$1"; }
owned() { [ "$(label "$1" owner 2>/dev/null)" = octop ]; }
assert_owned() { owned "$1" || fail "Refusing foreign container: $1"; }
running() {
	local active
	active="$(docker inspect --format '{{.State.Running}}' "$1")" || { fail 'Writer state could not be verified'; exit 1; }
	case "$active" in true) return 0 ;; false) return 1 ;; *) fail 'Unknown writer state'; exit 1 ;; esac
}
remove_owned() { if exists "$1"; then assert_owned "$1" || return 1; docker rm -f "$1" >/dev/null; fi; }
valid_port() { case "$1" in ''|*[!0-9]*) return 1 ;; esac; [ "${#1}" -le 5 ] && [ "$1" -ge 1024 ] && [ "$1" -le 65535 ]; }
validate_path() {
	case "$1" in /mnt/*/*) ;; *) fail 'Use a dedicated directory below a mounted disk'; return 1 ;; esac
	case "$1" in *[!A-Za-z0-9_./-]*|*//*|*/../*|*/..|*/./*|*/.|*/) fail 'Invalid storage path'; return 1 ;; esac
	local rest current part disk
	rest="${1#/}"; current=''
	while [ -n "$rest" ]; do
		part="${rest%%/*}"; current="$current/$part"
		[ ! -L "$current" ] || { fail 'Storage path contains a symbolic link'; return 1; }
		[ ! -e "$current" ] || [ -d "$current" ] || { fail 'Storage parent is not a directory'; return 1; }
		case "$rest" in */*) rest="${rest#*/}" ;; *) rest='' ;; esac
	done
	disk="${1#/mnt/}"; disk="/mnt/${disk%%/*}"
	mountpoint -q "$disk" || fail 'Storage disk is not mounted'
}
private_directory() {
	if [ -e "$1" ] || [ -L "$1" ]; then
		[ -d "$1" ] && [ ! -L "$1" ] && [ "$(stat -c '%u %a' "$1")" = '0 700' ] || { fail 'Manager directory must be root-owned and private'; return 1; }
	else (umask 077; mkdir "$1"); fi
}
load_config() {
	profile="$(uget image_profile)"; [ -n "$profile" ] || profile=lite
	case "$profile" in lite|full) ;; *) fail 'Unknown runtime profile'; return 1 ;; esac
	case "$(uname -m)" in x86_64) arch=x86_64 ;; aarch64) arch=aarch64 ;; *) fail 'Unsupported architecture'; return 1 ;; esac
	port="$(uget port)"; valid_port "$port" || { fail 'Use a port between 1024 and 65535'; return 1; }
	data="$(uget data_path)"; workspace="$(uget workspace_path)"
	validate_path "$data"; validate_path "$workspace"
	case "$data/" in "$workspace/"*) fail 'Data and workspace paths overlap'; return 1 ;; esac
	case "$workspace/" in "$data/"*) fail 'Data and workspace paths overlap'; return 1 ;; esac
	image="$(jsonfilter -i "$POLICY" -e "@.images.$profile.$arch.reference")"
	config="$(jsonfilter -i "$POLICY" -e "@.images.$profile.$arch.config_digest")"
	mirror="$(jsonfilter -i "$POLICY" -e "@.images.$profile.$arch.mirror_reference")"
	[ "${#config}" = 71 ] && [ "${config#sha256:}" != "$config" ] || { fail 'Invalid image policy'; return 1; }
	version="$(jsonfilter -i "$POLICY" -e '@.version')"
}
lock() {
	[ "$(id -u)" = 0 ] || { fail 'Administrator access required'; return 1; }
	private_directory "$STATE"
	[ ! -L "$STATE/lock" ] || { fail 'Invalid lock file'; return 1; }
	exec 9>"$STATE/lock"
	flock -n 9 || { fail 'Another Octop operation is active'; return 1; }
	LOCKED=1
	trap 'exit 130' INT TERM HUP
	trap finish EXIT
	recover
}
prepare_directory() {
	if [ -e "$1" ]; then
		[ "$(stat -c '%u' "$1")" = 1000 ] || { fail 'Existing directory must already belong to UID 1000'; return 1; }
	else mkdir -p "$1"; chown 1000:1000 "$1"; chmod 0700 "$1"; fi
}
prepare_full_home() {
	validate_path "$data/desktop-home"; prepare_directory "$data/desktop-home"
	validate_path "$data/desktop-home/panel"; prepare_directory "$data/desktop-home/panel"
	# The upstream image has no passwd entry for UID 1000. A real session D-Bus
	# needs that identity. Preserve the verified image's accounts and add only
	# our non-root identity in root-owned, read-only container bind files.
	identity="$STATE/identity-$arch-${config#sha256:}"
	private_directory "$identity"
	if [ ! -f "$identity/ready" ]; then
		local kind
		for kind in passwd group; do
			docker run --rm --network none --user 1000:1000 --read-only --cap-drop ALL \
				--security-opt no-new-privileges --memory 64m --pids-limit 32 \
				--label io.istoreos.octop.helper=identity --entrypoint cat "$config" "/etc/$kind" > "$identity/$kind.new"
			if ! awk -F: '$3 == 1000 {found=1} END {exit !found}' "$identity/$kind.new"; then
				if [ "$kind" = passwd ]; then printf 'octop:x:1000:1000:Octop:/root:/bin/sh\n' >> "$identity/$kind.new"
				else printf 'octop:x:1000:\n' >> "$identity/$kind.new"; fi
			fi
			chmod 0644 "$identity/$kind.new"; mv "$identity/$kind.new" "$identity/$kind"
		done
		printf 'ready\n' > "$identity/ready"; sync
	fi
}
validate_container_paths() {
	local live_data live_workspace
	live_data="$(label "$1" data)"; live_workspace="$(label "$1" workspace)"
	validate_path "$live_data"; validate_path "$live_workspace"
	if [ "$(label "$1" profile)" = full ]; then
		validate_path "$live_data/desktop-home"
		validate_path "$live_data/desktop-home/panel"
	fi
}
free_kib() { df -Pk "$1" | awk 'END {print $4}'; }
existing_parent() {
	local path="$1"
	while [ ! -d "$path" ]; do path="${path%/*}"; done
	printf '%s\n' "$path"
}
recovery_space_preflight() {
	local dp wp ds=0 ws=0 need
	dp="$(existing_parent "$data")"; wp="$(existing_parent "$workspace")"
	[ ! -d "$data" ] || ds="$(du -sk "$data" | awk '{print $1}')"
	[ ! -d "$workspace" ] || ws="$(du -sk "$workspace" | awk '{print $1}')"
	if [ "$(stat -c '%d' "$dp")" = "$(stat -c '%d' "$wp")" ]; then
		need=$((2 * (ds + ws) + 131072))
		[ "$(free_kib "$dp")" -gt "$need" ] || { fail 'Insufficient recovery space before stopping service'; return 1; }
	else
		[ "$(free_kib "$dp")" -gt "$((2 * ds + 65536))" ] \
			&& [ "$(free_kib "$wp")" -gt "$((2 * ws + 65536))" ] \
			|| { fail 'Insufficient recovery space before stopping service'; return 1; }
	fi
}
preflight() {
	engine; load_config
	if exists "$LIVE"; then
		assert_owned "$LIVE"
		[ "$(label "$LIVE" data)" = "$data" ] && [ "$(label "$LIVE" workspace)" = "$workspace" ] || { fail 'Remove the container, keeping data, before selecting different storage'; return 1; }
	else
		local available minimum=524288
		[ "$profile" != full ] || minimum=1048576
		available="$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)"
		[ "${available:-0}" -ge "$minimum" ] || { fail 'Insufficient available memory'; return 1; }
	fi
	for name in "$PREVIOUS" "$CANDIDATE"; do ! exists "$name" || { fail "Unexpected deployment container: $name"; return 1; }; done
	if netstat -ltn 2>/dev/null | awk -v p=":$port" '$4 ~ (p "$") {found=1} END {exit !found}'; then
		exists "$LIVE" && [ "$(label "$LIVE" port)" = "$port" ] || { fail 'The requested port is occupied'; return 1; }
	fi
}
pull_image() {
	local actual root need=4194304
	actual="$(docker image inspect --format '{{.Id}}' "$config" 2>/dev/null || true)"
	[ "$actual" != "$config" ] || return 0
	root="$(docker info --format '{{.DockerRootDir}}')"
	[ "$profile" != full ] || need=8388608
	[ "$(free_kib "$root")" -ge "$need" ] || { fail 'Insufficient Docker storage'; return 1; }
	printf 'Downloading verified %s image\n' "$profile"
	if ! timeout -k 10 900 docker pull "$image"; then
		printf 'Trying the documented mirror with mandatory content verification\n'
		timeout -k 10 900 docker pull "$mirror"
	fi
	actual="$(docker image inspect --format '{{.Id}}' "$config" 2>/dev/null || true)"
	[ "$actual" = "$config" ] || fail 'Image configuration digest mismatch'
}
backup_directory() {
	local path="$1" destination="$2" required
	private_directory "${destination%/*}"; private_directory "$destination"
	required="$(du -sk "$path" | awk '{print $1}')"
	[ "$(free_kib "$destination")" -gt "$((2 * required + 65536))" ] || { fail 'Insufficient recovery space'; return 1; }
	tar -cf "$destination/data.tar.new" -C "$path" .
	mv "$destination/data.tar.new" "$destination/data.tar"
	(cd "$destination" && sha256sum data.tar > SHA256SUMS)
}
restore_directory() {
	local path="$1" backup="$2"
	validate_path "$path"
	[ -f "$backup/SHA256SUMS" ] && [ ! -L "$backup/SHA256SUMS" ] || { fail 'Recovery checksum missing'; return 1; }
	(cd "$backup" && sha256sum -c SHA256SUMS >/dev/null)
	if [ ! -f "$backup/restored.ready" ]; then
		[ ! -L "$backup/restored" ] || return 1
		[ ! -e "$backup/restored" ] || rm -rf "$backup/restored"
		mkdir "$backup/restored"
		tar -xf "$backup/data.tar" -C "$backup/restored"
		printf 'ready\n' > "$backup/restored.ready"; sync
	fi
	if [ -d "$backup/restored" ]; then
		if [ -e "$path" ]; then
			[ ! -e "$backup/failed" ] || { fail 'Ambiguous recovery directories'; return 1; }
			mv "$path" "$backup/failed"
		fi
		mv "$backup/restored" "$path"
	fi
	[ -d "$path" ] || fail 'Recovery directory missing'
}
recover() {
	[ ! -L "$JOURNAL" ] || { fail 'Invalid transaction journal'; return 1; }
	[ -d "$JOURNAL" ] || return 0
	[ "$(stat -c '%u %a' "$JOURNAL")" = '0 700' ] || return 1
	local stage old_present
	stage="$(saved phase)"; old_present="$(saved old_present)"
	case "$stage" in
		committed) remove_owned "$PREVIOUS"; mv "$JOURNAL" "$STATE/committed-$(date +%s)-$$"; return 0 ;;
		prepared|stopping|snapshotting|snapshot-ready|candidate|committing|restoring) ;;
		*) fail 'Unknown transaction phase; recovery point preserved'; return 1 ;;
	esac
	RECOVERING=1; engine
	printf 'Recovering the previous Octop deployment\n' >&2
	remove_owned "$CANDIDATE"
	if exists "$LIVE"; then
		assert_owned "$LIVE"
		if exists "$PREVIOUS" || [ "$old_present" = 0 ]; then remove_owned "$LIVE"; else docker stop -t 30 "$LIVE" >/dev/null; fi
	fi
	case "$stage" in candidate|committing|restoring)
		phase restoring
		restore_directory "$(saved data)" "$(saved backup_data)"
		restore_directory "$(saved workspace)" "$(saved backup_workspace)" ;;
	esac
	if exists "$PREVIOUS"; then
		assert_owned "$PREVIOUS"; ! exists "$LIVE" || return 1
		docker rename "$PREVIOUS" "$LIVE"
	fi
	if [ "$old_present" = 1 ]; then
		for key in port image_profile data_path workspace_path enabled; do uci -q set "octop.main.$key=$(saved "old_$key")"; done
		uci -q set "octop.main.runtime_port=$(saved old_port)"; uci -q commit octop
		assert_owned "$LIVE"
		if [ "$(saved old_running)" = true ]; then validate_container_paths "$LIVE"; docker start "$LIVE" >/dev/null; fi
	fi
	mv "$JOURNAL" "$STATE/recovered-$(date +%s)-$$"
	RECOVERING=0
}
finish() {
	local code=$?
	trap - EXIT INT TERM HUP
	if [ "$LOCKED" = 1 ] && [ "$RECOVERING" = 0 ] && [ -d "$JOURNAL" ]; then
		# Keep recovery outside an OR/if condition: ash disables errexit inside
		# functions evaluated as conditions, which could continue after failure.
		recover
	fi
	exit "$code"
}
wait_healthy() {
	local count=0 health state
	while [ "$count" -lt 120 ]; do
		state="$(docker inspect --format '{{.State.Status}}' "$1")"
		health="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$1")"
		case "$state" in exited|dead) fail 'Candidate exited before becoming healthy'; return 1 ;; esac
		if [ "$health" = healthy ] && curl --noproxy '*' -fsS --max-time 3 "http://127.0.0.1:$port/api/health" >/dev/null; then return 0; fi
		sleep 2; count=$((count + 1))
	done
	fail 'Health check timed out'
}
create_candidate() {
	# Recheck after the old writer has stopped: a writable nested home must not
	# turn into a symlink between preflight and Docker resolving its bind source.
	validate_path "$data"; validate_path "$workspace"
	if [ "$profile" = full ]; then validate_path "$data/desktop-home"; validate_path "$data/desktop-home/panel"; fi
	# Upstream desktop helpers explicitly use /root. Keep the process non-root
	# and the image read-only; only this instance-owned home is writable.
	set -- --env HOME=/data
	if [ "$profile" = full ]; then
		set -- --env HOME=/root --mount "type=bind,src=$data/desktop-home,dst=/root" \
			--mount "type=bind,src=$data/desktop-home/panel,dst=/opt/octop-desktop/panel" \
			--mount "type=bind,src=$identity/passwd,dst=/etc/passwd,readonly" \
			--mount "type=bind,src=$identity/group,dst=/etc/group,readonly"
	fi
	docker run -d --name "$CANDIDATE" --label io.istoreos.octop.owner=octop \
		--label "io.istoreos.octop.profile=$profile" --label "io.istoreos.octop.port=$port" \
		--label "io.istoreos.octop.data=$data" --label "io.istoreos.octop.workspace=$workspace" \
		--label "io.istoreos.octop.version=$version" \
		--user 1000:1000 --read-only --cap-drop ALL --security-opt no-new-privileges \
		--init --memory 1g --memory-swap 1g --pids-limit 512 --ulimit nofile=65535:65535 --shm-size 1g \
		--log-driver json-file --log-opt max-size=10m --log-opt max-file=3 \
		--tmpfs /tmp:rw,nosuid,nodev,mode=1777,size=256m \
		--tmpfs /run:rw,nosuid,nodev,uid=1000,gid=1000,size=16m \
		--tmpfs /data:rw,nosuid,nodev,uid=1000,gid=1000,mode=0700,size=16m \
		--env OCTOP_HOME=/data/.octop --env BROWSER_USE_NO_SANDBOX=1 \
		--env OCTOP_DEFAULT_TIMEZONE="$(uci -q get system.@system[0].zonename 2>/dev/null || printf Asia/Shanghai)" \
		--publish "$port:8088" --mount "type=bind,src=$data,dst=/data/.octop" \
		--mount "type=bind,src=$workspace,dst=/workspace" "$@" "$config" >/dev/null
}
deploy() {
	lock; preflight; pull_image
	recovery_space_preflight
	prepare_directory "$data"; prepare_directory "$workspace"
	if [ "$profile" = full ]; then prepare_full_home; fi
	local token building old_present=0 old_running=false desired old_enabled=0
	token="$(cat /proc/sys/kernel/random/uuid)"; building="$STATE/preparing-$token"
	desired="$(uget enabled)"; [ "$desired" = 1 ] || desired=0
	case "$1" in install|restart) desired=1 ;; esac
	private_directory "$building"
	metadata data "$data"; metadata workspace "$workspace"
	metadata backup_data "$data-octop-backups/$token"; metadata backup_workspace "$workspace-octop-backups/$token"
	if exists "$LIVE"; then
		old_present=1; if running "$LIVE"; then old_running=true; fi
		metadata old_port "$(label "$LIVE" port)"; metadata old_image_profile "$(label "$LIVE" profile)"
		metadata old_data_path "$(label "$LIVE" data)"; metadata old_workspace_path "$(label "$LIVE" workspace)"
		[ "$(docker inspect --format '{{.HostConfig.RestartPolicy.Name}}' "$LIVE")" != unless-stopped ] || old_enabled=1
		metadata old_enabled "$old_enabled"
	fi
	metadata old_present "$old_present"; metadata old_running "$old_running"; metadata phase prepared
	sync; mv "$building" "$JOURNAL"
	phase stopping
	if [ "$old_present" = 1 ]; then
		docker stop -t 30 "$LIVE" >/dev/null
		! running "$LIVE" || { fail 'Old writer is still running'; return 1; }
		docker rename "$LIVE" "$PREVIOUS"
	fi
	phase snapshotting
	backup_directory "$data" "$(saved backup_data)"; backup_directory "$workspace" "$(saved backup_workspace)"
	phase snapshot-ready; phase candidate
	create_candidate; wait_healthy "$CANDIDATE"
	if [ "$desired" = 0 ]; then docker stop -t 30 "$CANDIDATE" >/dev/null; fi
	phase committing
	docker rename "$CANDIDATE" "$LIVE"
	if [ "$desired" = 1 ]; then docker update --restart unless-stopped "$LIVE" >/dev/null; else docker update --restart no "$LIVE" >/dev/null; fi
	uci -q set "octop.main.enabled=$desired"; uci -q set "octop.main.runtime_port=$port"; uci -q commit octop
	phase committed; remove_owned "$PREVIOUS"
	mv "$JOURNAL" "$STATE/committed-$token"
	printf 'Octop %s %s deployment committed; enabled=%s\n' "$version" "$profile" "$desired"
}
do_status() {
	engine || return 1
	if ! exists "$LIVE"; then printf 'uninstalled\n'; return 0; fi
	assert_owned "$LIVE" || return 1
	docker inspect --format '{{.State.Status}}' "$LIVE"
}
do_port() {
	engine; exists "$LIVE" || return 0; assert_owned "$LIVE"
	local values found='' host value extra
	values="$(docker inspect --format '{{range (index .NetworkSettings.Ports "8088/tcp")}}{{printf "%s %s\n" .HostIp .HostPort}}{{end}}' "$LIVE")"
	while read -r host value extra; do
		[ -n "$host$value$extra" ] || continue
		[ -z "$extra" ] && valid_port "$value" || return 1
		case "$host" in 0.0.0.0|::) ;; *) continue ;; esac
		[ -z "$found" ] || [ "$found" = "$value" ] || return 1
		found="$value"
	done <<EOF
$values
EOF
	[ -z "$found" ] || printf '%s\n' "$found"
}
start_live() {
	assert_owned "$LIVE"
	port="$(label "$LIVE" port)"; valid_port "$port"
	validate_container_paths "$LIVE"
	docker start "$LIVE" >/dev/null; wait_healthy "$LIVE"
	docker update --restart unless-stopped "$LIVE" >/dev/null
	uci -q set octop.main.enabled=1; uci -q commit octop
}
service_action() {
	lock; engine
	if ! exists "$LIVE"; then [ "$1" != start ] || fail 'Octop is not installed'; return; fi
	assert_owned "$LIVE"
	case "$1" in
		start) start_live ;;
		stop)
			docker update --restart no "$LIVE" >/dev/null; docker stop -t 30 "$LIVE" >/dev/null
			uci -q set octop.main.enabled=0; uci -q commit octop ;;
		halt) docker stop -t 30 "$LIVE" >/dev/null ;;
		rm) remove_owned "$LIVE"; uci -q set octop.main.enabled=0; uci -q commit octop ;;
	esac
}
boot() {
	[ "$(uget enabled)" = 1 ] || return 0
	local count=0 ready=0
	while [ "$count" -lt 60 ]; do
		if engine >/dev/null 2>&1; then
			if [ -d "$JOURNAL" ]; then
				if validate_path "$(saved data)" >/dev/null 2>&1 && validate_path "$(saved workspace)" >/dev/null 2>&1; then ready=1; fi
			elif exists "$LIVE" && owned "$LIVE" \
				&& validate_path "$(label "$LIVE" data)" >/dev/null 2>&1 \
				&& validate_path "$(label "$LIVE" workspace)" >/dev/null 2>&1; then ready=1; fi
			if [ "$ready" = 1 ]; then
				lock
				[ "$(uget enabled)" = 1 ] || return 0
				start_live; return
			fi
		fi
		sleep 2; count=$((count + 1))
	done
	fail 'Docker or installed storage did not become ready'
}

[ "$#" = 1 ] || { fail 'Expected exactly one action'; exit 1; }
case "$1" in
	install|upgrade|restart) deploy "$1" ;;
	start|stop|halt|rm) service_action "$1" ;;
	boot) boot ;;
	status) do_status ;;
	health) engine; if exists "$LIVE"; then assert_owned "$LIVE"; docker inspect --format '{{if .State.Running}}{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}{{else}}{{.State.Status}}{{end}}' "$LIVE"; else printf 'uninstalled\n'; fi ;;
	port) do_port ;;
	profile) load_config; printf '%s\n' "$profile" ;;
	image) load_config; printf '%s\n' "$image" ;;
	version) jsonfilter -i "$POLICY" -e '@.version' ;;
	wizard-password)
		[ "$(id -u)" = 0 ] || exit 1
		engine; exists "$LIVE"; assert_owned "$LIVE"; running "$LIVE"
		docker exec "$LIVE" python -c '
import json
from pathlib import Path
from urllib.request import urlopen
from octop.infra.setup.password_file import read_password
with urlopen("http://127.0.0.1:8088/api/setup/status", timeout=5) as response:
    status = json.load(response)
assert status["setup_required"] and status["wizard_password_required"], "Setup is closed"
password = read_password(Path("/data/.octop"))
assert password and len(password) <= 200, "Setup password unavailable"
print(json.dumps({"password": password}))
' ;;
	diagnostics)
		diagnostic_state="$(do_status)" || exit 1
		printf 'state=%s\n' "$diagnostic_state"
		if [ -d "$JOURNAL" ]; then printf 'recovery=pending\n'; fi
		if exists "$LIVE"; then assert_owned "$LIVE"; printf 'profile=%s\nversion=%s\nimage=%s\nport=%s\n' \
			"$(label "$LIVE" profile)" "$(label "$LIVE" version)" "$(docker inspect --format '{{.Image}}' "$LIVE")" "$(do_port)"
			printf 'oom_killed=%s\n' "$(docker inspect --format '{{.State.OOMKilled}}' "$LIVE")"
		fi ;;
	*) fail 'Unknown action'; exit 1 ;;
esac
