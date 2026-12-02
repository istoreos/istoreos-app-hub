#!/bin/sh
# Exercise the installed manifest reconciler in a private mount namespace.
set -eu
fixture="$(mktemp -d /tmp/dsh-entry-test.XXXXXX)"
trap 'rm -rf "$fixture"' EXIT HUP INT TERM
cp /usr/share/dsh/dsh-plugin.json "$fixture/dsh-plugin.json"
cp /tmp/dsh-unified-entry.lua "$fixture/entry.lua"
bwrap --ro-bind / / --bind "$fixture" /usr/share/dsh --dev /dev --proc /proc \
  /bin/sh -ec '
    lua /usr/share/dsh/entry.lua legacy
    lua -e '\''local j=require("luci.jsonc").parse(require("nixio.fs").readfile("/usr/share/dsh/dsh-plugin.json"));assert(j.id=="dsh"and j.backend==nil and j.desktop.target.port.default==13080)'\''
    lua /usr/share/dsh/entry.lua apps
    lua -e '\''local j=require("luci.jsonc").parse(require("nixio.fs").readfile("/usr/share/dsh/dsh-plugin.json"));assert(j.id=="dsh"and j.backend.proxyMode=="app-base"and j.backend.pathMode=="preserve"and j.backend.values.externalPortEnabled.default==false)'\''
  '
printf '{"legacy_entry":true,"mounted_entry":true,"single_manifest":true}\n'
