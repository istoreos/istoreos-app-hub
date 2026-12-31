# SPDX-License-Identifier: GPL-3.0-only
include $(TOPDIR)/rules.mk

PKG_NAME:=honk
PKG_VERSION:=0.1.0_beta8
PKG_RELEASE:=1
PKG_LICENSE:=GPL-3.0-only
PKG_BUILD_DEPENDS:=luci-base/host

# Official static musl build with embedded eBPF, Doona and Doona Lite.
HONK_TAG:=v0.1.0-beta.8
ifeq ($(ARCH),aarch64)
  PKG_HASH:=059d86d444758e4dd2aa5840a55de3523be7fc1a887e27bfebf572a2771db8a8
else ifeq ($(ARCH),x86_64)
  PKG_HASH:=20d785a786d5ddef52feed1b465cea7f0bc9cbbc5f5d650433e5078cbc1a979d
endif
PKG_SOURCE:=honk-core-$(HONK_TAG)-$(ARCH)-unknown-linux-musl-full.tar.gz
PKG_SOURCE_URL:=https://github.com/daeuniverse/honk/releases/download/$(HONK_TAG)

include $(INCLUDE_DIR)/package.mk

HONK_FEED_REV:=dc6714316c6a56522da8395e6c18e6122541954e
HONK_FEED_FILE:=openwrt-packages-$(HONK_FEED_REV).tar.gz

define Download/honk-feed
  FILE:=$(HONK_FEED_FILE)
  URL:=https://codeload.github.com/daeuniverse/openwrt-packages/tar.gz
  URL_FILE:=$(HONK_FEED_REV)
  HASH:=fbb0854fd75a069555bdfabb80e7fc70e0a4a85e1e9b757cc10c5b397292aef5
endef
$(eval $(call Download,honk-feed))

define Package/honk
  SECTION:=net
  CATEGORY:=Network
  TITLE:=Honk transparent proxy with LuCI and Doona
  URL:=https://github.com/daeuniverse/honk
  DEPENDS:=@(x86_64||aarch64) @USE_APK +luci-base +rpcd +ca-bundle \
    +kmod-veth +kmod-sched-core +kmod-sched-bpf +kmod-nf-conntrack \
    +kmod-nft-core +kmod-nft-queue +kmod-nfnetlink-queue \
    +v2ray-geoip +v2ray-geosite
  CONFLICTS:=honk-istore luci-app-honk
endef

define Package/honk/conffiles
/etc/config/honk
/etc/honk/config.dae
endef

define Build/Prepare
	$(TAR) -xzf $(DL_DIR)/$(PKG_SOURCE) --strip-components=1 -C $(PKG_BUILD_DIR)
	$(TAR) -xzf $(DL_DIR)/$(HONK_FEED_FILE) --strip-components=1 -C $(PKG_BUILD_DIR)
	$(Build/Patch)
endef

define Build/Configure
endef

define Build/Compile
	$(SED) 's/@HONK_VERSION@/$(HONK_TAG)/g' $(HONK_LUCI)/htdocs/luci-static/resources/view/honk/main.js
	po2lmo $(PKG_BUILD_DIR)/luci-lib-daeuniverse/po/zh_Hans/daeuniverse.po $(PKG_BUILD_DIR)/honk.zh-cn.lmo
endef

HONK_LUCI:=$(PKG_BUILD_DIR)/luci-app-honk
HONK_FILES:=$(PKG_BUILD_DIR)/honk/files

define Package/honk/install
	$(INSTALL_DIR) $(1)/usr/bin $(1)/usr/share/licenses/honk
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/honk-core $(1)/usr/bin/honk-core
	$(INSTALL_DATA) $(PKG_BUILD_DIR)/LICENSE $(1)/usr/share/licenses/honk/
	$(CP) $(PKG_BUILD_DIR)/doona $(PKG_BUILD_DIR)/doona-lite $(1)/usr/share/licenses/honk/
	$(INSTALL_DIR) $(1)/etc/init.d $(1)/etc/config $(1)/etc/honk $(1)/lib/upgrade/keep.d
	$(INSTALL_BIN) $(HONK_FILES)/honk.init $(1)/etc/init.d/honk
	$(INSTALL_CONF) $(HONK_FILES)/honk.config $(1)/etc/config/honk
	$(INSTALL_CONF) $(HONK_FILES)/config.dae $(1)/etc/honk/config.dae
	printf '%s\n' /etc/honk/data/ > $(1)/lib/upgrade/keep.d/honk
	$(INSTALL_DIR) $(1)/usr/share/honk $(1)/usr/share/linkease/apps.d
	$(LN) ../v2ray/geoip.dat $(1)/usr/share/honk/geoip.dat
	$(LN) ../v2ray/geosite.dat $(1)/usr/share/honk/geosite.dat
	$(INSTALL_DATA) ./files/honk-plugin.json $(1)/usr/share/honk/
	$(LN) /www/luci-static/resources/app-icons/honk.png $(1)/usr/share/honk/logo.png
	$(LN) /usr/share/honk/honk-plugin.json $(1)/usr/share/linkease/apps.d/30-honk.json
	$(CP) $(HONK_LUCI)/root/. $(1)/
	$(INSTALL_DIR) $(1)/www $(1)/usr/lib/lua/luci/i18n
	$(CP) $(HONK_LUCI)/htdocs/. $(1)/www/
	$(INSTALL_DATA) $(PKG_BUILD_DIR)/luci-lib-daeuniverse/htdocs/luci-static/resources/daeuniverse/service.js \
		$(1)/www/luci-static/resources/honk/service.js
	$(INSTALL_DATA) $(PKG_BUILD_DIR)/honk.zh-cn.lmo $(1)/usr/lib/lua/luci/i18n/
endef

define Package/honk/postinst
#!/bin/sh
[ "$${IPKG_NO_SCRIPT}" != 1 ] || exit 0
dir="$${IPKG_INSTROOT}/usr/share/linkeasefull/desktop-apps.d"
link="$$dir/30-honk.json"
if [ ! -e "$$link" ] && [ ! -L "$$link" ]; then
	mkdir -p "$$dir" && ln -s /usr/share/honk/honk-plugin.json "$$link" || exit 1
fi
[ -z "$${IPKG_INSTROOT}" ] || exit 0
rm -f /tmp/luci-indexcache /tmp/luci-indexcache.*
[ ! -x /etc/init.d/rpcd ] || /etc/init.d/rpcd reload
exit 0
endef

define Package/honk/postrm
#!/bin/sh
[ "$${IPKG_NO_SCRIPT}" != 1 ] && [ "$${PKG_UPGRADE}" != 1 ] || exit 0
link="$${IPKG_INSTROOT}/usr/share/linkeasefull/desktop-apps.d/30-honk.json"
if [ "$$(readlink "$$link" 2>/dev/null)" = /usr/share/honk/honk-plugin.json ]; then
	rm -f "$$link"
fi
[ -z "$${IPKG_INSTROOT}" ] || exit 0
rm -f /tmp/luci-indexcache /tmp/luci-indexcache.*
[ ! -x /etc/init.d/rpcd ] || /etc/init.d/rpcd reload
exit 0
endef

$(eval $(call BuildPackage,honk))
