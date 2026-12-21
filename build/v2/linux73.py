"""Stage the R76S-only Linux port in a clean, pinned OpenWrt checkout."""
from pathlib import Path
import json
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
LOCK = json.loads((ROOT/'config/r76s-v2-sources.lock.json').read_text())
PORT = LOCK['linux']
# Ordered OpenWrt deltas. Do not replay 6.12 SoC/DTS backports over native 7.3.
PATCHES = {
    'generic/pending': '205 600 610 630 640 641 655 670 671 683 690 700 731',
    'generic/hack': '205 249 253 600 610 645 650 661 820 910 911 920',
    'rockchip/patches': '136',
}


def change(path, before, after):
    text = path.read_text()
    if text.count(before) != 1:
        raise ValueError(f'{path}: unexpected upstream context for {before!r}')
    path.write_text(text.replace(before, after))


def stage_revision(ow):
    # The upstream revision drives base-files APK versioning. Use VERSION_CODE
    # only in the visible release fields and Rockchip sysupgrade metadata.
    etc = ow/'package/base-files/files/etc'
    change(etc/'openwrt_release',"DISTRIB_REVISION='%R'","DISTRIB_REVISION='%C'")
    change(etc.parent/'usr/lib/os-release','BUILD_ID="%R"','BUILD_ID="%C"')
    path = ow/'include/image-commands.mk'
    text, marker, tail = path.read_text().partition('define Build/append-metadata')
    old = '"revision": "$(call json_quote,$(REVISION))"'
    if not marker or text.count(old)!=1 or 'metadata_json =' not in text:
        raise ValueError("unexpected fwtool metadata template")
    path.write_text(text.replace(old,old.replace('$(REVISION)','$(VERSION_CODE)'))+marker+tail)


def stage_atm(ow):
    # PPP shares a source recipe with PPPoA and needs libatm even when only
    # PPPoE is installed. The standalone SVC test uses a removed kernel UAPI.
    path = ow / "package/network/utils/linux-atm/Makefile"
    change(path, "define Build/Compile\n", """R76S_ATM_TOOLS:=atm-tools atm-diagnostics atm-debug-tools br2684ctl $(addprefix atm-,$(ATM_DEBUG_TOOLS))
PKG_CONFIG_DEPENDS += $(addprefix CONFIG_PACKAGE_,$(R76S_ATM_TOOLS))
ifeq ($(strip $(foreach p,$(R76S_ATM_TOOLS),$(CONFIG_PACKAGE_$(p)))),)
define Build/Compile
\t+$(MAKE) $(PKG_JOBS) -C $(PKG_BUILD_DIR)/src/include all
\t+$(MAKE) $(PKG_JOBS) -C $(PKG_BUILD_DIR)/src/lib all
endef

define Build/Install
\t$(MAKE) -C $(PKG_BUILD_DIR)/src/include $(MAKE_INSTALL_FLAGS) install
\t$(MAKE) -C $(PKG_BUILD_DIR)/src/lib $(MAKE_INSTALL_FLAGS) install
endef
else
define Build/Compile
""")
    change(path, "define Build/InstallDev\n", "endif\n\ndefine Build/InstallDev\n")


def check_gpio(ow):
    driver = (ow/'package/kernel/gpio-button-hotplug/src/gpio-button-hotplug.c').read_text()
    if ('GPIOF_ACTIVE_LOW' in driver or '.remove_new' in driver or
            driver.count('.remove = gpio_keys_remove,') != 2 or
            '#include <linux/gpio/legacy.h>' not in driver or
            'gpiod_toggle_active_low(bdata->gpiod)' not in driver or
            'gpiod_is_active_low(bdata->gpiod)' not in driver):
        raise ValueError('Incomplete gpio-button-hotplug Linux 7.3 port')


def stage_module_inventory(ow):
    # Capture the same expanded FILES and KCONFIG used by OpenWrt packaging.
    path = ow/"include/kernel.mk"
    change(path, "  $(eval $(call KernelPackage/$(1)/$(BOARD)/$(SUBTARGET)))\n",
           """  $(eval $(call KernelPackage/$(1)/$(BOARD)/$(SUBTARGET)))
  $(if $(and $(R76S_MODULE_AUDIT),$(CONFIG_PACKAGE_kmod-$(1))),$(file >>$(R76S_MODULE_AUDIT),kmod-$(1)|$(strip $(KCONFIG))|$(strip $(call version_filter,$(FILES)))|$(strip $(AUTOLOAD))|$(strip $(DEPENDS))))
""")
    for recipe in ("linux", "mac80211"):
        path = ow/f"package/kernel/{recipe}/Makefile"
        with path.open("a") as f:
            f.write("\n.PHONY: r76s-module-inventory\nr76s-module-inventory:\n\t@:\n")
    wireless = ow/"package/kernel/mac80211/patches/subsys"
    shutil.copyfile(ROOT/"build/v2/backports-linux73.patch", wireless/"999-r76s-linux73.patch")
    path = ow/"package/kernel/mac80211/Makefile"
    change(path, "\t$(call Build/Compile/kmod)\nendef",
           "\t$(call Build/Compile/kmod)\n"
           '\tif [ -n "$$$$R76S_AUDIT_SCRIPT" ]; then python3 "$$$$R76S_AUDIT_SCRIPT" "$$$$R76S_AUDIT_KERNEL" "$$$$R76S_AUDIT_CONFIG" "$$$$R76S_FINAL_INVENTORY" "$$$$R76S_AUDIT_OUTPUT"; fi\nendef')
    # These legacy names now share the syslog and CRC32 implementations.
    path = ow/"package/kernel/linux/modules/lib.mk"
    change(path, "  KCONFIG:=CONFIG_LIBCRC32C\n  DEPENDS:=+kmod-crypto-crc32c\n  FILES:=$(LINUX_DIR)/lib/libcrc32c.ko\n  AUTOLOAD:=$(call AutoProbe,libcrc32c)",
           "  KCONFIG:=CONFIG_CRC32\n  DEPENDS:=+kmod-crypto-crc32c")
    path = ow/"package/kernel/linux/modules/netfilter.mk"
    change(path, "  DEPENDS:=+kmod-nf-conntrack\n  FILES:= $(LINUX_DIR)/net/netfilter/nf_flow_table.ko",
           "  DEPENDS:=+kmod-nf-conntrack +kmod-nft-core\n  FILES:= $(LINUX_DIR)/net/netfilter/nf_flow_table.ko")
    path = ow/"include/netfilter.mk"
    change(path, "$(eval $(if $(NF_KMOD),$(call nf_add,NF_LOG6,CONFIG_NF_LOG_IPV6, $(P_V6)nf_log_ipv6,lt 5.13),))",
           "KCONFIG_NF_LOG6:=CONFIG_NF_LOG_SYSLOG")
    path = ow/"package/kernel/linux/modules/netfilter.mk"
    change(path, "  FILES:=$(foreach mod,$(NF_LOG6-m),$(LINUX_DIR)/net/$(mod).ko)\n  AUTOLOAD:=$(call AutoProbe,$(notdir $(NF_LOG6-m)))",
           "  # IPv6 logging is provided by kmod-nf-log on Linux 7.3.")


def stage(ow, rescue=False):
    rev = subprocess.check_output(['git','rev-parse','HEAD'], cwd=ow, text=True).strip()
    if rev != LOCK['openwrt']['commit']:
        raise ValueError('OpenWrt commit mismatch')
    linux = ow/'target/linux'
    generic = linux/'generic'
    rock = linux/'rockchip'
    change(rock/'Makefile','KERNEL_PATCHVER:=6.12','KERNEL_PATCHVER:=7.3')
    # Correct ext4 metadata before embedding the root filesystem in disk images.
    image_mk = ow/'include/image.mk'
    change(image_mk, '\t\t$@ $(call mkfs_target_dir,$(1))/\nendef',
           '\t\t$@ $(call mkfs_target_dir,$(1))/\n'
           '\t@e2fsck -fy $@; status=$$$$?; [ $$$$status -le 1 ]\n'
           '\t@e2fsck -fn $@\nendef')
    # Linux 7.3 removed this dtc check, so passing its old disable flag is fatal.
    change(ow/'include/image.mk', '  -Wno-graph_child_address \\'+'\n', '')
    (generic/'kernel-7.3').write_text('LINUX_VERSION-7.3 = .9\nLINUX_KERNEL_HASH-7.3.9 = '+PORT['sha256']+'\n')
    for folder in (generic, rock/'armv8'):
        shutil.copyfile(folder/'config-6.12',folder/'config-7.3')
    cfg = rock/'armv8/config-7.3'
    change(cfg, '# CONFIG_ROCKCHIP_SARADC is not set', 'CONFIG_ROCKCHIP_SARADC=y')
    change(generic/'config-7.3', '# CONFIG_NETFILTER_NETLINK is not set', 'CONFIG_NETFILTER_NETLINK=y')
    change(generic/'config-7.3', '# CONFIG_NETFILTER_XTABLES is not set',
           'CONFIG_NETFILTER_XTABLES_LEGACY=y\n# CONFIG_NETFILTER_XTABLES is not set')
    # Since nfnetlink.o is linked into netfilter.o, it cannot be a standalone ko.
    change(ow/'include/netfilter.mk',
           '$(eval $(call nf_add,NFNETLINK,CONFIG_NETFILTER_NETLINK, $(P_XT)nfnetlink))',
           'KCONFIG_NFNETLINK:=CONFIG_NETFILTER_NETLINK=y')
    if not rescue:
        stage_revision(ow)
        stage_atm(ow)
        shutil.copyfile(ROOT/"build/v2/libbpf-linux73.patch", ow/"package/libs/libbpf/patches/999-linux73-types.patch")
        stage_module_inventory(ow)
        subprocess.run(['git', 'apply', str(ROOT/'build/v2/openwrt-linux73.patch')], cwd=ow, check=True)
        check_gpio(ow)
    for key, numbers in PATCHES.items():
        dst = linux/(key+'-7.3')
        dst.mkdir()
        for number in numbers.split():
            src, = (linux/(key+'-6.12')).glob(number+'-*.patch')
            shutil.copyfile(src, dst/src.name)
    for patch in sorted((ROOT/'build/v2/patches-7.3').glob('*.patch')):
        shutil.copyfile(patch, generic/'hack-7.3'/patch.name)
    # Resolve renamed/new symbols before syncconfig. Hash the effective config.
    change(ow/'include/kernel-defaults.mk', "grep '=[ym]' $(LINUX_DIR)/.config.set |",
           "$(KERNEL_MAKE) olddefconfig\n\tgrep '=[ym]' $(LINUX_DIR)/.config |")
    print('OpenWrt', rev, 'Linux', PORT['version'], PORT['commit'])


if __name__ == '__main__':
    stage(Path(sys.argv[1]).resolve(), rescue=sys.argv[2:] == ["--rescue"])
