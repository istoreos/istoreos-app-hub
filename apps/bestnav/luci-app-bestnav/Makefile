# BestNav 的 iStore 入口包（LuCI 界面 + 容器生命周期）
#
# ★ 这是 OpenWrt 软件包的 Makefile，走 feeds/luci 的 luci.mk。
#   与之配套的商店条目是 app-meta-bestnav（另一张 Makefile，见 ../app-meta-bestnav）。
#
# ★ 本包不含任何 BestNav 二进制，只有脚本与界面：
#   业务本体跑在容器里（多架构镜像由 registry manifest 自动匹配），
#   因此 PKGARCH 必须是 all —— 全架构共用同一个 ipk。
#
# ★ 目录约定（luci.mk 自动收集，不要手写 install 段）：
#   luasrc/            → /usr/lib/lua/luci/
#   root/              → /（含 /etc/config、/etc/init.d、/usr/libexec/istorec）
#   po/<lang>/         → luci-i18n-bestnav-<lang> 独立语言包
#
# ★ 放置位置：feeds/luci/applications/luci-app-bestnav/
#   （luci.mk 的 include 路径依此推算，放错目录会报 luci.mk not found）

include $(TOPDIR)/rules.mk

PKG_VERSION:=2.6.0
PKG_RELEASE:=1

PKG_LICENSE:=Apache-2.0
PKG_MAINTAINER:=bestu <support@bestu.top>

LUCI_TITLE:=BestNav - self-hosted navigation dashboard (Docker)
LUCI_DESCRIPTION:=LuCI page and container lifecycle for BestNav running in Docker.
LUCI_DEPENDS:=+luci-base +luci-compat +docker
LUCI_PKGARCH:=all
LUCI_MAINTAINER:=bestu <support@bestu.top>
LUCI_URL:=https://nav.bestu.top

define Package/luci-app-bestnav/conffiles
/etc/config/bestnav
endef

# 安装后启用 init.d；开机启动由 /etc/init.d/bestnav 负责（内部会等 Docker 就绪）。
# 与 build-ipk.py 的 POSTINST/PRERM 保持一致。
define Package/luci-app-bestnav/postinst
#!/bin/sh
[ -n "$${IPKG_INSTROOT}" ] || {
	/etc/init.d/bestnav enable
	rm -f /tmp/luci-indexcache.*
	rm -rf /tmp/luci-modulecache/
	/etc/init.d/rpcd reload 2>/dev/null
}
exit 0
endef

define Package/luci-app-bestnav/prerm
#!/bin/sh
[ -n "$${IPKG_INSTROOT}" ] || /etc/init.d/bestnav disable
exit 0
endef

include $(TOPDIR)/feeds/luci/luci.mk

# call BuildPackage - OpenWrt buildroot signature
