#
# Copyright (C) 2026 LinkEase Contributors
#
# This is free software, licensed under the GNU General Public License v3.
#

include $(TOPDIR)/rules.mk

PKG_NAME:=dsh
PKG_VERSION:=0.2.1
PKG_RELEASE:=4
PKGARCH:=all

include $(INCLUDE_DIR)/package.mk

define Package/dsh
	SECTION:=utils
	CATEGORY:=Utilities
	TITLE:=DeepSeek Harness Native and Docker integration
	URL:=https://github.com/deepseek-ai/deepseek-harness
	DEPENDS:=@(x86_64||aarch64) +docker +dockerd +ca-bundle +linkease-app-entry +mise-runtime +bubblewrap +curl +tar +jsonfilter +flock +coreutils-timeout +coreutils-stat +git +git-http +libstdcpp +libatomic
	EXTRA_DEPENDS:=mise-runtime (>=0.1.1-$(if $(CONFIG_USE_APK),r)4), bubblewrap (>=0.13.1-$(if $(CONFIG_USE_APK),r)1)
endef

define Package/dsh/description
  Runs pinned Standard Native or existing Docker profiles on an authenticated
  Web port. Data, workspaces and shared runtime remain on persistent storage.
endef

define Package/dsh/conffiles
/etc/config/dsh
endef

define Package/dsh/postinst
#!/bin/sh
root="$${IPKG_INSTROOT:-}"
legacy="$${root}/usr/share/linkeasefull/desktop-apps.d/39-dsh.json"
if [ ! -e "$${legacy}" ] && [ ! -L "$${legacy}" ]; then
	mkdir -p "$${legacy%/*}"
	ln -s /usr/share/dsh/dsh-plugin.json "$${legacy}" || exit $$?
fi
if [ -z "$${IPKG_INSTROOT:-}" ]; then
	/etc/uci-defaults/99-dsh-native || exit $$?
	if [ -f /etc/dsh/package-was-running ]; then
		/usr/libexec/istorec/dsh.sh switch "$$(uci -q get 'dsh.@main[0].backend')" || exit $$?
		rm -f /etc/dsh/package-was-running
	fi
fi
exit 0
endef

define Package/dsh/prerm
#!/bin/sh
if [ -z "$${IPKG_INSTROOT:-}" ]; then
	if [ "$${1:-}" = upgrade ]; then
		if [ "$$(/usr/libexec/istorec/dsh.sh status 2>/dev/null)" = running ]; then
			mkdir -p /etc/dsh; chmod 700 /etc/dsh; touch /etc/dsh/package-was-running
		fi
		if ! /usr/libexec/istorec/dsh.sh stop; then rm -f /etc/dsh/package-was-running; exit 1; fi
	else
		/etc/init.d/dsh disable 2>/dev/null || true
		/etc/init.d/dsh-native disable 2>/dev/null || true
		/usr/libexec/istorec/dsh.sh rm 2>/dev/null || true
	fi
fi
root="$${IPKG_INSTROOT:-}"
for directory in /usr/share/linkease/apps.d /usr/share/linkeasefull/desktop-apps.d; do
	registration="$${root}$${directory}/39-dsh.json"
	if [ "$$(readlink "$${registration}" 2>/dev/null)" = "/usr/share/dsh/dsh-plugin.json" ]; then
		rm -f "$${registration}"
	fi
done
rmdir "$${root}/usr/share/linkeasefull/desktop-apps.d" 2>/dev/null || true
exit 0
endef

define Build/Configure
endef

define Build/Compile
endef

define Package/dsh/install
	$(INSTALL_DIR) $(1)/etc/config $(1)/etc/init.d $(1)/etc/uci-defaults $(1)/usr/libexec/istorec $(1)/usr/share/dsh/www $(1)/usr/share/dsh/native $(1)/usr/share/linkease/apps.d
	$(INSTALL_CONF) ./files/dsh.config $(1)/etc/config/dsh
	$(INSTALL_BIN) ./files/dsh.init $(1)/etc/init.d/dsh
	$(INSTALL_BIN) ./files/dsh.sh $(1)/usr/libexec/istorec/dsh.sh
	$(INSTALL_BIN) ./files/dsh-docker.sh $(1)/usr/libexec/istorec/dsh-docker.sh
	$(INSTALL_BIN) ./files/dsh-native.sh $(1)/usr/libexec/istorec/dsh-native.sh
	$(INSTALL_BIN) ./files/dsh-native.init $(1)/etc/init.d/dsh-native
	$(INSTALL_BIN) ./files/dsh-native.defaults $(1)/etc/uci-defaults/99-dsh-native
	$(INSTALL_DATA) ./files/native/* $(1)/usr/share/dsh/native/
	$(INSTALL_DATA) ./files/advanced.Caddyfile $(1)/usr/share/dsh/advanced.Caddyfile
	$(INSTALL_DATA) ./files/dsh-plugin.json $(1)/usr/share/dsh/dsh-plugin.json
	$(INSTALL_DATA) ./files/logo.svg $(1)/usr/share/dsh/www/logo.svg
	ln -sf /usr/share/dsh/dsh-plugin.json $(1)/usr/share/linkease/apps.d/39-dsh.json
endef

$(eval $(call BuildPackage,dsh))
