include $(TOPDIR)/rules.mk

PKG_NAME:=octop
PKG_VERSION:=1.0.3b8
PKG_RELEASE:=1
PKG_LICENSE:=MIT
PKGARCH:=all

include $(INCLUDE_DIR)/package.mk

define Package/octop
  SECTION:=utils
  CATEGORY:=Utilities
  TITLE:=Octop container runtime integration
  URL:=https://github.com/TencentCloud/Octop
  DEPENDS:=@(x86_64||aarch64) +docker +dockerd +curl +ca-bundle +jsonfilter +flock +coreutils-stat +tar +linkease-app-entry
endef

define Package/octop/conffiles
/etc/config/octop
endef

define Build/Configure
endef
define Build/Compile
endef

define Package/octop/postinst
#!/bin/sh
root="$${IPKG_INSTROOT:-}"
legacy="$${root}/usr/share/linkeasefull/desktop-apps.d/40-octop.json"
if [ ! -e "$${legacy}" ] && [ ! -L "$${legacy}" ]; then
  mkdir -p "$${legacy%/*}"
  ln -s /usr/share/octop/octop-plugin.json "$${legacy}" || exit $$?
fi
exit 0
endef

define Package/octop/prerm
#!/bin/sh
if [ -z "$${IPKG_INSTROOT:-}" ]; then
  /etc/init.d/octop stop 2>/dev/null || true
  /usr/libexec/istorec/octop.sh rm 2>/dev/null || true
fi
root="$${IPKG_INSTROOT:-}"
for directory in /usr/share/linkease/apps.d /usr/share/linkeasefull/desktop-apps.d; do
  registration="$${root}$${directory}/40-octop.json"
  if [ "$$(readlink "$${registration}" 2>/dev/null)" = /usr/share/octop/octop-plugin.json ]; then
    rm -f "$${registration}"
  fi
done
rmdir "$${root}/usr/share/linkeasefull/desktop-apps.d" 2>/dev/null || true
exit 0
endef

define Package/octop/install
  $(INSTALL_DIR) $(1)/etc/config $(1)/etc/init.d $(1)/usr/libexec/istorec
  $(INSTALL_DIR) $(1)/usr/share/octop/www $(1)/usr/share/linkease/apps.d
  $(INSTALL_CONF) ./files/octop.config $(1)/etc/config/octop
  $(INSTALL_BIN) ./files/octop.init $(1)/etc/init.d/octop
  $(INSTALL_BIN) ./files/octop.sh $(1)/usr/libexec/istorec/octop.sh
  $(INSTALL_BIN) ./files/octop-runtime.sh $(1)/usr/share/octop/runtime.sh
  $(INSTALL_DATA) ./files/runtime-policy.json $(1)/usr/share/octop/runtime-policy.json
  $(INSTALL_DATA) ./files/octop-plugin.json $(1)/usr/share/octop/octop-plugin.json
  ln -sf /www/luci-static/resources/app-icons/octop.png $(1)/usr/share/octop/www/logo.png
  ln -sf /usr/share/octop/octop-plugin.json $(1)/usr/share/linkease/apps.d/40-octop.json
endef

$(eval $(call BuildPackage,octop))
