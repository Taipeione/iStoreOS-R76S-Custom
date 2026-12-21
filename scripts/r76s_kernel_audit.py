"""Read kernel evidence from the actual build and both root filesystems."""
import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
from subprocess import check_output, run
from importlib.util import spec_from_file_location, module_from_spec

VERSION = "7.3.9"


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def check_login(root, expected):
    """Read the extracted image privately. Report only the check outcome."""
    shadow = root / "etc/shadow"
    need(shadow.is_file() and not shadow.is_symlink(), "missing regular shadow file")
    need(shadow.stat().st_mode & 0o7777 == 0o600, "incorrect shadow permissions")
    entries = [line.split(b":") for line in shadow.read_bytes().splitlines()
               if line.startswith(b"root:")]
    need(len(entries) == 1 and len(entries[0]) == 9, "invalid root record")
    if expected is None:
        need(entries[0][1] == b"!", "local root is not locked")
        return "local_locked"
    need(re.fullmatch(rb"\$(?:6|y|2y|2b)\$[A-Za-z0-9./$=,]{12,255}", expected),
         "invalid provisioning input")
    need(entries[0][1] == expected, "root provisioning mismatch")
    return "provisioned"


def check_identity(root, meta):
    expected = {"version":"25.12.6","target":"rockchip/armv8",
                "revision":"R76S-V2.0.0","board":"friendlyarm_nanopi-r76s"}
    need(all(meta["version"].get(k)==v for k,v in expected.items()), "fwtool identity mismatch")
    release = (root/"etc/openwrt_release").read_text().splitlines()
    for name, value in (("REVISION",expected["revision"]),("RELEASE",expected["version"]),("TARGET",expected["target"])):
        prefix = "DISTRIB_"+name+"="
        need([line for line in release if line.startswith(prefix)]==[prefix+"'"+value+"'"],
             "rootfs identity mismatch "+name)
    os_path = root/"etc/os-release"
    need(os_path.is_symlink() and os_path.readlink()==Path("../usr/lib/os-release"), "os-release link mismatch")
    os_release = (root/"usr/lib/os-release").read_text().splitlines()
    need([s for s in os_release if s.startswith("BUILD_ID=")]==['BUILD_ID="R76S-V2.0.0"'],
         "os-release mismatch")
    return expected["revision"]


def check_manifest(text, magic):
    packages = dict(line.split(" - ", 1) for line in text.splitlines() if " - " in line)
    abi = packages["kernel"]
    need(re.fullmatch(re.escape(VERSION) + r"~[a-f0-9]{32}-r\d+", abi) and
         abi.split("~")[1].split("-")[0] == magic, "APK kernel ABI mismatch")
    for package, version in packages.items():
        if package.startswith("kmod-"):
            need(version.startswith((VERSION + "-", VERSION + ".")), package + " mismatched kernel")
    for name in ("kmod-lib-raid6", "kmod-lib-xor", "kmod-lib-crc-ccitt", "kmod-fs-btrfs",
                 "kmod-gpio-button-hotplug", "kmod-r8169", "kmod-phy-realtek", "firewall4", "kmod-nft-core",
                 "apk-mbedtls", "luci-app-r76s-scheduled-reboot", "luci-app-r76s-updater",
                 "luci-app-passwall", "luci-app-passwall2", "smartdns", "adguardhome"):
        need(name in packages, "missing " + name)
    need("opkg" not in packages, "mixed package managers")
    return abi


def check_overlay(root, repo):
    # OpenWrt creates the init symlink with rc.common during prepare_rootfs.
    source = repo / "files"
    checked = []
    for original in sorted(source.rglob("*")):
        if not original.is_file():
            continue
        name = original.relative_to(source).as_posix()
        target = root / name
        if name == "etc/rc.d/S99r76s-root-password" and target.is_symlink():
            need(target.readlink() == Path("../init.d/r76s-root-password"), "wrong init target")
        else:
            need(target.is_file() and not target.is_symlink(), "missing overlay " + name)
            need(target.read_bytes() == original.read_bytes(), "modified overlay " + name)
            if original.stat().st_mode & 0o111:
                need(target.stat().st_mode & 0o111, "non-executable " + name)
        checked.append(name)
    need("etc/uci-defaults/90-r76s-v2-defaults" in checked, "missing default profile")
    anchor = repo / "config/ota-openwrt-v2.pem"
    installed = root / "usr/share/r76s/ota-public.pem"
    if anchor.is_file():
        need(installed.is_file() and not installed.is_symlink() and
             installed.read_bytes() == anchor.read_bytes(), "OTA anchor mismatch")
    else:
        need(not installed.exists() and not installed.is_symlink(), "unexpected OTA anchor")
    marker = root / "usr/share/r76s/openwrt-v2"
    need(marker.is_file() and marker.read_text().strip() == "taipeione.r76s.openwrt.v2",
         "migration project mismatch")
    return checked


def nic_config(config, builtin):
    # OpenWrt kconfig.pl m+ preserves a target's built-in driver over a
    # package asking for a module. Validate that choice against kbuild output.
    need("CONFIG_R8169=m" in config, "missing R8169 module selection")
    path = "kernel/drivers/net/phy/realtek/realtek.ko"
    selected = [v for v in ("y", "m") if "CONFIG_REALTEK_PHY="+v in config]
    need(len(selected)==1 and (selected[0]=="y") == (path in builtin),
         "Realtek PHY selection and modules.builtin disagree")
    return selected[0]


def verify_fit(data, built):
    need(data[:4]==bytes.fromhex("d00dfeed") and b"Linux-7.3.9" in data
         and b"friendlyarm,nanopi-r76s" in data, "wrong FIT or DTB")
    need(data==built, "boot partition kernel differs from this build")
    return hashlib.sha256(data).hexdigest()


def inspect_root(root, phy="m", builtin=()):
    modules, = (root/"lib/modules").iterdir()
    need(modules.name == VERSION, "module directory mismatch")
    drivers = set()
    for ko in modules.rglob("*.ko"):
        data = ko.read_bytes()
        need(data[:5] == b"\x7fELF\x02" and data[18:20] == b"\xb7\x00", f"wrong architecture {ko.name}")
        need(b"vermagic=" + VERSION.encode() + b" " in data, f"vermagic mismatch {ko.name}")
        drivers.add(ko.stem)
    need("r8169" in drivers, "missing r8169")
    need("gpio-button-hotplug" in drivers, "missing gpio-button-hotplug")
    need(("realtek" in drivers) == (phy=="m"), "wrong Realtek PHY packaging")
    builtin_names = {Path(item).stem for item in builtin}
    for name in ("raid6_pq", "xor", "crc-ccitt", "crc16", "btrfs", "nf_conntrack_netlink"):
        need(name in drivers or name in builtin_names, "missing " + name)
    return sorted(drivers)


def unpack_root(fs, part, root):
    if fs == "squashfs":
        run(["unsquashfs","-no-progress","-excludes","-d",root,part,"dev"],check=True)
    else:
        run(["e2fsck","-fn",part],check=True)
        root.mkdir()
        for folder in ("lib","etc","bin","usr/sbin","usr/lib/docker","usr/lib/pppd","usr/libexec","usr/share/r76s",
                       "usr/share/quickstart","usr/lib/lua/luci/controller","usr/lib/lua/luci/model/r76s", "usr/lib/lua/luci/view/r76s_control",
                       "www/luci-static/resources/r76s"):
            parent = (root/folder).parent
            parent.mkdir(exist_ok=True,parents=True)
            run(["debugfs","-R","rdump /"+folder+" "+str(parent),part],check=True)
        (root/"usr/lib").mkdir(exist_ok=True)
        run(["debugfs","-R","dump /usr/lib/os-release "+str(root/"usr/lib/os-release"),part],check=True)


def audit(ow, out, expected):
    spec = spec_from_file_location("tf", Path(__file__).with_name("r76s-tf-boot-audit.py"))
    tf = module_from_spec(spec)
    spec.loader.exec_module(tf)
    k, = ow.glob("build_dir/target-*/linux-rockchip_armv8/linux-"+VERSION)
    need((k/"include/config/kernel.release").read_text().strip() == VERSION, "kernel.release mismatch")
    config = (k/".config").read_text().splitlines()
    for name in ("ARM64 ARCH_ROCKCHIP CLK_RK3576 PCIE_ROCKCHIP_DW_HOST MMC_DW_ROCKCHIP "
                 "MMC_SDHCI_OF_DWCMSHC DW_WATCHDOG ROCKCHIP_THERMAL HW_RANDOM_ROCKCHIP "
                 "CGROUPS CGROUP_SCHED FAIR_GROUP_SCHED CFS_BANDWIDTH CPUSETS MEMCG CGROUP_PIDS "
                 "NETFILTER_NETLINK SQUASHFS EXT4_FS EXT4_FS_POSIX_ACL EXT4_FS_SECURITY OVERLAY_FS").split():
        need("CONFIG_"+name+"=y" in config, "missing " + name)
    builtins = (k/"modules.builtin").read_text().splitlines()
    phy = nic_config(config, builtins)
    shutil.copyfile(k/"modules.builtin", out/"modules.builtin")
    fit = (k.parent/"friendlyarm_nanopi-r76s-kernel.bin").read_bytes()
    manifest, = out.glob("*.manifest")
    abi = check_manifest(manifest.read_text(), (k/".vermagic").read_text().strip())
    shutil.copyfile(manifest, out/"PackageList.txt")
    shutil.copyfile(k/".config", out/"KernelConfig.txt")
    shutil.copyfile(k/"arch/arm64/boot/dts/rockchip/rk3576-nanopi-r76s.dts", out/"rk3576-nanopi-r76s.dts")
    helper = Path(__file__).resolve().parents[1]/"feeds/luci-app-r76s-updater/files/gpt.py"
    disk_spec = spec_from_file_location("ota_disk",helper)
    disk = module_from_spec(disk_spec)
    disk_spec.loader.exec_module(disk)
    import r76s_plugin_audit as plugins
    plugins.check_config((ow / ".config").read_text())
    findings = {}
    for fs in ("squashfs", "ext4"):
        image, = out.glob("*nanopi-r76s-"+fs+"-sysupgrade.img.gz")
        if fs=="squashfs":
            with image.open("rb") as file:
                disk.check_ota_image(file)
        raw, meta, _ = tf.decode_image(image)
        disk.mbr_v2(raw[:512])
        need(len(raw)==disk.IMAGE_SIZE, "unexpected disk image length")
        need(meta["supported_devices"] == [tf.EXPECTED_DEVICE] and raw[510:512]==b"\x55\xaa", "board or MBR")
        _, a, b = tf.partition(raw, 1)
        _, c, d = tf.partition(raw, 2)
        need(0 < a < a+b <= c < c+d <= len(raw), "invalid partitions")
        need(b"Linux-7.3.9" in raw[a:a+b] and b"friendlyarm,nanopi-r76s" in raw[a:a+b], "boot image")
        with tempfile.TemporaryDirectory() as tmp:
            part, root = Path(tmp)/"rootfs", Path(tmp)/"tree"
            boot, kernel = Path(tmp)/"boot.ext4", Path(tmp)/"kernel.img"
            boot.write_bytes(raw[a:a+b])
            run(["debugfs","-R","dump /kernel.img "+str(kernel),boot],check=True)
            digest = verify_fit(kernel.read_bytes(),fit)
            part.write_bytes(raw[c:c+d])
            del raw
            unpack_root(fs, part, root)
            findings[fs] = dict(boot_start=a,root_start=c,root_size=d,modules=inspect_root(root,phy,builtins),
                                fit_sha256=digest,realtek_phy=phy,login=check_login(root,expected),
                                revision=check_identity(root,meta),
                                plugins=plugins.check_image(root, manifest.read_text()),
                                overlay=check_overlay(root, Path(__file__).resolve().parents[1]))
    need(findings["squashfs"] == findings["ext4"], "rootfs kernel/layout mismatch")
    feeds = {p.name:check_output(["git","rev-parse","HEAD"],cwd=p,text=True).strip()
             for p in (ow/"feeds").iterdir() if (p/".git").exists()}
    for line in (ow/"feeds.conf.default").read_text().splitlines():
        if line.startswith("src-git "):
            _, name, ref = line.split()
            need(feeds[name] == ref.split("^")[1], "feed drift "+name)
    plugin_report = plugins.report({fs: item["plugins"] for fs, item in findings.items()},
                                   json.loads((ow / "r76s-management.json").read_text()))
    (out / "PluginAudit.json").write_text(json.dumps(plugin_report, indent=2)+"\n")
    report = dict(kernel_release=VERSION,kmod_abi=abi,feeds=feeds,images=findings,hardware_boot_tested="NOT TESTED")
    (out/"KernelAudit.json").write_text(json.dumps(report,indent=2)+"\n")
    plugins.verify(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("openwrt",type=Path)
    parser.add_argument("release",type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--provisioned-stdin",action="store_true")
    mode.add_argument("--local-locked",action="store_true")
    args = parser.parse_args()
    audit(args.openwrt,args.release,sys.stdin.buffer.read(512) if args.provisioned_stdin else None)
