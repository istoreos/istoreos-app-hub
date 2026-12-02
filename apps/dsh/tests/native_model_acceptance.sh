#!/bin/sh
# A temporary provider .env arrives on stdin. Never print or persist it in evidence.
set -eu
base="$(uci -q get 'dsh.@main[0].native_base_dir')"
work="$(uci -q get 'dsh.@main[0].workspace_path' || true)"; work="${work:-$base/workspace}"
[ ! -e "$base/data/.env" ] || { echo 'Refusing to replace existing credentials' >&2; exit 1; }
trap 'rm -f "$base/data/.env"' EXIT HUP INT TERM
umask 077
cat >"$base/data/.env"
chown dsh:dsh "$base/data/.env"
lua /usr/share/dsh/native/runtime.lua run "$base/current/runtime.json" "$base/data" "$work" \
  --shell -c 'set -a; . "$HOME/.env"; set +a; exec node "$@"' model "$base/current/app/node_modules/@deepseek-ai/dsh/lib/bin.js" \
  --profile headless --patch /usr/share/dsh/tests/kaiplus-provider.patch.yml --json \
  --permission-mode workspace-write --approval-policy never \
  'Use bash to write exactly DSH_M3_MODEL_20261202 followed by a newline to m3-model.txt in the current workspace. Use bash to read it back. Only after both tools succeed, reply DSH_M3_OK.' \
  >"$base/log/m3-model.jsonl" 2>&1
[ "$(cat "$work/m3-model.txt")" = DSH_M3_MODEL_20261202 ]
grep -q DSH_M3_OK "$base/log/m3-model.jsonl"
printf '{"model_and_file_tools":true}\n'
