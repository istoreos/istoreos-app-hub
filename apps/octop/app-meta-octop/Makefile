include $(TOPDIR)/rules.mk

PKG_VERSION:=1.0.0
PKG_RELEASE:=1
META_TITLE:=Octop
META_TITLE.en:=Octop
META_DEPENDS:=+octop +luci-app-octop +luci-i18n-octop-zh-cn +docker-deps
META_DESCRIPTION:=Octop 自托管多用户 AI 助手平台，支持会话、Agent、渠道和定时任务，提供精简与完整容器配置。
META_DESCRIPTION.en:=Octop self-hosted multi-user AI assistant with agents, channels and scheduled tasks, available in lite and full container profiles.
META_AUTHOR:=TencentCloud / LinkEase
META_ARCH:=x86_64 aarch64
META_TAGS:=ai docker
META_LUCI_ENTRY:=/cgi-bin/luci/admin/services/octop
META_WEBSITE:=https://github.com/TencentCloud/Octop
META_AUTOCONF:=path enable
META_UCI:=octop

include ../../meta.mk

# call BuildPackage - OpenWrt buildroot signature
