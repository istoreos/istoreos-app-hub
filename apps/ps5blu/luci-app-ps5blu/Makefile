include $(TOPDIR)/rules.mk
PKG_NAME:=luci-app-ps5blu
PKG_VERSION:=1.3.6
PKG_RELEASE:=1
PKG_LICENSE:=MIT
PKG_MAINTAINER:=lzq960605
# 禁止 OpenWrt 的 RSTRIP 处理打包进去的 PS5 ELF（pldmgr 被 strip 后 elfldr 加载会崩溃/BrokenPipe）
RSTRIP:=true
include $(INCLUDE_DIR)/package.mk
define Package/luci-app-ps5blu
  SECTION:=luci
  CATEGORY:=LuCI
  SUBMENU:=3. Applications
  TITLE:=PS5 Blu-Point 开机自动越狱 (DHCPv6 RCE, FW 2.00-13.60)
  DEPENDS:=+luci-base +python3-light +python3-logging +python3-codecs
  PKGARCH:=all
endef
define Package/luci-app-ps5blu/description
  PS5 Blu-Point 中文管理界面：使能后路由器开机自动对 PS5 13.60 发起 DHCPv6 预认证 RCE 并完成 relapse 内核越狱。
endef
define Package/luci-app-ps5blu/conffiles
/etc/config/ps5blu
endef

define Package/luci-app-ps5blu/postinst
#!/bin/sh
root="$${IPKG_INSTROOT:-}"
link="$${root}/usr/share/linkeasefull/desktop-apps.d/20-ps5blu.json"
if [ ! -e "$${link}" ] && [ ! -L "$${link}" ]; then
	mkdir -p "$${root}/usr/share/linkeasefull/desktop-apps.d"
	ln -s /usr/share/ps5blu/ps5blu-plugin.json "$${link}" || true
fi
[ -n "$${root}" ] && exit 0
# 升级后若服务原为启用状态：清旧标记并重启，避免旧 daemon 被覆盖退出后无人重新武装
if [ "$$(uci -q get ps5blu.main.enabled)" = "1" ]; then
	echo "ps5blu: package upgraded, restarting service..."
	rm -f /var/run/ps5blu.fused /var/run/ps5blu.done /var/run/ps5blu.pushfail /tmp/ps5blu.log
	/etc/init.d/ps5blu stop >/dev/null 2>&1
	sleep 1
	rmdir /var/run/ps5blu.lock 2>/dev/null
	/etc/init.d/ps5blu start
fi
exit 0
endef

define Package/luci-app-ps5blu/prerm
#!/bin/sh
root="$${IPKG_INSTROOT:-}"
link="$${root}/usr/share/linkeasefull/desktop-apps.d/20-ps5blu.json"
if [ -L "$${link}" ] && readlink "$${link}" | grep -qx /usr/share/ps5blu/ps5blu-plugin.json; then
	rm -f "$${link}"
fi
[ -n "$${root}" ] && exit 0
[ -x /usr/libexec/ps5blu/ps5blu-updateblock.sh ] && /usr/libexec/ps5blu/ps5blu-updateblock.sh remove >/dev/null 2>&1
exit 0
endef

define Build/Compile
endef
define Package/luci-app-ps5blu/install
	$(CP) ./root/* $(1)/
	$(INSTALL_DIR) $(1)/usr/libexec/ps5blu
	$(CP) ./payload/. $(1)/usr/libexec/ps5blu/
	chmod +x $(1)/etc/init.d/ps5blu $(1)/usr/libexec/ps5blu/ps5blu-daemon.sh $(1)/usr/libexec/ps5blu/ps5blu-run.sh $(1)/usr/libexec/ps5blu/ps5blu-updateblock.sh $(1)/etc/init.d/ps5blu-dnsblock
endef
$(eval $(call BuildPackage,luci-app-ps5blu))