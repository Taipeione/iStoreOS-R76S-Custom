"""Check FIT external extents, contents, memory ranges and p7 capacity."""
import hashlib
import json
import os
import subprocess
import struct
from kernel_audit import inspect
from pathlib import Path


def require(ok, why):
    if not ok:
        raise ValueError(why)


def get(node, key, fmt="s"):
    return subprocess.check_output(
        ["fdtget", "-t", fmt, "recovery.img", node, key], text=True).strip()


fit = Path("recovery.img").read_bytes()
require(len(fit) <= 32 << 20, "exceeds p7")
start = struct.unpack_from(">I", fit, 4)[0]
require(get("/configurations", "default") == "conf", "FIT default")
end = start
images = {}
for role, file, address, bound in (
        ("kernel", "Image", 0x40400000, 0x48300000),
        ("fdt", "r76s.dtb", 0x48300000, 0x4a200000),
        ("ramdisk", "initramfs.gz", 0x4a200000, 0x4c200000)):
    data = Path(file).read_bytes()
    node = "/images/" + role
    require(get("/configurations/conf", role) == role, role)
    off = start + int(get(node, "data-offset", "u"))
    size = int(get(node, "data-size", "u"))
    require(off >= end and size == len(data) and fit[off:off+size] == data, file)
    require(int(get(node, "load", "u")) == address and address+size <= bound, "load range")
    digest = hashlib.sha256(data).digest()
    require(get(node+"/hash", "algo") == "sha256" and
            bytes(int(x, 16) for x in get(node+"/hash", "value", "bx").split()) == digest, "FIT digest")
    images[role] = dict(size=size, offset=off, sha256=digest.hex())
    end = off + size
require(int(get("/images/kernel", "entry", "u")) == 0x40400000, "entry")
require(Path("Image").read_bytes()[56:60] == b'ARM\x64', "ARM64")
config = Path("kernel.config").read_text().splitlines()
for flag in ("R8169","RD_GZIP","BLK_DEV_INITRD","CMDLINE_FORCE","PCIE_ROCKCHIP_DW_HOST"):
    require("CONFIG_"+flag+"=y" in config, flag)
for flag in ("MMC_BLOCK","MTD","SPI_SPIDEV","MODULES"):
    require("CONFIG_"+flag+"=y" not in config, flag)
evidence = inspect(Path("Image").read_bytes(), Path("kernel.config").read_bytes(),
                   os.environ["GITHUB_SHA"], os.environ["GITHUB_RUN_ID"])
require(evidence == json.loads(Path("RecoveryKernelAudit.json").read_text()), "kernel output changed")
require(int(os.environ["KERNEL_RUN"]) == evidence["source_run"], "kernel from another run")
info = dict(version="R76S-V2.0.0", kernel="7.3.9", commit=os.environ["GITHUB_SHA"],
            source_run=int(os.environ["GITHUB_RUN_ID"]), kernel_run=os.environ["KERNEL_RUN"],
            kernel_memory_bytes=evidence["memory_bytes"], embedded_config_matches=True,
            bytes=len(fit), spare=(32<<20)-len(fit), images=images,
            sha256=hashlib.sha256(fit).hexdigest(), hardware="NOT TESTED",
            release_eligible=False, live_install=False, status="CANDIDATE_STATIC_ONLY")
print(info)
Path("BuildInfo.json").write_text(json.dumps(info,indent=2)+"\n")
