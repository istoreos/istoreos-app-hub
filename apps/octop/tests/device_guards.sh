#!/bin/sh
set -eu
RUNTIME=/usr/libexec/istorec/octop.sh
data="$(uci -q get octop.main.data_path)"
workspace="$(uci -q get octop.main.workspace_path)"
case "$data" in /mnt/*/Configs/octop-acceptance-*/M2/data) ;; *) exit 1 ;; esac
temporary="$(mktemp -d /tmp/octop-guards.XXXXXX)"
link="${workspace%/*}/workspace-link"
before="$(docker inspect --format '{{.Id}}' octop)"
cleanup() {
	uci -q set "octop.main.workspace_path=$workspace"; uci -q commit octop
	[ ! -L "$link" ] || rm "$link"
	rm -rf "$temporary"
}
trap cleanup EXIT
reject() {
	if "$RUNTIME" upgrade >"$temporary/rejection.log" 2>&1; then echo 'Invalid storage accepted' >&2; exit 1; fi
	[ "$(docker inspect --format '{{.Id}}' octop)" = "$before" ]
	[ "$($RUNTIME health)" = healthy ]
}
[ ! -e "$link" ] && [ ! -L "$link" ]
ln -s "$workspace" "$link"
uci -q set "octop.main.workspace_path=$link"
reject
uci -q set "octop.main.workspace_path=$data/nested"
reject
[ ! -e "$data/nested" ]
uci -q set "octop.main.workspace_path=$workspace"; uci -q commit octop

# A cache miss plus a full disk must fail before pulling or stopping anything.
cat > "$temporary/docker" <<'SH'
#!/bin/sh
if [ "${1:-}" = image ] && [ "${2:-}" = inspect ]; then exit 1; fi
if [ "${1:-}" = pull ]; then echo 'Unexpected pull after space rejection' >&2; exit 90; fi
exec /usr/bin/docker "$@"
SH
cat > "$temporary/df" <<'SH'
#!/bin/sh
printf 'Filesystem 1024-blocks Used Available Capacity Mounted\nfixture 1 1 0 100%% /mnt/test\n'
SH
chmod 755 "$temporary/docker" "$temporary/df"
if PATH="$temporary:$PATH" "$RUNTIME" upgrade >"$temporary/space.log" 2>&1; then echo 'Full disk accepted' >&2; exit 1; fi
grep -q 'Insufficient Docker storage' "$temporary/space.log"
[ "$(docker inspect --format '{{.Id}}' octop)" = "$before" ]
[ "$($RUNTIME health)" = healthy ]
printf 'OCTOP_GUARDS=PASS symlink overlap missing-space original-deployment-preserved\n'
