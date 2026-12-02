#!/bin/sh
# M1-only adapter for a distro bwrap binary using the existing private GNU loader.
# The production dependency remains the separately packaged OpenWrt bubblewrap.
set -eu
base="$(dirname "$(dirname "$(readlink -f "$0")")")"
root="$(cat "$base/runtime-root")"
instance="$(cat "$base/instance")"
library="$(jsonfilter -i "$root/environments/$instance/receipt.json" -e '@.library')"
test -n "$library"
exec "$root/libraries/$library/ld.so" --library-path "$base/tools/lib:$root/libraries/$library" "$base/tools/bwrap.real" "$@"
