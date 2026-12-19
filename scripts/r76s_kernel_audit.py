"""Read kernel evidence from the actual build and both root filesystems."""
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


def check_manifest(text, magic):
    packages = dict(line.split(" - ", 1) for line in text.splitlines() if " - " in line)
    abi = packages["kernel"]
    need(re.fullmatch(re.escape(VERSION) + r"~[a-f0-9]{32}-r\d+", abi) and
         abi.split("~")[1].split("-")[0] == magic, "APK kernel ABI mismatch")
    for package, version in packages.items():
        if package.startswith("kmod-"):
            need(version.startswith((VERSION + "-", VERSION + ".")), package + " mismatched kernel")
    for name in ("kmod-r8169", "kmod-phy-realtek", "firewall4", "kmod-nft-core",
                 "apk-mbedtls", "luci-app-r76s-scheduled-reboot", "luci-app-r76s-updater",
                 "luci-app-passwall", "luci-app-passwall2", "smartdns", "adguardhome"):
        need(name in packages, "missing " + name)
    need("opkg" not in packages, "mixed package managers")
    return abi


def inspect_root(root):
    modules, = (root/"lib/modules").iterdir()
    need(modules.name == VERSION, "module directory mismatch")
    drivers = set()
    for ko in modules.rglob("*.ko"):
        data = ko.read_bytes()
        need(data[:5] == b"\x7fELF\x02" and data[18:20] == b"\xb7\x00", f"wrong architecture {ko.name}")
        need(b"vermagic=" + VERSION.encode() + b" " in data, f"vermagic mismatch {ko.name}")
        drivers.add(ko.stem)
    need({"r8169","realtek"} <= drivers, "missing NIC modules")
    return sorted(drivers)


def audit(ow, out):
    spec = spec_from_file_location("tf", Path(__file__).with_name("r76s-tf-boot-audit.py"))
    tf = module_from_spec(spec)
    spec.loader.exec_module(tf)
    k, = ow.glob("build_dir/target-*/linux-rockchip_armv8/linux-"+VERSION)
    need((k/"include/config/kernel.release").read_text().strip() == VERSION, "kernel.release mismatch")
    config = (k/".config").read_text().splitlines()
    for name in ("ARM64 ARCH_ROCKCHIP CLK_RK3576 PCIE_ROCKCHIP_DW_HOST MMC_DW_ROCKCHIP "
                 "MMC_SDHCI_OF_DWCMSHC DW_WATCHDOG ROCKCHIP_THERMAL HW_RANDOM_ROCKCHIP "
                 "NETFILTER_NETLINK SQUASHFS EXT4_FS").split():
        need("CONFIG_"+name+"=y" in config, "missing " + name)
    manifest, = out.glob("*.manifest")
    abi = check_manifest(manifest.read_text(), (k/".vermagic").read_text().strip())
    shutil.copyfile(manifest, out/"PackageList.txt")
    shutil.copyfile(k/".config", out/"KernelConfig.txt")
    shutil.copyfile(k/"arch/arm64/boot/dts/rockchip/rk3576-nanopi-r76s.dts", out/"rk3576-nanopi-r76s.dts")
    findings = {}
    for fs in ("squashfs", "ext4"):
        image, = out.glob("*nanopi-r76s-"+fs+"-sysupgrade.img.gz")
        raw, meta, _ = tf.decode_image(image)
        need(meta["supported_devices"] == [tf.EXPECTED_DEVICE] and raw[510:512]==b"\x55\xaa", "board or MBR")
        _, a, b = tf.partition(raw, 1)
        _, c, d = tf.partition(raw, 2)
        need(0 < a < a+b <= c < c+d <= len(raw), "invalid partitions")
        need(b"Linux-7.3.9" in raw[a:a+b] and b"friendlyarm,nanopi-r76s" in raw[a:a+b], "boot image")
        with tempfile.TemporaryDirectory() as tmp:
            part, root = Path(tmp)/"rootfs", Path(tmp)/"tree"
            part.write_bytes(raw[c:c+d])
            del raw
            if fs == "squashfs":
                run(["unsquashfs","-no-progress","-d",root,part],check=True)
            else:
                run(["e2fsck","-fn",part],check=True)
                root.mkdir()
                run(["debugfs","-R","rdump /lib "+str(root),part],check=True)
            findings[fs] = dict(boot_start=a,root_start=c,root_size=d,modules=inspect_root(root))
    need(findings["squashfs"] == findings["ext4"], "rootfs kernel/layout mismatch")
    feeds = {p.name:check_output(["git","rev-parse","HEAD"],cwd=p,text=True).strip()
             for p in (ow/"feeds").iterdir() if (p/".git").exists()}
    for line in (ow/"feeds.conf.default").read_text().splitlines():
        if line.startswith("src-git "):
            _, name, ref = line.split()
            need(feeds[name] == ref.split("^")[1], "feed drift "+name)
    report = dict(kernel_release=VERSION,kmod_abi=abi,feeds=feeds,images=findings,hardware_boot_tested="NOT TESTED")
    (out/"KernelAudit.json").write_text(json.dumps(report,indent=2)+"\n")


if __name__ == "__main__":
    audit(Path(sys.argv[1]), Path(sys.argv[2]))
