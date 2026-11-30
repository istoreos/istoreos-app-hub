include $(TOPDIR)/rules.mk

LUCI_TITLE:=LuCI support for Octop
LUCI_PKGARCH:=all
PKG_VERSION:=1.0.0
PKG_RELEASE:=1
LUCI_DEPENDS:=+octop +luci-compat +luci-lib-taskd +luci-lib-linkeaseauth +linkease-app-entry +lsblk +zoneinfo-asia
LUCI_MINIFY_CSS:=0
LUCI_MINIFY_JS:=0

define Package/luci-app-octop/postrm
#!/bin/sh
rm -f /tmp/luci-indexcache /tmp/luci-indexcache.*
exit 0
endef

include $(TOPDIR)/feeds/luci/luci.mk

# call BuildPackage - OpenWrt buildroot signature
