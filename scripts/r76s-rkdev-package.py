#!/usr/bin/env python3
"""Build a statically-audited, candidate RKDevTool package for NanoPi R76S.

This tool deliberately emits a *candidate* package only.  It never writes a
device, touches SPI, creates update.img, or claims hardware boot success.
The official loader and U-Boot are copied byte-for-byte; only the GPT
parameter's bootable attribute and the system partitions are generated.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import tempfile
import time
import zlib
from pathlib import Path


SECTOR = 512
EXPECTED_OPENWRT_SHA256 = (
    "285d73b3db511ad716721aa3d5599f4cab51fc69faecabd7baadf8eaed9e1097"
)
EXPECTED_TEMPLATE_ZIP_SHA256 = (
    "4f304dc89b2c3041bc805dced981c1ba632c989fd02d2340bcd478bcab381750"
)
REQUIRED_TEMPLATE = (
    "MiniLoaderAll.bin", "uboot.img", "misc.img", "dtbo.img", "resource.img",
    "parameter.txt", "config.cfg",
)
SUPPORTING_TEMPLATE = ("idbloader.img", "config.ini", "info.conf")
FIT_MARKERS = (b"ARM64 OpenWrt FIT", b"friendlyarm,nanopi-r76s", b"Linux-7.3.9")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def gunzip_first_member(src: Path, dst: Path) -> None:
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    with src.open("rb") as source, dst.open("wb") as target:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            target.write(decoder.decompress(chunk))
            if decoder.eof:
                break
        target.write(decoder.flush())


def image_partitions(raw: Path) -> dict[int, tuple[int, int]]:
    with raw.open("rb") as stream:
        sector = stream.read(SECTOR)
    if sector[510:512] != b"\x55\xaa":
        raise ValueError("OpenWrt input is not an MBR image")
    parts: dict[int, tuple[int, int]] = {}
    for index in range(4):
        entry = sector[446 + index * 16:462 + index * 16]
        kind = entry[4]
        start, count = struct.unpack_from("<II", entry, 8)
        if kind and count:
            parts[index + 1] = (start, count)
    return parts


def extract_openwrt_inputs(image: Path, kernel: Path, boot_script: Path, rootfs: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="r76s-rkdev-extract-") as work:
        raw = Path(work) / "image.raw"
        gunzip_first_member(image, raw) if image.name.endswith(".gz") else shutil.copy2(image, raw)
        parts = image_partitions(raw)
        if set(parts) != {1, 2}:
            raise ValueError(f"expected exactly MBR p1/p2, found {sorted(parts)}")
        p1_start, p1_count = parts[1]
        p2_start, p2_count = parts[2]
        with raw.open("rb") as stream:
            stream.seek(p2_start * SECTOR)
            rootfs.write_bytes(stream.read(p2_count * SECTOR))
            p1 = Path(work) / "p1.img"
            stream.seek(p1_start * SECTOR)
            p1.write_bytes(stream.read(p1_count * SECTOR))
        seven = shutil.which("7zz") or shutil.which("7z")
        if not seven:
            raise RuntimeError("7zz/7z is required to extract the OpenWrt ext2 boot partition")
        extracted = Path(work) / "p1"
        subprocess.run([seven, "x", "-y", f"-o{extracted}", str(p1)], check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        found_kernel = next(extracted.rglob("kernel.img"), None)
        found_script = next(extracted.rglob("boot.scr"), None)
        if not found_kernel or not found_script:
            raise ValueError("OpenWrt p1 does not contain kernel.img and boot.scr")
        shutil.copy2(found_kernel, kernel)
        shutil.copy2(found_script, boot_script)


def legacy_script(payload: bytes) -> bytes:
    """Create a U-Boot legacy script image without invoking mkimage."""
    magic, _hcrc, timestamp, _size, load, entry, _dcrc, os_id, arch, image_type, comp, name = (
        struct.unpack(">7I4B32s", payload[:64])
    )
    if magic != 0x27051956 or image_type != 6:
        raise ValueError("boot.scr is not a U-Boot legacy script image")
    data = payload[64:]
    # The source image may contain a 4-byte mkimage bookkeeping prefix before
    # the shell text.  Keep only the actual script starting at the first command.
    marker = data.find(b"part uuid ")
    if marker < 0:
        raise ValueError("boot.scr has no part uuid command")
    source = data[marker:].rstrip(b"\0")
    text = source.decode("ascii")
    text = text.replace("${devnum}:2 uuid", "${devnum}:8 uuid")
    text = text.replace("${devnum}:1 ${kernel_addr_r} kernel.img",
                        "${devnum}:6 ${kernel_addr_r} kernel.img")
    text += "\n"
    data = text.encode("ascii")
    dcrc = zlib.crc32(data) & 0xffffffff
    header = struct.pack(">7I4B32s", magic, 0, timestamp or int(time.time()), len(data),
                         load, entry, dcrc, os_id, arch, image_type, comp, name)
    hcrc = zlib.crc32(header) & 0xffffffff
    header = struct.pack(">7I4B32s", magic, hcrc, timestamp or int(time.time()), len(data),
                         load, entry, dcrc, os_id, arch, image_type, comp, name)
    return header + data


def make_ext2_image(path: Path, size_mib: int, label: str, files: dict[str, Path]) -> None:
    with tempfile.TemporaryDirectory(prefix="r76s-boot-stage-") as stage_name:
        stage = Path(stage_name)
        for name, source in files.items():
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        blocks = size_mib * 1024  # 1 KiB blocks
        subprocess.run([
            shutil.which("mke2fs") or "mke2fs", "-q", "-F", "-t", "ext2",
            "-b", "1024", "-L", label, "-d", str(stage), str(path), str(blocks),
        ], check=True)
    expected = size_mib * 1024 * 1024
    if path.stat().st_size != expected:
        raise ValueError(f"{path.name} size {path.stat().st_size} != {expected}")


def make_zero_image(path: Path, size_mib: int) -> None:
    with path.open("wb") as stream:
        stream.truncate(size_mib * 1024 * 1024)


def add_bootable_attribute(parameter: str) -> str:
    needle = "(boot)"
    if "(boot:bootable)" in parameter:
        return parameter
    if needle not in parameter:
        raise ValueError("official parameter has no boot partition")
    return parameter.replace(needle, "(boot:bootable)", 1)


def copy_required_template(template: Path, output: Path) -> None:
    for name in REQUIRED_TEMPLATE + SUPPORTING_TEMPLATE:
        source = template / name
        if not source.is_file():
            raise FileNotFoundError(source)
        shutil.copy2(source, output / name)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--openwrt-image", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--template-zip", type=Path,
                        help="official ZIP, used to prove the template hash")
    parser.add_argument("--expected-template-sha256", default=EXPECTED_TEMPLATE_ZIP_SHA256)
    parser.add_argument("--expected-openwrt-sha256",
                        help="expected SHA256 from the same cloud build artifact")
    parser.add_argument("--source-build-info", type=Path,
                        help="BuildInfo.json emitted by the same cloud build")
    args = parser.parse_args()
    template = args.template.resolve()
    image = args.openwrt_image.resolve()
    output = args.output.resolve()
    if args.template_zip:
        actual = sha256(args.template_zip.resolve())
        if actual != args.expected_template_sha256:
            raise SystemExit(f"official template SHA256 mismatch: {actual}")
    actual_image = sha256(image)
    expected_image = args.expected_openwrt_sha256 or EXPECTED_OPENWRT_SHA256
    if actual_image != expected_image:
        raise SystemExit(f"OpenWrt image SHA256 mismatch: {actual_image} != {expected_image}")
    if not args.source_build_info:
        raise SystemExit("BuildInfo is mandatory")
    source_info = json.loads(args.source_build_info.resolve().read_text(encoding="utf-8"))
    if source_info["kernel_release"] != "7.3.9" or source_info["project_id"] != "taipeione.r76s.openwrt.v2":
        raise SystemExit("wrong kernel or project")
    if (source_info.get("repository") != "Taipeione/iStoreOS-R76S-Custom" or
            source_info.get("device") != "friendlyarm_nanopi-r76s" or
            source_info.get("target") != "rockchip/armv8" or
            type(source_info.get("source_run")) is not int or source_info["source_run"] <= 0):
        raise SystemExit("missing build identity or wrong target")
    if "GITHUB_RUN_ID" in os.environ and (
            str(source_info["source_run"]) != os.environ["GITHUB_RUN_ID"] or
            source_info.get("source_commit") != os.environ["GITHUB_SHA"]):
        raise SystemExit("source firmware from another build")
    for name in REQUIRED_TEMPLATE:
        if not (template / name).is_file():
            raise SystemExit(f"missing official template file: {name}")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="r76s-rkdev-stage-") as stage_name:
        stage = Path(stage_name)
        kernel = stage / "openwrt-fit.img"
        source_script = stage / "source-boot.scr"
        source_rootfs = stage / "openwrt-rootfs.img"
        extract_openwrt_inputs(image, kernel, source_script, source_rootfs)
        kernel_bytes = kernel.read_bytes()
        if not all(marker in kernel_bytes for marker in FIT_MARKERS):
            raise SystemExit("extracted OpenWrt kernel.img is not the locked R76S FIT")
        script = stage / "boot.scr"
        script.write_bytes(legacy_script(source_script.read_bytes()))
        boot_img = stage / "boot.img"
        make_ext2_image(boot_img, 32, "boot", {"kernel.img": kernel, "boot.scr": script})
        # The official boot_fit/bootrkp path must not accidentally boot the
        # FriendlyWrt Android kernel before distro_bootcmd reaches boot.scr.
        # A zero-filled kernel partition is therefore an intentional sentinel;
        # the real OpenWrt FIT is in the boot partition and is loaded by boot.scr.
        kernel_partition = stage / "kernel.img"
        make_zero_image(kernel_partition, 40)
        rootfs = stage / "rootfs.img"
        shutil.copy2(source_rootfs, rootfs)
        userdata = stage / "userdata.img"
        opt = stage / "opt.img"
        make_ext2_image(userdata, 1536, "userdata", {})
        make_ext2_image(opt, 16, "opt", {})

        copy_required_template(template, output)
        for name, source in {
            "kernel.img": kernel_partition, "boot.img": boot_img,
            "rootfs.img": rootfs, "userdata.img": userdata, "opt.img": opt,
        }.items():
            shutil.copy2(source, output / name)
        parameter = (output / "parameter.txt").read_text(encoding="ascii")
        (output / "parameter.txt").write_text(add_bootable_attribute(parameter), encoding="ascii")
        # The official config.cfg is binary and maps these exact basenames.
        # Keep it byte-for-byte; no synthetic cfg format is emitted.
        docs = Path(__file__).resolve().parents[1] / "docs"
        shutil.copy2(docs / "R76S-V2.0.0-RKDEV-CANDIDATE-AUDIT.md", output / "RKDEV-CANDIDATE-AUDIT.md")
        shutil.copy2(docs / "R76S-V2.0.0-RKDEV-WINDOWS-GUIDE.md", output / "RKDEV-WINDOWS-GUIDE.md")
        shutil.copy2(docs / "R76S-V2.0.0-RKDEV-RECOVERY-GUIDE.md", output / "RKDEV-RECOVERY-GUIDE.md")
        manifest = {
            "status": "CANDIDATE_STATIC_ONLY",
            "hardware_boot_tested": "NOT TESTED",
            "production_write_performed": False,
            "spi_write_performed": False,
            "update_img_emitted": False,
            "version": "R76S-V2.0.0",
            "device": "FriendlyELEC NanoPi R76S",
            "soc": "RK3576",
            "openwrt_image_sha256": actual_image,
            "template_zip_sha256": args.expected_template_sha256,
            "boot_contract": {
                "loader": "official MiniLoaderAll.bin, copied unchanged",
                "uboot": "official uboot.img, copied unchanged",
                "kernel_partition": "p5 kernel: zero sentinel to force vendor path failure; not an OS image",
                "boot_partition": "p6 boot: ext2, GPT bootable attribute, contains boot.scr and OpenWrt FIT kernel.img",
                "rootfs_partition": "p8 rootfs: raw OpenWrt SquashFS",
                "boot_script_root_partition": 8,
                "boot_script_kernel_partition": 6,
                "root_argument": "PARTUUID resolved at U-Boot runtime via part uuid",
                "fallback_path": "U-Boot distro_bootcmd -> part list -bootable -> /boot.scr",
            },
            "partitions": {
                "uboot": {"start_lba": 16384, "size_mib": 4, "source": "official uboot.img"},
                "misc": {"start_lba": 24576, "size_mib": 4, "source": "official misc.img"},
                "dtbo": {"start_lba": 32768, "size_mib": 4, "source": "official dtbo.img"},
                "resource": {"start_lba": 40960, "size_mib": 16, "source": "official resource.img"},
                "kernel": {"start_lba": 73728, "size_mib": 40, "source": "generated zero sentinel"},
                "boot": {"start_lba": 155648, "size_mib": 32, "source": "generated ext2"},
                "recovery": {"start_lba": 221184, "size_mib": 32, "source": "not written by config.cfg"},
                "rootfs": {"start_lba": 286720, "size_mib": 1280, "source": f"Run {source_info['source_run']} SquashFS, 512 MiB payload"},
                "userdata": {"start_lba": 2908160, "size_mib": 1536, "source": "generated ext2"},
                "opt": {"start_lba": 6053888, "size_mib": "grow", "source": "generated ext2 seed"},
            },
            "files": {},
            "blocking_conditions": [
                "No non-production R76S has executed RKDevTool with this exact package.",
                "Official boot_fit/boot_android/bootrkp fallback ordering is source/binary-audited but not board-executed.",
                "RKDevTool parameter parser acceptance of boot:bootable for this exact FriendlyELEC package is not board-tested.",
                "SPI/eMMC write boundary is static-only until a non-production flash log is captured.",
            ],
        }
        build_info = {
            "version": "R76S-V2.0.0",
            "artifact_kind": "R76S-V2.0.0-RKDEV-CANDIDATE",
            "status": "CANDIDATE_STATIC_ONLY",
            "repository": "Taipeione/iStoreOS-R76S-Custom",
            "project_id": source_info["project_id"],
            "source_commit": source_info["source_commit"],
            "source_run": source_info["source_run"],
            "openwrt_version": source_info["openwrt_version"],
            "openwrt_commit": source_info["openwrt_commit"],
            "kernel_release": source_info["kernel_release"],
            "target": source_info["target"],
            "device": source_info["device"],
            "soc": "RK3576",
            "template_zip_sha256": args.expected_template_sha256,
            "source_sysupgrade_sha256": actual_image,
            "hardware_boot_tested": "NOT TESTED",
            "emmc_write_performed": False,
            "spi_write_performed": False,
            "update_img_emitted": False,
        }
        (output / "BuildInfo.json").write_text(
            json.dumps(build_info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        for path in sorted(output.iterdir()):
            if path.is_file() and path.name not in {"manifest.json", "SHA256SUMS"}:
                manifest["files"][path.name] = {"bytes": path.stat().st_size, "sha256": sha256(path)}
        (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (output / "SHA256SUMS").write_text("", encoding="ascii")
        lines = []
        for path in sorted(output.iterdir()):
            if path.name != "SHA256SUMS" and path.is_file():
                lines.append(f"{sha256(path)}  {path.name}")
        (output / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="ascii")
    print(json.dumps({"status": "CANDIDATE_STATIC_ONLY", "output": str(output), "files": len(list(output.iterdir()))}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
