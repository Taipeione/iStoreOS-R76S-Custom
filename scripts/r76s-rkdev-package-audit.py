#!/usr/bin/env python3
"""Audit a generated R76S RKDevTool candidate without touching hardware."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from r76s_boot_script import checked_script


EXPECTED_LBAS = {
    "uboot": (16384, 8192), "misc": (24576, 8192), "dtbo": (32768, 8192),
    "resource": (40960, 32768), "kernel": (73728, 81920),
    "boot": (155648, 65536), "recovery": (221184, 65536),
    "rootfs": (286720, 2621440), "userdata": (2908160, 3145728),
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--template", type=Path, required=True)
    args = parser.parse_args()
    package = args.package.resolve()
    template = args.template.resolve()
    required = {
        "MiniLoaderAll.bin", "uboot.img", "misc.img", "dtbo.img", "resource.img",
        "parameter.txt", "config.cfg", "kernel.img", "boot.img", "rootfs.img",
        "userdata.img", "opt.img", "manifest.json", "SHA256SUMS",
        "RKDEV-CANDIDATE-AUDIT.md", "RKDEV-WINDOWS-GUIDE.md", "RKDEV-RECOVERY-GUIDE.md",
        "idbloader.img", "config.ini", "info.conf",
        "BuildInfo.json",
    }
    missing = sorted(name for name in required if not (package / name).is_file())
    if missing:
        raise SystemExit("missing package files: " + ", ".join(missing))
    forbidden = sorted(path.name for path in package.iterdir()
                       if path.is_file() and path.name.lower() in {"update.img", "rkdevtool.exe"})
    if forbidden:
        raise SystemExit("forbidden installer payload: " + ", ".join(forbidden))
    manifest = json.loads((package / "manifest.json").read_text())
    if manifest.get("status") != "CANDIDATE_STATIC_ONLY":
        raise SystemExit("candidate status was changed")
    if manifest.get("hardware_boot_tested") != "NOT TESTED":
        raise SystemExit("hardware state must remain NOT TESTED")
    parameter = (package / "parameter.txt").read_text(encoding="ascii")
    if "TYPE: GPT" not in parameter or "(boot:bootable)" not in parameter:
        raise SystemExit("GPT or bootable boot partition marker missing")
    import re
    found = {}
    for size, start, name in re.findall(r"(0x[0-9a-fA-F]+|-)@0x([0-9a-fA-F]+)\(([^:)]+)(?::grow)?", parameter):
        found[name] = (int(start, 16), None if size == "-" else int(size, 16))
    for name, expected in EXPECTED_LBAS.items():
        if found.get(name) != expected:
            raise SystemExit(f"unexpected LBA for {name}: {found.get(name)} != {expected}")
    config_bytes = (package / "config.cfg").read_bytes()
    config_strings = set()
    for match in re.finditer(rb"(?:[\x20-\x7e]\x00){3,}", config_bytes):
        config_strings.add(match.group().decode("utf-16le", "replace"))
    for name in ("MiniLoaderAll.bin", "parameter.txt", "uboot.img", "kernel.img", "boot.img", "rootfs.img", "userdata.img"):
        if name not in config_strings:
            raise SystemExit(f"config.cfg missing {name}")
    if sha256(package / "MiniLoaderAll.bin") != sha256(template / "MiniLoaderAll.bin"):
        raise SystemExit("Loader differs from official template")
    if sha256(package / "uboot.img") != sha256(template / "uboot.img"):
        raise SystemExit("U-Boot differs from official template")
    if (package / "kernel.img").read_bytes() != b"\0" * (40 * 1024 * 1024):
        raise SystemExit("kernel sentinel is not exactly 40 MiB of zeroes")
    if (package / "rootfs.img").read_bytes()[:4] != b"hsqs":
        raise SystemExit("rootfs.img is not raw SquashFS")
    seven = shutil.which("7zz") or shutil.which("7z")
    if not seven:
        raise SystemExit("7zz/7z is required for boot image audit")
    with tempfile.TemporaryDirectory(prefix="r76s-rkdev-audit-") as tmp:
        subprocess.run([seven, "x", "-y", f"-o{tmp}", str(package / "boot.img")],
                       check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        script = Path(tmp) / "boot.scr"
        fit = Path(tmp) / "kernel.img"
        if not script.is_file() or not fit.is_file():
            raise SystemExit("boot.img missing boot.scr or kernel.img")
        script_text = checked_script(script.read_bytes(),gpt=True).decode("ascii")
        if "${devnum}:8 uuid" not in script_text or "${devnum}:6 ${kernel_addr_r} kernel.img" not in script_text:
            raise SystemExit("boot.scr does not use GPT p8 rootfs / p6 boot")
        for marker in (b"ARM64 OpenWrt FIT", b"friendlyarm,nanopi-r76s", b"Linux-7.3.9"):
            if marker not in fit.read_bytes():
                raise SystemExit(f"boot FIT missing marker {marker!r}")
    for line in (package / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ", 1)
        if digest != sha256(package / name):
            raise SystemExit(f"checksum mismatch: {name}")
    print("RKDEV_PACKAGE_AUDIT=PASS_STATIC_ONLY")
    print("HARDWARE_BOOT_TESTED=NOT TESTED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
