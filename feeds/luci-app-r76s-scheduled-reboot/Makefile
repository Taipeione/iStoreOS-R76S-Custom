include $(TOPDIR)/rules.mk

PKG_NAME:=luci-app-r76s-scheduled-reboot
PKG_VERSION:=1.0.0
PKG_RELEASE:=2
PKGARCH:=all

include $(INCLUDE_DIR)/package.mk

define Package/luci-app-r76s-scheduled-reboot
  SECTION:=luci
  CATEGORY:=LuCI
  SUBMENU:=3. Applications
  TITLE:=R76S scheduled reboot management
  DEPENDS:=+luci-base +lua +libuci-lua
endef

define Package/luci-app-r76s-scheduled-reboot/description
 LuCI and cron management for an opt-in R76S daily, weekly or monthly reboot schedule.
endef

define Build/Compile
endef

define Package/luci-app-r76s-scheduled-reboot/conffiles
/etc/config/r76s_reboot
endef

define Package/luci-app-r76s-scheduled-reboot/install
	$(INSTALL_DIR) $(1)/etc/config $(1)/etc/init.d
	$(INSTALL_DIR) $(1)/usr/lib/lua/luci/controller
	$(INSTALL_DIR) $(1)/usr/lib/lua/luci/view/r76s_scheduled_reboot
	$(INSTALL_DIR) $(1)/usr/libexec/r76s
	$(INSTALL_DIR) $(1)/usr/share/luci/menu.d
	$(INSTALL_DIR) $(1)/usr/share/rpcd/acl.d
	$(INSTALL_DATA) ./files/root/etc/config/r76s_reboot $(1)/etc/config/r76s_reboot
	$(INSTALL_BIN) ./files/root/etc/init.d/r76s-scheduled-reboot $(1)/etc/init.d/r76s-scheduled-reboot
	$(INSTALL_BIN) ./files/root/usr/libexec/r76s/r76s-scheduled-reboot $(1)/usr/libexec/r76s/r76s-scheduled-reboot
	$(INSTALL_DATA) ./files/controller/r76s_scheduled_reboot.lua $(1)/usr/lib/lua/luci/controller/r76s_scheduled_reboot.lua
	$(INSTALL_DATA) ./files/view/r76s_scheduled_reboot/index.htm $(1)/usr/lib/lua/luci/view/r76s_scheduled_reboot/index.htm
	$(INSTALL_DATA) ./files/root/usr/share/luci/menu.d/r76s-scheduled-reboot.json $(1)/usr/share/luci/menu.d/r76s-scheduled-reboot.json
	$(INSTALL_DATA) ./files/root/usr/share/rpcd/acl.d/luci-app-r76s-scheduled-reboot.json $(1)/usr/share/rpcd/acl.d/luci-app-r76s-scheduled-reboot.json
endef

$(eval $(call BuildPackage,luci-app-r76s-scheduled-reboot))
