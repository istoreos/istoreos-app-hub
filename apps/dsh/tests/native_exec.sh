#!/bin/sh
# M1 test launcher. The production binding/installer is a later milestone.
set -eu
base="$1"
shift
case "$base" in /mnt/*/Configs/DSH-Native-M1-20261201) ;; *) exit 2 ;; esac
test ! -L "$base"
export MISE_RUNTIME_ROOT="$(cat "$base/runtime-root")"
export ISTORE_RUNTIME_HOME="$base/data"
export DSH_HOME="$base/data/.dsh"
export DSH_PERMISSION_MODE=workspace-write
export DSH_TELEMETRY_DISABLED=1
exec /usr/share/mise-runtime/native/bin/exec-user "$(id -u dsh)" "$(id -g dsh)" \
  "$(cat "$base/instance")" --shell -c \
  'export PATH="$1/tools:$PATH"; cd "$1/workspace"; shift; exec "$@"' probe "$base" "$@"
