#!/usr/bin/env python3
"""Audit the official R76S RKDevTool layout against an OpenWrt image.

This tool is deliberately an audit/planning tool.  It never emits an installer
image.  A FriendlyELEC USB template and an OpenWrt sysupgrade image use
different boot and filesystem contracts; silently combining them would be
unsafe.  The tool therefore returns BLOCKED until a separately reviewed
conversion contract is supplied.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import sys
import tempfile
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import BinaryIO, Dict, Iterable, List, Optional, Tuple


SECTOR = 512
SPARSE_MAGIC = b"\x3a\xff\x26\xed"
SQUASHFS_MAGIC = b"hsqs"
FIT_MARKERS = (
    b"ARM64 OpenWrt FIT",
    b"friendlyarm,nanopi-r76s",
    b"Linux-7.3.9",
    b"Linux-6.12.112",  # Detect historical samples, never admit them in the gate.
)


@dataclass(frozen=True)
class Partition:
    name: str
    start_lba: int
    size_sectors: Optional[int]
    filesystem_grow: bool = False

    @property
    def end_lba(self) -> Optional[int]:
        if self.size_sectors is None:
            return None
        return self.start_lba + self.size_sectors - 1

    @property
    def size_mib(self) -> Optional[int]:
        if self.size_sectors is None:
            return None
        return self.size_sectors * SECTOR // (1024 * 1024)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_parameter(path: Path) -> Tuple[Dict[str, str], List[Partition]]:
    values: Dict[str, str] = {}
    text = path.read_text(encoding="ascii")
    for line in text.splitlines():
        if ":" in line and not line.lstrip().startswith("CMDLINE:"):
            key, value = line.split(":", 1)
            values[key.strip()] = value.strip()

    cmdline = next((line.split(":", 1)[1].strip()
                    for line in text.splitlines()
                    if line.startswith("CMDLINE:")), "")
    pattern = re.compile(
        r"(?P<size>0x[0-9a-fA-F]+|-)@0x(?P<start>[0-9a-fA-F]+)"
        r"\((?P<name>[A-Za-z0-9_-]+)(?::(?P<grow>grow))?\)"
    )
    partitions = []
    for match in pattern.finditer(cmdline):
        size = None if match.group("size") == "-" else int(match.group("size"), 16)
        partitions.append(Partition(
            name=match.group("name"),
            start_lba=int(match.group("start"), 16),
            size_sectors=size,
            filesystem_grow=bool(match.group("grow")),
        ))
    if not partitions:
        raise ValueError(f"no partitions found in {path}")
    return values, partitions


def audit_layout(partitions: Iterable[Partition]) -> List[str]:
    errors: List[str] = []
    seen = set()
    previous_end = -1
    partitions = list(partitions)
    for index, part in enumerate(partitions):
        if part.name in seen:
            errors.append(f"duplicate partition name: {part.name}")
        seen.add(part.name)
        if part.start_lba <= previous_end:
            errors.append(f"partition overlap or unsorted start: {part.name}")
        if part.size_sectors is None and index != len(partitions) - 1:
            errors.append(f"grow partition is not last: {part.name}")
        if part.size_sectors is not None:
            if part.size_sectors <= 0:
                errors.append(f"non-positive partition size: {part.name}")
            previous_end = part.end_lba or previous_end
    return errors


def open_image(path: Path) -> Tuple[BinaryIO, tempfile.TemporaryDirectory[str]]:
    temp = tempfile.TemporaryDirectory(prefix="r76s-rkdev-")
    if path.name.endswith(".gz"):
        raw = Path(temp.name) / "image.raw"
        # OpenWrt appends fwtool metadata after the gzip member.  The standard
        # gzip reader treats that JSON trailer as a second member and raises;
        # zlib lets us stop at the first valid member without discarding the
        # original input file.
        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
        with path.open("rb") as source, raw.open("wb") as target:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                target.write(decoder.decompress(chunk))
                if decoder.eof:
                    break
            target.write(decoder.flush())
        return raw.open("rb"), temp
    return path.open("rb"), temp


def parse_mbr(stream: BinaryIO) -> List[Partition]:
    stream.seek(0)
    sector = stream.read(SECTOR)
    if len(sector) != SECTOR or sector[510:512] != b"\x55\xaa":
        raise ValueError("OpenWrt image does not contain a DOS/MBR signature")
    parts: List[Partition] = []
    for index in range(4):
        entry = sector[446 + index * 16:462 + index * 16]
        kind = entry[4]
        start, count = struct.unpack_from("<II", entry, 8)
        if kind and count:
            parts.append(Partition(f"mbr-p{index + 1}", start, count))
    return parts


def scan_partition(stream: BinaryIO, part: Partition, markers: Iterable[bytes]) -> Dict[str, bool]:
    if part.size_sectors is None:
        return {marker.decode("ascii", "replace"): False for marker in markers}
    stream.seek(part.start_lba * SECTOR)
    remaining = part.size_sectors * SECTOR
    tail = b""
    found = {marker: False for marker in markers}
    while remaining:
        chunk = stream.read(min(1024 * 1024, remaining))
        if not chunk:
            break
        window = tail + chunk
        for marker in found:
            if marker in window:
                found[marker] = True
        tail = window[-max((len(marker) for marker in found), default=1):]
        remaining -= len(chunk)
    return {marker.decode("ascii", "replace"): value for marker, value in found.items()}


def template_strings(path: Path) -> List[str]:
    data = path.read_bytes()
    values = []
    for match in re.finditer(rb"(?:[\x20-\x7e]\x00){3,}", data):
        values.append(match.group().decode("utf-16le", "replace"))
    values.extend(re.findall(r"[ -~]{4,}", data.decode("latin1", "ignore")))
    return sorted(set(values))


def audit_template(template: Path) -> Dict[str, object]:
    required = [
        "MiniLoaderAll.bin", "idbloader.img", "uboot.img", "parameter.txt",
        "config.cfg", "kernel.img", "boot.img", "resource.img", "rootfs.img",
        "userdata.img", "opt.img", "misc.img", "dtbo.img", "info.conf",
    ]
    missing = [name for name in required if not (template / name).is_file()]
    if missing:
        raise ValueError("official template missing: " + ", ".join(missing))

    values, partitions = parse_parameter(template / "parameter.txt")
    layout_errors = audit_layout(partitions)
    config_names = template_strings(template / "config.cfg")
    expected_config_names = [
        "Loader", "MiniLoaderAll.bin", "Parameter", "parameter.txt", "Uboot",
        "uboot.img", "Misc", "misc.img", "Dtbo", "dtbo.img", "Resource",
        "resource.img", "Kernel", "kernel.img", "Boot", "boot.img", "Rootfs",
        "rootfs.img", "Userdata", "userdata.img",
    ]
    config_missing = [name for name in expected_config_names if name not in config_names]
    info = (template / "info.conf").read_text(encoding="ascii")
    return {
        "required_files": required,
        "missing_files": missing,
        "info_conf": info.splitlines(),
        "parameter": values,
        "partitions": [asdict(part) | {"end_lba": part.end_lba, "size_mib": part.size_mib}
                       for part in partitions],
        "layout_errors": layout_errors,
        "config_missing_entries": config_missing,
        "config_entries_verified": not config_missing,
        "sha256": {name: sha256(template / name) for name in required},
        "boot_chain_markers": {
            "miniloader_rk3576": b"rk3576" in (template / "MiniLoaderAll.bin").read_bytes(),
            "miniloader_nanopi_m5": b"board=nanopi_m5" in (template / "MiniLoaderAll.bin").read_bytes(),
            "uboot_fit": b"FIT Image with ATF/OP-TEE/U-Boot/MCU" in (template / "uboot.img").read_bytes(),
            "uboot_nanopi_m5": b"rk3576-nanopi-m5" in (template / "uboot.img").read_bytes(),
            "kernel_friendlywrt_6_1": b"Linux version 6.1.141" in (template / "kernel.img").read_bytes(),
            "rootfs_android_sparse": (template / "rootfs.img").read_bytes()[:4] == SPARSE_MAGIC,
        },
    }


def audit_openwrt(image: Path) -> Dict[str, object]:
    stream, temp = open_image(image)
    try:
        parts = parse_mbr(stream)
        markers: Dict[str, bool] = {}
        if len(parts) >= 1:
            markers.update(scan_partition(stream, parts[0], FIT_MARKERS))
        rootfs_magic = False
        if len(parts) >= 2:
            stream.seek(parts[1].start_lba * SECTOR)
            rootfs_magic = stream.read(4) == SQUASHFS_MAGIC
        stream.seek(0, 2)
        size = stream.tell()
        return {
            "sha256": sha256(image),
            "size_bytes": size if not image.name.endswith(".gz") else None,
            "partition_table": "MBR",
            "partitions": [asdict(part) | {"end_lba": part.end_lba, "size_mib": part.size_mib}
                           for part in parts],
            "kernel_markers": markers,
            "rootfs_squashfs": rootfs_magic,
        }
    finally:
        stream.close()
        temp.cleanup()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", type=Path, required=True,
                        help="extracted official R76S USB template directory")
    parser.add_argument("--openwrt-image", type=Path, required=True,
                        help="Run #24 OpenWrt sysupgrade image (.img or .img.gz)")
    parser.add_argument("--output", type=Path, required=True,
                        help="JSON audit/plan output")
    args = parser.parse_args()

    report = {
        "tool": "r76s-rkdev-gpt-audit",
        "status": "BLOCKED",
        "installer_emitted": False,
        "template": audit_template(args.template),
        "openwrt": audit_openwrt(args.openwrt_image),
        "gates": {
            "template_layout_non_overlapping": False,
            "openwrt_is_r76s": False,
            "same_partition_contract": False,
            "same_kernel_contract": False,
            "same_rootfs_contract": False,
            "non_production_hardware_boot_test": False,
        },
        "blocking_reasons": [
            "Official template is GPT/multi-partition; OpenWrt artifact is MBR/two-partition.",
            "Official template kernel/boot contract is FriendlyWrt Linux 6.1.141; target is OpenWrt Linux 7.3.9.",
            "Official rootfs is Android sparse; target rootfs is OpenWrt SquashFS.",
            "No reviewed conversion contract proves SPL/U-Boot/FIT/DTS/bootargs compatibility.",
            "No non-production R76S boot test has been performed.",
        ],
    }
    template = report["template"]
    openwrt = report["openwrt"]
    report["gates"]["template_layout_non_overlapping"] = not template["layout_errors"]
    report["gates"]["openwrt_is_r76s"] = all(openwrt["kernel_markers"].get(marker, False)
                                               for marker in (
                                                   "ARM64 OpenWrt FIT",
                                                   "friendlyarm,nanopi-r76s",
                                                   "Linux-7.3.9",
                                               ))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "installer_emitted": report["installer_emitted"],
        "output": str(args.output),
        "template_layout_non_overlapping": report["gates"]["template_layout_non_overlapping"],
        "openwrt_is_r76s": report["gates"]["openwrt_is_r76s"],
    }, ensure_ascii=False))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
