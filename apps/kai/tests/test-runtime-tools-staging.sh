#!/bin/sh
set -eu

root="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd -P)"
archive="${1:?usage: test-runtime-tools-staging.sh ARCHIVE}"
version="$(sed -n 's/^PKG_VERSION:=//p' "$root/kai-runtime-tools/Makefile")"
scratch="$(mktemp -d "${TMPDIR:-/tmp}/kai-runtime-tools-staging.XXXXXX")"
trap 'rm -rf "$scratch"' EXIT HUP INT TERM
mkdir -p "$scratch/sdk/include" "$scratch/build" "$scratch/install"
: >"$scratch/sdk/rules.mk"
: >"$scratch/sdk/include/package.mk"
tar -xzf "$archive" -C "$scratch/build"

cat >"$scratch/stage.mk" <<'MAKE'
include $(KAI_TOOLS_MAKEFILE)
.PHONY: stage
stage:
	$(call Package/kai-runtime-tools/install,$(STAGING_ROOT))
MAKE
make --no-print-directory -f "$scratch/stage.mk" stage \
  TOPDIR="$scratch/sdk" INCLUDE_DIR="$scratch/sdk/include" \
  BUILD_DIR="$scratch/build" STAGING_ROOT="$scratch/install" \
  ARCH=x86_64 KAI_TOOLS_MAKEFILE="$root/kai-runtime-tools/Makefile" \
  'INSTALL_DIR=mkdir -p' 'INSTALL_BIN=install -m 0755'

rg="$scratch/install/usr/sbin/rg"
test -x "$rg"
"$rg" --version | grep -F 'ripgrep 15.2.0' >/dev/null
if tar -tzf "$archive" | grep -E '(^|/)(opencode|kai_session)([./]|$)' >/dev/null; then
	echo "failed: offline tools archive contains an OpenCode engine" >&2
	exit 1
fi
printf 'KAI runtime tools staging: PASS (version=%s)\n' "$version"
