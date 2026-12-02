#!/bin/sh
# Run the actual Node child entry inside the same read-only root pattern as PTC.
# SDK metadata never becomes writable, while the selected workspace stays usable.
set -eu
base="$(uci -q get dsh.@main[0].native_base_dir)"
work="$(uci -q get dsh.@main[0].workspace_path)"
lua /usr/share/dsh/native/runtime.lua run "$base/current/runtime.json" "$base/data" "$work" \
  --shell -c 'export PATH="$3:$PATH"; exec bwrap --ro-bind / / --bind "$1" "$1" --dev /dev --proc /proc --chdir "$1" "$2" -e '\''const fs=require("node:fs"),cp=require("node:child_process"),assert=require("node:assert/strict");assert(process.getuid()>0);fs.writeFileSync("unified-confined-node.txt","confined");for(const node of [process.execPath,"node"])assert.equal(cp.execFileSync(node,["-e","process.stdout.write(String(process.getuid()))"],{encoding:"utf8"}),String(process.getuid()));assert.throws(()=>fs.writeFileSync("/etc/dsh-outside-probe","blocked"));console.log(JSON.stringify({confined_node:true,nested_node:true,path_node:true,workspace_write:true,outside_write_denied:true,uid:process.getuid()}));'\''' \
  probe "$work" "$base/current/node-launch" "$base/current/bin"
