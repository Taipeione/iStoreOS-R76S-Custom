"""Trace baseline options through make defconfig and both installed APK databases."""
import argparse
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
PROVIDERS = {"wget": "wget-ssl", "nftables": "nftables-json",
             "opkg": "apk-mbedtls", "luci-app-ota": "luci-app-r76s-updater"}
NFT = ["nftables-json", "kmod-nft-socket", "kmod-nft-tproxy", "kmod-nft-nat",
       "kmod-nf-reject", "kmod-nf-reject6"]
STORE_REQUIRED = {"xz-utils", "xz", "tar", "taskd", "luci-lib-taskd", "luci-lib-xterm",
                  "luci-app-store", "quickstart", "luci-app-quickstart", "luci-i18n-quickstart-zh-cn"}
OPTIONS = {
    "luci-app-passwall_Nftables_Transparent_Proxy": ["luci-app-passwall", *NFT],
    "luci-app-passwall2_Nftables_Transparent_Proxy": ["luci-app-passwall2", *NFT],
    "luci-app-passwall_INCLUDE_Geoview": ["geoview"],
    "luci-app-passwall_INCLUDE_SingBox": ["sing-box"],
    "luci-app-passwall_INCLUDE_Xray": ["xray-core"],
    "luci-app-passwall_INCLUDE_V2ray_Geodata": ["v2ray-geoip", "v2ray-geosite"],
    "luci-app-passwall2_Basic_Core_All": ["xray-core", "sing-box"],
}


def mapping():
    base = json.loads((ROOT / "config/v1.4.6-feature-baseline.json").read_text())
    names = set(base["direct_packages"])
    if len(names) != 86 or not names.issuperset(OPTIONS.keys() | PROVIDERS.keys()):
        raise ValueError("unexpected feature baseline")
    return {name: OPTIONS.get(name, [PROVIDERS.get(name, name)]) for name in sorted(names)}


def selected(config):
    return set(re.findall(r"^CONFIG_PACKAGE_(.+)=y$", config, flags=re.M))


def packages():
    requested = selected((ROOT / "config/R76S-V2.config").read_text())
    return (requested - OPTIONS.keys()) | set().union(*mapping().values()) | {"python3"} | STORE_REQUIRED


def check_config(config):
    actual = selected(config)
    missing = (packages() | OPTIONS.keys() | {"TAR_XZ"}) - actual
    if missing:
        raise ValueError("missing after defconfig: " + ", ".join(sorted(missing)))
    if actual & {"opkg", "luci-app-ota"} or "CONFIG_USE_APK=y" not in config.splitlines():
        raise ValueError("legacy OTA or package manager selected")


def inventory(text, installed=False):
    result = {}
    records = text.strip().split("\n\n") if installed else text.splitlines()
    for row in records:
        if installed:
            names = re.findall(r"^P:(.+)$", row, re.M)
            versions = re.findall(r"^V:(.+)$", row, re.M)
            if len(names) != 1 or len(versions) != 1:
                raise ValueError("malformed APK record")
            name, version = names[0], versions[0]
        else:
            name, version = row.split(" - ")
        if not name or not version or name in result:
            raise ValueError("invalid or duplicate package " + name)
        result[name] = version
    if not result:
        raise ValueError("empty package inventory")
    return result


def compare(manifest, database):
    expected = inventory(manifest)
    actual = inventory(database, installed=True)
    if actual != expected:
        drift = sorted(k for k in actual.keys() | expected.keys() if actual.get(k) != expected.get(k))
        raise ValueError("installed APK differs from manifest: " + ", ".join(drift))
    missing = packages() - actual.keys()
    if missing or actual.keys() & {"opkg", "luci-app-ota"}:
        raise ValueError("unexpected legacy OTA/opkg or missing installed packages: " + ", ".join(sorted(missing)))
    return {"installed_count": len(actual), "required_versions": {k: actual[k] for k in sorted(packages())}}


def check_image(root, manifest):
    db = root / "lib/apk/db/installed"
    if db.is_symlink() or not db.resolve().is_relative_to(root.resolve()):
        raise ValueError("invalid APK database path")
    evidence = compare(manifest, db.read_text())
    if list((root / "etc/rc.d").glob("S*dockerd")) or list((root / "etc/rc.d").glob("S*containerd")):
        raise ValueError("Docker autostart in clean image")
    files = {}
    startup = root / "etc/rc.d/S96r76s-clients"
    if not startup.is_symlink() or startup.readlink() != Path("../init.d/r76s-clients"):
        raise ValueError("LAN client sampler startup missing")
    nlbw = root / "usr/sbin/nlbw"
    if not nlbw.is_symlink() or nlbw.readlink() != Path("nlbwmon"):
        raise ValueError("nlbw client link missing")
    sampler = root / "etc/rc.d/S60nlbwmon"
    if not sampler.is_symlink() or sampler.readlink() != Path("../init.d/nlbwmon"):
        raise ValueError("nlbwmon startup missing")
    for path in ("usr/share/quickstart/manuf", "usr/lib/lua/luci/controller/r76s_clients.lua",
                 "usr/lib/lua/luci/model/r76s/leases.lua", "usr/lib/lua/luci/view/r76s_control/clients.htm", "www/luci-static/resources/r76s/clients.js"):
        file = root / path
        if (file.is_symlink() or not file.resolve().is_relative_to(root.resolve()) or
                not file.is_file() or not file.stat().st_size):
            raise ValueError("missing LAN client resource " + path)
        files[path] = hashlib.sha256(file.read_bytes()).hexdigest()
    for path in ("usr/libexec/r76s/r76s-ota", "usr/libexec/r76s/gpt.py",
                 "usr/libexec/r76s/r76s-scheduled-reboot", "bin/is-opkg",
                 "usr/libexec/r76s/r76s-docker-storage", "etc/init.d/dockerd",
                 "usr/lib/docker/cli-plugins/docker-compose", "usr/lib/pppd/2.5.2/pppoe.so",
                 "usr/libexec/r76s/r76s-clients", "etc/init.d/r76s-clients", "usr/sbin/bridge", "usr/sbin/nlbwmon", "etc/init.d/nlbwmon",
                 "usr/sbin/quickstart", "etc/init.d/quickstart"):
        file = root / path
        if (file.is_symlink() or not file.resolve().is_relative_to(root.resolve()) or
                not file.is_file() or (not path.endswith(".so") and not file.stat().st_mode & 0o111) or not file.stat().st_size):
            raise ValueError("missing executable " + path)
        data = file.read_bytes()
        if path == "etc/init.d/dockerd" and (
                b"boot|start|restart|reload|trace) r76s_guard r76scheck" not in data or
                data.count(b"r76s_guard /usr/libexec/r76s/r76s-docker-storage") != 2):
            raise ValueError("Docker storage preflight missing")
        if path.endswith(("quickstart", "docker-compose", "pppoe.so")) and path.startswith("usr/") and (data[:5] != b"\x7fELF\x02" or data[18:20] != b"\xb7\x00"):
            raise ValueError("wrong architecture " + path)
        if path == "bin/is-opkg" and (b"--allow-untrusted" in data or b"apk add --simulate" not in data):
            raise ValueError("unverified local iStore installation")
        files[path] = hashlib.sha256(data).hexdigest()
    return dict(evidence, files=files)


def report(images, sources):
    if set(images) != {"squashfs", "ext4"} or images["squashfs"] != images["ext4"]:
        raise ValueError("unequal image inventories")
    pins = json.loads((ROOT / "config/r76s-v2-sources.lock.json").read_text())["management_sources"]
    if sources != pins:
        raise ValueError("management source drift")
    return dict(hardware_boot_tested="NOT TESTED", runtime="NOT TESTED", baseline=mapping(),
                images=images, sources=sources)


def verify(release):
    plugin = json.loads((release / "PluginAudit.json").read_text())
    kernel = json.loads((release / "KernelAudit.json").read_text())
    images = {fs: item["plugins"] for fs, item in kernel["images"].items()}
    if plugin != report(images, plugin["sources"]):
        raise ValueError("plugin report drift")
    manifest, = release.glob("*.manifest")
    installed = inventory(manifest.read_text())
    image = images["squashfs"]
    if (image["installed_count"] != len(installed) or
            image["required_versions"] != {k: installed[k] for k in packages()}):
        raise ValueError("plugin version drift")


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    group = args.add_mutually_exclusive_group(required=True)
    group.add_argument("--config", type=Path)
    group.add_argument("--release", type=Path)
    opts = args.parse_args()
    if opts.config:
        check_config(opts.config.read_text())
        print("STORE_DEFCONFIG=PASS TAR_XZ=y", " ".join(sorted(STORE_REQUIRED)))
        print("PLUGIN_DEFCONFIG=PASS", len(mapping()))
    else:
        verify(opts.release)
        print("PLUGIN_IMAGE_AUDIT=PASS", len(mapping()), "runtime=NOT_TESTED")
