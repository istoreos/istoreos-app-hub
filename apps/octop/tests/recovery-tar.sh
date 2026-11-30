#!/bin/sh
set -eu
root="${OCTOP_FAULT_ROOT:?}"
if [ "${1:-}" = -cf ]; then
    for name in octop octop-previous octop-candidate; do
        running="$(/usr/bin/docker inspect --format '{{.State.Running}}' "$name" 2>/dev/null || true)"
        [ "$running" != true ] || { printf 'snapshot-with-writer\n' >> "$root/commands"; exit 91; }
    done
    printf 'snapshot-without-writer\n' >> "$root/commands"
fi
exec "${OCTOP_REAL_TAR:?}" "$@"
