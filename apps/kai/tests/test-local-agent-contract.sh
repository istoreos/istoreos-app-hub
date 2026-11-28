#!/bin/sh
set -eu

root="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd -P)"
hub_root="$(CDPATH= cd -- "$root/../.." && pwd -P)"
init="$root/kai/files/kai.init"
launcher="$root/kai/files/kai-engine-launch"
status_view="$hub_root/apps/kaiplus/luci-app-kaiplus/luasrc/view/kaiplus/classic_status.htm"
luci_makefile="$hub_root/apps/kaiplus/luci-app-kaiplus/Makefile"

fail() {
	echo "failed: $*" >&2
	exit 1
}

grep -F 'OPENCODE_CONFIG="${agent_root}/opencode.json"' "$init" >/dev/null ||
	fail "init does not use local OPENCODE_CONFIG"
grep -F 'KAIPLUS_SKILLS_DIR="${managed_skills}"' "$init" >/dev/null ||
	fail "init does not expose the managed OpenCode skills root"
grep -F '/usr/libexec/kai-skills-classic status' "$init" >/dev/null ||
	fail "init does not require a healthy managed skills selection"
grep -F 'KAI_AUTH_MODE="$auth_mode"' "$init" >/dev/null ||
	fail "init does not enable the OpenWrt auth middleware"
grep -F "option 'auth_mode' 'openwrt_luci'" "$root/kai/files/kai.config" >/dev/null ||
	fail "kai does not default to LuCI authentication"
grep -F '+luci-lib-linkeaseauth' "$root/kai/Makefile" >/dev/null ||
	fail "kai does not depend on the shared auth bridge"
if grep -E 'OPENCODE_CWD|/agentconf/(opencode|skills)' "$init" >/dev/null; then
	fail "init still depends on the legacy HTTP/cwd contract"
fi
if grep -E '^[[:space:]]*sleep[[:space:]]' "$init" >/dev/null; then
	fail "init uses a fixed sleep instead of runtime readiness"
fi
respawn_policy_count="$(grep -F -c 'procd_set_param respawn 3600 5 5' "$init" || true)"
[ "$respawn_policy_count" -eq 2 ] ||
	fail "init does not explicitly apply the bounded 3600/5/5 respawn policy to both processes"
session_start_line="$(grep -n '^[[:space:]]*start_kai_engine || return 1' "$init" | cut -d: -f1)"
gateway_start_line="$(grep -n '^[[:space:]]*start_kai_bin$' "$init" | cut -d: -f1)"
cwd_create_line="$(grep -n '^[[:space:]]*mkdir_cwd "${data_dir}/cwd"' "$init" | cut -d: -f1)"
[ -n "$session_start_line" ] && [ -n "$gateway_start_line" ] && [ "$session_start_line" -lt "$gateway_start_line" ] ||
	fail "init does not start the OpenCode provider before kai_bin"
[ -n "$cwd_create_line" ] && [ "$cwd_create_line" -lt "$session_start_line" ] ||
	fail "init does not create runtime directories before starting processes"
grep -F '/usr/libexec/opencode-runtime provider-exec "$data_dir" "$workspace" serve --port 8196 --hostname 127.0.0.1' "$launcher" >/dev/null ||
	fail "launcher does not use the official OpenCode provider contract"
if grep -F '/usr/sbin/kai_session' "$launcher" >/dev/null; then
	fail "launcher still executes the private OpenCode binary"
fi
grep -F '/usr/libexec/opencode-runtime installed' "$init" >/dev/null ||
	fail "init does not fail fast when the official OpenCode runtime is unavailable"
grep -F '/usr/libexec/opencode-runtime provider-prepare "${root}" "${cwd}"' "$init" >/dev/null ||
	fail "init does not prepare an isolated provider profile"
grep -F 'DEPENDS:=+opencode +kai-runtime-tools +kai-agent' "$root/kai/Makefile" >/dev/null ||
	fail "kai does not depend on the official engine and offline tools"
grep -F 'EXTRA_DEPENDS:=opencode (>=2.4.1-$(if $(CONFIG_USE_APK),r)5)' "$root/kai/Makefile" >/dev/null ||
	fail "kai does not require the provider execution contract"
grep -F 'KAI_ENGINE_API=v2' "$init" >/dev/null ||
    fail "init does not select the current engine API"
grep -F 'KAI_ENGINE_PASSWORD_FILE=/var/run/kai/engine-password' "$init" >/dev/null ||
    fail "init does not share a private engine credential path"
grep -F 'export OPENCODE_PASSWORD' "$launcher" >/dev/null ||
    fail "launcher does not authenticate the engine"
grep -F 'URL:=https://github.com/linkease/kai-skills' "$root/kai-agent/Makefile" >/dev/null ||
	fail "kai-agent does not identify the canonical kai-skills repository"
test -f "$root/kai-agent/Makefile" ||
	fail "kai-agent package directory does not match its package name"
grep -F 'local: apps/kai/kai-agent' "$hub_root/syncapps.yaml" >/dev/null ||
	fail "syncapps does not publish kai-agent to the package feed"
grep -F 'local: apps/kai/kai-runtime-tools' "$hub_root/syncapps.yaml" >/dev/null ||
	fail "syncapps does not publish the offline tools package"
if grep -F 'local: apps/kai/kai_session' "$hub_root/syncapps.yaml" >/dev/null; then
	fail "syncapps still publishes the retired private engine"
fi
if grep -F '$(CP) $(PKG_BUILD_DIR)/*' "$root/kai-agent/Makefile" >/dev/null; then
	fail "kai-agent recursively copies OpenWrt package staging directories"
fi
grep -F '$(CP) $(PKG_BUILD_DIR)/agents' "$root/kai-agent/Makefile" >/dev/null ||
	fail "kai-agent does not explicitly install its agents directory"
if grep -F '$(CP) $(PKG_BUILD_DIR)/skills' "$root/kai-agent/Makefile" >/dev/null; then
	fail "kai-agent still installs the legacy skills payload"
fi
jq -e '.skills == null' "$root/kai-agent/files/opencode.json" >/dev/null ||
	fail "kai-agent still configures a private skills directory"
grep -F '+ca-bundle +curl +jq' "$root/kai/Makefile" >/dev/null ||
	fail "kai does not provide managed skills bootstrap prerequisites"
grep -F '$(PKG_BUILD_DIR)/rg.$(PKG_ARCH_kai_runtime_tools)' "$root/kai-runtime-tools/Makefile" >/dev/null ||
	fail "kai-runtime-tools does not install its pinned ripgrep runtime"
if grep -F 'kai_session' "$root/kai-runtime-tools/Makefile" >/dev/null; then
	fail "the offline tools package still contains the private engine"
fi
for package in kai kai-runtime-tools kai-agent; do
	makefile="$root/$package/Makefile"
	grep -E '^PKG_VERSION:=[0-9]+\.[0-9]+\.[0-9]+$' "$makefile" >/dev/null ||
		fail "$package does not pin a release version"
	grep -E '^PKG_HASH:=[a-f0-9]{64}$' "$makefile" >/dev/null ||
		fail "$package does not pin its archive SHA-256"
	grep -F 'https://github.com/istoreos/istoreos-app-hub/releases/download/kai-runtime-v$(PKG_VERSION)/' "$makefile" >/dev/null ||
		fail "$package does not use the iStoreOS KAI runtime release"
done
# Agent assets and offline tools ship independently of the official OpenCode package.
gateway_version="$(sed -n 's/^PKG_VERSION:=//p' "$root/kai/Makefile")"
tools_version="$(sed -n 's/^PKG_VERSION:=//p' "$root/kai-runtime-tools/Makefile")"
[ "$gateway_version" = "$tools_version" ] || fail "kai and runtime tools release versions differ"
grep -F 'url("admin/services/linkease_auth/auth")' "$status_view" >/dev/null ||
	fail "classic KAI launcher does not use the existing auth bridge"
grep -F 'window.location.hostname' "$status_view" >/dev/null ||
	fail "classic KAI launcher does not target the current device"
grep -F "'/apps/kai/'" "$status_view" >/dev/null ||
	fail "classic KAI launcher does not preserve the native server mount"
if grep -F '?id=kai' "$status_view" >/dev/null; then
	fail "classic KAI launcher still depends on a desktop registration"
fi
grep -F '+luci-lib-linkeaseauth' "$luci_makefile" >/dev/null ||
	fail "the classic tab's LuCI package does not directly depend on its auth bridge"
grep -F '+linkease-app-entry' "$luci_makefile" >/dev/null ||
	fail "the classic tab's LuCI package does not directly depend on the shared app entry"
test ! -e "$root/luci-app-kai" ||
	fail "the retired standalone KAI LuCI page is still present"

echo "KAI local Agent runtime contract: PASS"
