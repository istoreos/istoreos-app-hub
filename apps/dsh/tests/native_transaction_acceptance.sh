#!/bin/sh
# Destructive only within a dedicated, already installed acceptance instance.
set -eu
helper=/usr/libexec/istorec/dsh-native.sh
base="$(uci -q get 'dsh.@main[0].native_base_dir')"
case "$base" in /mnt/*/Configs/DSH-Native-Acceptance-20261201) ;; *) echo 'Dedicated acceptance base required' >&2; exit 2;; esac
share=/usr/share/dsh/native
original="$(readlink "$base/current")"
results="$base/log/transaction-acceptance.jsonl"
: >"$results"
ok() { printf '{"check":"%s","ok":true}\n' "$1" | tee -a "$results"; }
unchanged() { [ "$(readlink "$base/current")" = "$original" ]; "$helper" health; }
cleanup() {
	[ ! -f /tmp/dsh-m2-lock-sha.saved ] || mv /tmp/dsh-m2-lock-sha.saved "$share/package-lock.sha256"
	[ ! -f /tmp/dsh-m2-smoke.saved ] || mv /tmp/dsh-m2-smoke.saved "$share/smoke.cjs"
	[ ! -f /tmp/dsh-m2-payload-policy.saved ] || mv /tmp/dsh-m2-payload-policy.saved "$share/payload-policy.json"
}
trap cleanup EXIT HUP INT TERM
"$helper" start
printf 'before-upgrade\n' >"$base/data/transaction-marker"
printf 'before-upgrade\n' >"$base/workspace/transaction-marker"
chown dsh:dsh "$base/data/transaction-marker" "$base/workspace/transaction-marker"
"$helper" upgrade >"$base/log/test-upgrade.log" 2>&1
[ "$(readlink "$base/current")" != "$original" ]
[ "$(readlink "$base/previous")" = "$original" ]
"$helper" health; ok upgrade-and-previous-retained
printf 'after-upgrade\n' >"$base/data/transaction-marker"
printf 'after-upgrade\n' >"$base/workspace/transaction-marker"
"$helper" rollback >"$base/log/test-rollback.log" 2>&1
unchanged
[ "$(cat "$base/data/transaction-marker")" = before-upgrade ]
[ "$(cat "$base/workspace/transaction-marker")" = before-upgrade ]
ok rollback-restores-program-data-and-workspace

cp "$share/package-lock.sha256" /tmp/dsh-m2-lock-sha.saved
printf '%064d\n' 0 >"$share/package-lock.sha256"
if "$helper" upgrade >"$base/log/test-hash.log" 2>&1; then exit 1; fi
mv /tmp/dsh-m2-lock-sha.saved "$share/package-lock.sha256"
unchanged; ok bad-lock-fails-with-old-service-preserved

cp "$share/payload-policy.json" /tmp/dsh-m2-payload-policy.saved
# Replace only immutable references, keeping valid shapes and the true lock.
lua - "$share/payload-policy.json" <<'LUA'
local json=require('luci.jsonc');local p=arg[1];local f=assert(io.open(p));local v=json.parse(f:read('*a'));f:close()
for _,a in pairs(v.artifacts)do a.reference='linkease/dsh-native-deps@sha256:'..string.rep('f',64)end
f=assert(io.open(p,'w'));f:write(json.stringify(v));f:close()
LUA
if "$helper" upgrade >"$base/log/test-download.log" 2>&1; then exit 1; fi
mv /tmp/dsh-m2-payload-policy.saved "$share/payload-policy.json"
unchanged; ok unavailable-download-fails-with-old-service-preserved

cp "$share/payload-policy.json" /tmp/dsh-m2-payload-policy.saved
lua - "$share/payload-policy.json" <<'LUA'
local json=require('luci.jsonc');local p=arg[1];local f=assert(io.open(p));local v=json.parse(f:read('*a'));f:close()
for _,a in pairs(v.artifacts)do a.archive_sha256=string.rep('0',64)end
f=assert(io.open(p,'w'));f:write(json.stringify(v));f:close()
LUA
if "$helper" upgrade >"$base/log/test-payload-hash.log" 2>&1; then exit 1; fi
mv /tmp/dsh-m2-payload-policy.saved "$share/payload-policy.json"
unchanged; ok bad-payload-hash-preserves-live-data

cp "$share/smoke.cjs" /tmp/dsh-m2-smoke.saved
printf 'throw new Error("candidate-health-fault")\n' >"$share/smoke.cjs"
if "$helper" upgrade >"$base/log/test-candidate-health.log" 2>&1; then exit 1; fi
mv /tmp/dsh-m2-smoke.saved "$share/smoke.cjs"
unchanged; ok candidate-health-failure-preserves-live-data

flock /var/lock/dsh-native.lock -c 'sleep 5' & locker=$!
sleep 1
if "$helper" upgrade >"$base/log/test-concurrency.log" 2>&1; then kill "$locker"; exit 1; fi
wait "$locker"
unchanged; ok concurrent-operation-rejected

"$helper" upgrade >"$base/log/test-interruption.log" 2>&1 & installer=$!
i=0
while [ "$i" -lt 60 ] && [ ! -f "$base/transaction/child.pid" ]; do sleep 1; i=$((i+1)); done
[ -f "$base/transaction/child.pid" ]
kill -KILL "$installer"
wait "$installer" 2>/dev/null || true
"$helper" recover >"$base/log/test-recovery.log" 2>&1
[ ! -d "$base/transaction" ]
unchanged; ok killed-installer-recovers-with-old-service-preserved

"$helper" stop
"$helper" remove >"$base/log/test-remove.log" 2>&1
[ ! -e "$base/current" ] && [ ! -L "$base/current" ]
[ "$(cat "$base/data/transaction-marker")" = before-upgrade ]
[ "$(cat "$base/workspace/transaction-marker")" = before-upgrade ]
[ -d "$(jsonfilter -i "$base/$original/runtime.json" -e '@.storage_root')/environments" ]
ok removal-preserves-data-workspace-and-shared-runtime
# Restore the accepted pointer for subsequent milestones; retained releases are
# deliberately not deleted by uninstall, so no network access is necessary.
ln -s "$original" "$base/current"
"$helper" start
ok reactivation-offline
