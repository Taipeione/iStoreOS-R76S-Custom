"""Read-only audit of the isolated R76S recovery Image, before and after transfer."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import zlib

REQUIRED = """ARM64 ARCH_ROCKCHIP CLK_RK3576 PINCTRL_ROCKCHIP OF IKCONFIG
BLK_DEV_INITRD RD_GZIP DEVTMPFS PROC_FS SYSFS TMPFS CMDLINE_FORCE
BINFMT_ELF BINFMT_SCRIPT PCI PCIE_ROCKCHIP_DW_HOST PHY_ROCKCHIP_NANENG_COMBO_PHY
INET UNIX REALTEK_PHY R8169 FW_LOADER""".split()
FORBIDDEN = """BLOCK MMC_BLOCK MTD SPI_SPIDEV SPI_ROCKCHIP_SFC MODULES
BLK_DEV_SD BLK_DEV_NVME USB_STORAGE SCSI_UFSHCD SCSI_UFS_ROCKCHIP
KEXEC KEXEC_FILE SWAP EXT4_FS SQUASHFS NVMEM_SYSFS DEVMEM""".split()
CONFIG_LIMIT = 2 << 20
LOAD = 0x40400000
FDT = 0x48300000


def need(result, reason):
    if not result:
        raise ValueError(reason)


def check_config(config):
    lines = config.decode("utf-8").splitlines()
    options = {}
    for line in lines:
        if line.startswith("CONFIG_"):
            key, sep, value = line[7:].partition("=")
            need(sep and key not in options, "malformed or repeated option " + key)
            options[key] = value
    for flag in REQUIRED:
        need(options.get(flag) == "y", "required built-in missing " + flag)
    for flag in FORBIDDEN:
        need(options.get(flag,"n") == "n", "incompatible with RAM preflight " + flag)
    need(options.get("CMDLINE") == '"rdinit=/init panic=0"', "unexpected kernel command line")


def image_config(image):
    start = b"IKCFG_ST\x1f\x8b\x08"
    need(image.count(start) == 1, "ambiguous or absent embedded config")
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    embedded = decoder.decompress(image[image.index(start)+8:], CONFIG_LIMIT + 1)
    need(decoder.eof and len(embedded) <= CONFIG_LIMIT and
         decoder.unused_data.startswith(b"IKCFG_ED"), "invalid embedded config")
    return embedded


def inspect(image, config, commit, run):
    need(re.fullmatch("[0-9a-f]{40}", commit) and str(run).isdigit() and int(run)>0,
         "invalid build identity")
    need(len(image)>=64 and image[56:60]==b"ARM\x64", "ARM64 header")
    text_offset, footprint, flags = struct.unpack_from("<QQQ",image,8)
    need(flags & 1 == 0 and text_offset == 0, "unexpected ARM64 byte order or offset")
    need(len(image) <= footprint <= FDT-LOAD, "kernel memory range")
    need(b"Linux version 7.3.9 " in image, "wrong kernel version")
    need(image_config(image) == config, "embedded kernel config differs from build artifact")
    check_config(config)
    return dict(source_commit=commit, source_run=int(run), kernel_release="7.3.9",
                image_bytes=len(image), memory_bytes=footprint,
                image_sha256=hashlib.sha256(image).hexdigest(),
                config_sha256=hashlib.sha256(config).hexdigest(),
                embedded_config_matches=True, blocked_options=FORBIDDEN, required_builtins=REQUIRED,
                hardware_boot_tested="NOT TESTED", live_install=False, release_eligible=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--verify", action="store_true")
    args = ap.parse_args()
    report = inspect((args.root/"Image").read_bytes(), (args.root/"kernel.config").read_bytes(),
                     os.environ["GITHUB_SHA"], os.environ["GITHUB_RUN_ID"])
    path = args.root/"RecoveryKernelAudit.json"
    if args.verify:
        need(json.loads(path.read_text()) == report, "recovery kernel evidence mismatch")
    else:
        path.write_text(json.dumps(report, indent=2)+"\n")
    print("RECOVERY_KERNEL_AUDIT=PASS", report["image_sha256"])


if __name__ == "__main__":
    main()
