#!/bin/sh
set -eu
base="$(uci -q get 'dsh.@main[0].native_base_dir')"
case "$base" in /mnt/*/Configs/DSH-Native-Acceptance-20261201) ;; *) exit 2;; esac
helper=/usr/libexec/istorec/dsh-native.sh
out="$base/log/snapshot-acceptance.jsonl"
: >"$out"
ok() { printf '{"check":"%s","ok":true}\n' "$1" | tee -a "$out"; }
"$helper" start
printf 'before\n' >"$base/data/snapshot-test-marker"
printf 'before\n' >"$base/workspace/snapshot-test-marker"
# A sparse file must keep its logical length and holes through backup/restore.
dd if=/dev/zero of="$base/workspace/snapshot-test-sparse" bs=1 count=1 seek=8388608 2>/dev/null
original="$(readlink "$base/current")"
"$helper" upgrade >"$base/log/test-snapshot-upgrade.log" 2>&1
current="$(readlink "$base/current")"
[ "$current" != "$original" ]
snapshot="before-${current#releases/}"
test -f "$base/backups/$snapshot/complete"
printf 'after\n' >"$base/data/snapshot-test-marker"
printf 'after\n' >"$base/workspace/snapshot-test-marker"
saved="$base/log/snapshot-sha.saved"
cp "$base/backups/$snapshot/data.sha256" "$saved"
cleanup() { [ ! -f "$saved" ] || mv "$saved" "$base/backups/$snapshot/data.sha256"; }
trap cleanup EXIT HUP INT TERM
printf '%064d\n' 0 >"$base/backups/$snapshot/data.sha256"
if "$helper" rollback >"$base/log/test-bad-snapshot.log" 2>&1; then exit 1; fi
cleanup
[ "$(readlink "$base/current")" = "$current" ]
[ "$(cat "$base/data/snapshot-test-marker")" = after ]
[ "$(cat "$base/workspace/snapshot-test-marker")" = after ]
"$helper" health
ok bad-snapshot-sha-preserves-current-program-data-and-service
"$helper" rollback >"$base/log/test-sized-snapshot-rollback.log" 2>&1
[ "$(readlink "$base/current")" = "$original" ]
[ "$(cat "$base/data/snapshot-test-marker")" = before ]
[ "$(cat "$base/workspace/snapshot-test-marker")" = before ]
[ "$(stat -c %s "$base/workspace/snapshot-test-sparse")" = 8388609 ]
[ "$(du -k "$base/workspace/snapshot-test-sparse" | awk '{print $1}')" -lt 1024 ]
"$helper" health
ok sized-snapshot-restores-data-workspace-and-sparse-file
"$helper" stop
test ! -d "$base/transaction"
mkdir "$base/transaction"; chmod 700 "$base/transaction"
printf 'stopping\n' >"$base/transaction/phase"
readlink "$base/current" >"$base/transaction/old-current"
readlink "$base/previous" >"$base/transaction/old-previous"
printf '1\n' >"$base/transaction/was-running"
pending="interrupted-snapshot-$$"
printf '%s\n' "$pending" >"$base/transaction/pending-snapshot"
mkdir "$base/backups/$pending"
printf 'partial\n' >"$base/backups/$pending/data.tar.gz.part"
"$helper" recover >"$base/log/test-snapshot-recovery.log" 2>&1
[ ! -d "$base/backups/$pending" ] && [ ! -d "$base/transaction" ]
[ "$(cat "$base/data/snapshot-test-marker")" = before ]
"$helper" health
ok interrupted-partial-snapshot-reclaimed-before-service-restart
rm -f "$base/workspace/snapshot-test-sparse"
