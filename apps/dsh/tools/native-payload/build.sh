#!/bin/bash
# Run on the explicitly selected j2.hk builder. Uses its existing Docker login.
set -euo pipefail
umask 022
directory=$(cd "${1:?new dedicated build directory required}" && pwd)
case "$directory" in /projects/dsh-native-distribution/*) ;; *) exit 2;; esac
cd "$directory"
exec 9>.build.lock
flock -n 9 || exit 2
test ! -e receipt.json
mkdir -p tools cache
node_url=https://nodejs.org/dist/v24.22.1/node-v24.22.1-linux-x64.tar.xz
node_sha=6c172a9ab6718f7b801fb5a7bd486af2ee5e32758086a04b84fcce2aa77095e6
if ! printf '%s  %s\n' "$node_sha" tools/node.tar.xz | sha256sum -c - >/dev/null 2>&1; then
  curl --disable -fL --retry 3 --connect-timeout 15 --max-time 300 "$node_url" -o tools/node.tar.xz
fi
printf '%s  %s\n' "$node_sha" tools/node.tar.xz | sha256sum -c -
mkdir -p tools/node
tar -xJf tools/node.tar.xz -C tools/node --strip-components=1
export PATH="$directory/tools/node/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
test "$(node --version)" = v24.22.1
test "$(npm --version)" = 11.19.1
sha256sum -c input/SHA256SUMS
for arch in amd64 arm64; do
  test "$(df -Pk . | awk 'NR==2{print $4}')" -gt 6291456
  test ! -e "$arch"
  mkdir -p "$arch/app" "$arch/context/payload"
  cp input/package.json input/package-lock.json "$arch/app/"
  cpu=x64; [ "$arch" != arm64 ] || cpu=arm64
  # Install on j2 itself. Native addons already ship target prebuilds; lifecycle
  # scripts are disabled, and target executables are tested on real devices.
  (cd "$arch/app"; npm ci --cpu="$cpu" --os=linux --libc=glibc --omit=dev --ignore-scripts \
    --no-audit --no-fund --cache "$directory/cache/npm") >"$arch/npm-ci.log" 2>&1
  python3 input/pack.py "$directory/$arch/app" "$directory/$arch/context/payload/dsh-native.tar.gz" "$arch" >"$arch/archive-receipt.json"
  cp input/Dockerfile "$arch/context/Dockerfile"
  cp "$arch/archive-receipt.json" "$arch/context/payload/bundle.json"
  (cd "$arch/context/payload"; sha256sum dsh-native.tar.gz bundle.json >SHA256SUMS)
  ref="linkease/dsh-native-deps:0.2.2-rc.5-node24.22.1-${directory##*/}-$arch"
  if docker buildx imagetools inspect --raw "$ref" >"$arch/existing.json" 2>"$arch/existing.err"; then
    echo 'Refusing to replace an existing registry tag' >&2; exit 1
  fi
  grep -Eqi 'not found|manifest_unknown|name_unknown' "$arch/existing.err" || { echo 'Registry preflight failed' >&2; exit 1; }
  docker buildx build --builder hermes-multiarch --platform "linux/$arch" --provenance=false --sbom=false \
    --push --tag "$ref" --metadata-file "$arch/build-metadata.json" "$arch/context" >"$arch/build.log" 2>&1
  digest=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["containerimage.digest"])' "$arch/build-metadata.json")
  printf '%s@%s\n' "${ref%%:*}" "$digest" >"$arch/reference"
  docker buildx imagetools inspect --raw "${ref%%:*}@$digest" >"$arch/manifest.json"
  python3 - "$arch" "$ref" "$digest" <<'PY'
import json, sys, hashlib
from pathlib import Path
directory, tag, digest = sys.argv[1:]
p = Path(directory)
raw = (p/'manifest.json').read_bytes()
assert 'sha256:'+hashlib.sha256(raw).hexdigest() == digest
m = json.loads(raw)
r = json.loads((p/'archive-receipt.json').read_text())
r.update(reference=tag.split(':')[0]+'@'+digest, tag=tag, config_id=m['config']['digest'],
         wire_bytes=sum(x['size'] for x in m['layers']), published=True)
(p/'receipt.json').write_text(json.dumps(r,indent=2)+'\n')
PY
done
python3 - <<'PY'
import json
from pathlib import Path
out={'schema_version':1,'builder':'root@j2.hk','artifacts':{a:json.loads(Path(a+'/receipt.json').read_text()) for a in ('amd64','arm64')}}
Path('receipt.json').write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps(out))
PY
