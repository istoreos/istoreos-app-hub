# SPDX-License-Identifier: MIT
include $(TOPDIR)/rules.mk

PKG_VERSION:=0.1.0_beta8
PKG_RELEASE:=1
META_TITLE:=Honk
META_AUTHOR:=daeuniverse (Honk), jimohuaxue (iStoreOS)
META_DESCRIPTION:=基于 eBPF 的透明代理与分流工具，提供 LuCI 和 Doona 管理界面。仅适用于内置 BTF 的 iStoreOS 25.12，默认不启动。
META_DESCRIPTION.en:=eBPF transparent proxy and routing with LuCI and Doona. Requires iStoreOS 25.12 with kernel BTF. Disabled by default.
META_ARCH:=x86_64 aarch64
META_TAGS:=network service
META_DEPENDS:=+honk
META_LUCI_ENTRY:=/cgi-bin/luci/admin/services/honk
META_WEBSITE:=https://github.com/daeuniverse/honk
META_TUTORIAL:=https://github.com/istoreos/istoreos-app-hub/tree/main/apps/honk

include ../../meta.mk
# call BuildPackage - OpenWrt buildroot signature
