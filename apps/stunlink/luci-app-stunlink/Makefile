#
# Lucky STUN 助手 - LuCI 应用
#
# This is free software, licensed under the MIT License.
#

include $(TOPDIR)/rules.mk

PKG_VERSION:=1.4.19
PKG_RELEASE:=1
PKG_MAINTAINER:=清蒸牛仔裤
PKG_LICENSE:=MIT

LUCI_TITLE:=Lucky STUN 助手 - STUN 内网穿透 / 动态域名 / Web 服务一键配置
LUCI_DESCRIPTION:=基于 Lucky 的 STUN 穿透助手，提供 STUN 规则与 Web 服务链接查看、一键 STUN 配置、GeoCN 省级白名单、备份恢复等功能。界面在 LuCI 服务菜单右侧内嵌显示，服务仅监听 127.0.0.1，经 /cgi-bin/stunlink/ 同源反代访问。
LUCI_DEPENDS:=+python3-light
LUCI_PKGARCH:=all

define Package/luci-app-stunlink/conffiles
/etc/config/stunlink
endef

define Package/luci-app-stunlink/postinst
#!/bin/sh
[ -n "$${IPKG_INSTROOT}" ] || {
	mkdir -p /usr/share/stunlink/www
	if [ -f /www/luci-static/resources/app-icons/stunlink.png ]; then
		ln -sf /www/luci-static/resources/app-icons/stunlink.png /usr/share/stunlink/www/logo.png
	fi
	rm -f /tmp/luci-indexcache /tmp/luci-indexcache.* 2>/dev/null
	rm -rf /tmp/luci-modulecache/ 2>/dev/null
}
exit 0
endef

define Package/luci-app-stunlink/prerm
#!/bin/sh
[ -n "$${IPKG_INSTROOT}" ] || {
	rm -f /usr/share/stunlink/www/logo.png 2>/dev/null
}
exit 0
endef

define Package/luci-app-stunlink/postrm
#!/bin/sh
[ -n "$${IPKG_INSTROOT}" ] || {
	rm -f /tmp/luci-indexcache /tmp/luci-indexcache.* 2>/dev/null
	rm -rf /tmp/luci-modulecache/ 2>/dev/null
}
exit 0
endef

include $(TOPDIR)/feeds/luci/luci.mk

# call BuildPackage - OpenWrt buildroot signature
