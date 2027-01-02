# This is free software, licensed under the Apache License, Version 2.0 .
#
# BestNav 的 iStore 商店元数据包。
#
# 本包只是「商品卡」：负责在 iStore 里展示条目、声明依赖、记录 Lucy 入口。
# 真正的界面与容器编排在 luci-app-bestnav 里（见 META_DEPENDS）。
#
# ★ 依赖 docker-deps 是官方规定的 Docker 类应用写法，不可省略：
#   它会在安装时自动引导安装 docker / docker-compose，避免用户手动装。
#
# 参考：linkease/openwrt-app-meta 官方样例（app-meta-openwebui / app-meta-immich）

include $(TOPDIR)/rules.mk

PKG_NAME:=app-meta-bestnav
PKG_VERSION:=2.6.0
PKG_RELEASE:=1

META_TITLE:=BestNav
META_TITLE.en:=BestNav
META_DEPENDS:=+luci-app-bestnav +luci-i18n-bestnav-zh-cn +docker-deps
META_DESCRIPTION:=现代化自托管导航仪表盘：智能自动发现应用、七套界面模板、自定义信息流与每日简报、搜索引擎色点快切、SSL 检测与 Docker 管理。默认腾讯云 TCR 源（失败自动回退 Docker Hub winchtester/bestnav:2.6.0）。
META_DESCRIPTION.en:=Modern self-hosted NAS dashboard with Smart Auto-Discovery, seven UI templates, Feeds & Daily Brief, color-dot search quick-switch, SSL checks and Docker management. Uses Tencent Cloud TCR by default with Docker Hub fallback (winchtester/bestnav:2.6.0).
META_AUTHOR:=bestu
META_ARCH:=x86_64 aarch64
META_TAGS:=net tools docker
META_LUCI_ENTRY:=/cgi-bin/luci/admin/services/bestnav
META_WEBSITE:=https://nav.bestu.top
META_TUTORIAL:=https://nav.bestu.top/docs/install
META_AUTOCONF:=path enable
META_UCI:=bestnav

include ../../meta.mk

# call BuildPackage - OpenWrt buildroot signature
