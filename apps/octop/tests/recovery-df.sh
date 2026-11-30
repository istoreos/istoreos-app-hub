#!/bin/sh
set -eu
if [ "$(cat "${OCTOP_FAULT_ROOT:?}/mode")" = space ]; then
    printf 'Filesystem 1024-blocks Used Available Capacity Mounted\nfixture 1 1 0 100%% /mnt/test\n'
    exit 0
fi
exec "${OCTOP_REAL_DF:?}" "$@"
