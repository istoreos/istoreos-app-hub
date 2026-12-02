#!/bin/sh
# Fault injection on a dedicated acceptance instance, after candidate smoke.
set -eu
base="$(uci -q get 'dsh.@main[0].native_base_dir')"
case "$base" in /mnt/*/Configs/DSH-Native-Acceptance-20261201) ;; *) exit 2;; esac
share=/usr/share/dsh/native
helper=/usr/libexec/istorec/dsh-native.sh
[ ! -e "$share/core.real.cjs" ]
original="$(readlink "$base/current")"
cp "$share/core.cjs" "$share/core.real.cjs"
cleanup() { cp "$share/core.real.cjs" "$share/core.cjs"; rm "$share/core.real.cjs"; }
trap cleanup EXIT HUP INT TERM
cat >"$share/core.cjs" <<'JS'
const fs=require('node:fs'),path=require('node:path');
if(fs.existsSync(path.join(path.dirname(process.argv[2]),'activation-failure-test')))throw new Error('Injected candidate activation failure');
require('./core.real.cjs');
JS
"$helper" upgrade >"$base/log/test-activation-failure.log" 2>&1 & installer=$!
i=0
while [ "$i" -lt 60 ] && [ ! -f "$base/transaction/candidate" ]; do sleep 1; i=$((i+1)); done
candidate="$(cat "$base/transaction/candidate")"
case "$candidate" in releases/*) ;; *) exit 1;; esac
i=0
while [ "$i" -lt 60 ] && [ ! -d "$base/$candidate" ]; do sleep 1; i=$((i+1)); done
touch "$base/$candidate/activation-failure-test"
if wait "$installer"; then echo 'Expected activation failure' >&2; exit 1; fi
[ "$(readlink "$base/current")" = "$original" ]
[ ! -e "$base/$candidate" ]
[ ! -d "$base/transaction" ]
"$helper" health
[ "$(cat "$base/data/transaction-marker")" = before-upgrade ]
[ "$(cat "$base/workspace/transaction-marker")" = before-upgrade ]
printf '{"check":"activated-health-failure-restores-program-data-and-service","ok":true}\n' | tee "$base/log/activation-failure-acceptance.json"
