#!/usr/bin/env python3
"""Audit the static boot contract before any R76S GPT installer is emitted.

This is a safety gate, not an image builder.  It compares the locked FriendlyARM
U-Boot source/configuration with the actual Run #24 OpenWrt artifact and the
official R76S GPT template.  It intentionally remains BLOCKED until a reviewed
GPT conversion contract and a non-production hardware boot test exist.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple


ROOT = Path(__file__).resolve().parents[1]
GPT_AUDIT = ROOT / "scripts" / "r76s-rkdev-gpt-audit.py"


def load_gpt_audit():
    spec = importlib.util.spec_from_file_location("r76s_rkdev_gpt_audit", GPT_AUDIT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {GPT_AUDIT}")
    module = importlib.util.module_from_spec(spec)
    # dataclasses in the imported module resolve annotations through sys.modules.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def source_checks(uboot_defconfig: Path, uboot_dts: Path, uboot_uboot_dtsi: Path,
                  openwrt_profile: Path, openwrt_dts_patch: Path) -> Dict[str, bool]:
    def has(path: Path, *markers: str) -> bool:
        text = read(path)
        return all(marker in text for marker in markers)

    return {
        "uboot_defconfig_rk3576_fit_gpt_mmc": has(
            uboot_defconfig,
            "CONFIG_ROCKCHIP_RK3576=y",
            "CONFIG_ROCKCHIP_FIT_IMAGE=y",
            "CONFIG_CMD_GPT=y",
            "CONFIG_MMC_SDHCI_ROCKCHIP=y",
        ),
        "uboot_defconfig_android_vendor_flow": has(
            uboot_defconfig,
            "CONFIG_ANDROID_BOOTLOADER=y",
            "CONFIG_ANDROID_AVB=y",
            "CONFIG_ROCKCHIP_VENDOR_PARTITION=y",
        ),
        "uboot_dts_rk3576_and_nanopi_m5": has(
            uboot_dts,
            'compatible = "friendlyelec,nanopi-m5"',
            '"rockchip,rk3576"',
            "&sdmmc",
            "&sfc1",
        ),
        "uboot_dtsi_emmc_hs400_and_spi": has(
            uboot_uboot_dtsi,
            "mmc-hs400-1_8v",
            "mmc-hs400-enhanced-strobe",
            "&sdhci",
            "&sfc0",
        ),
        "openwrt_profile_r76s_generic_rk3576": has(
            openwrt_profile,
            "define Device/friendlyarm_nanopi-r76s",
            "$(Device/rk3576)",
            "UBOOT_DEVICE_NAME := generic-rk3576",
        ),
        "openwrt_dts_r76s_emmc_and_pcie": has(
            openwrt_dts_patch,
            'model = "FriendlyElec NanoPi R76S"',
            '"friendlyarm,nanopi-r76s"',
            '"rockchip,rk3576"',
            "mmc-hs400-enhanced-strobe",
            "rtl8125",
        ),
    }


def binary_checks(uboot_img: Path) -> Dict[str, bool]:
    text = uboot_img.read_bytes().decode("latin1", "ignore")
    return {
        "official_bootcmd_is_android_then_distro": (
            "bootcmd=boot_fit;boot_android ${devtype} ${devnum};bootrkp;run distro_bootcmd;"
            in text
        ),
        "official_has_gpt_partition_environment": (
            "name=kernel,size=32M" in text
            and "name=system,size=2048M" in text
        ),
        "official_scans_boot_scripts": (
            "boot_scripts=boot.scr.uimg boot.scr" in text
            and "scan_dev_for_boot_part" in text
        ),
        "official_boot_order_prefers_sd_then_emmc": (
            "boot_targets=mmc1 mmc0" in text
            and "Boot from SDcard" in text
        ),
        "official_spi_path_present": "fspi_nor" in text or "rksfc" in text,
    }


def openwrt_checks(openwrt_report: Dict[str, object]) -> Dict[str, bool]:
    markers = openwrt_report["kernel_markers"]
    return {
        "openwrt_mbr": openwrt_report["partition_table"] == "MBR",
        "openwrt_r76s_fit": all(
            markers.get(marker, False)
            for marker in (
                "ARM64 OpenWrt FIT",
                "friendlyarm,nanopi-r76s",
                "Linux-6.12.112",
            )
        ),
        "openwrt_rootfs_squashfs": bool(openwrt_report["rootfs_squashfs"]),
        "openwrt_two_partitions": len(openwrt_report["partitions"]) == 2,
    }


def audit_contract(template: Path, openwrt_image: Path, uboot_defconfig: Path,
                   uboot_dts: Path, uboot_uboot_dtsi: Path,
                   openwrt_profile: Path, openwrt_dts_patch: Path) -> Dict[str, object]:
    gpt = load_gpt_audit()
    template_report = gpt.audit_template(template)
    openwrt_report = gpt.audit_openwrt(openwrt_image)
    source = source_checks(
        uboot_defconfig, uboot_dts, uboot_uboot_dtsi, openwrt_profile,
        openwrt_dts_patch,
    )
    binary = binary_checks(template / "uboot.img")
    image = openwrt_checks(openwrt_report)

    # This gate deliberately does not infer equivalence from matching SoC names.
    # The missing conversion and hardware evidence are required for emission.
    gates = {
        "official_gpt_is_non_overlapping": not template_report["layout_errors"],
        "source_markers_present": all(source.values()),
        "official_uboot_boot_path_matches_openwrt": False,
        "gpt_conversion_contract_reviewed": False,
        "non_production_hardware_boot_test": False,
    }
    return {
        "tool": "r76s-boot-contract-audit",
        "status": "BLOCKED",
        "installer_emitted": False,
        "hardware_boot_tested": "NOT TESTED",
        "inputs": {
            "template": str(template),
            "template_sha256": sha256(template.parent.parent / "rk3576-usb-friendlywrt-25.12-20260806.zip")
            if (template.parent.parent / "rk3576-usb-friendlywrt-25.12-20260806.zip").exists()
            else None,
            "openwrt_image": str(openwrt_image),
            "openwrt_image_sha256": sha256(openwrt_image),
        },
        "locked_sources": {
            "friendlyarm_uboot": "52441a9e0669a4282dde60e807f4b95a150441e4",
            "friendlyarm_rkbin": "449f9ffceaadd2a7bcc4847c5903f563f601d49e",
            "openwrt": "64900e756efa667774214f9c6b17c113222e01f7",
        },
        "source_checks": source,
        "official_uboot_binary_checks": binary,
        "openwrt_image_checks": image,
        "official_template": template_report,
        "openwrt_image": openwrt_report,
        "gates": gates,
        "blocking_reasons": [
            "Official U-Boot bootcmd is Android/vendor-first; static presence of boot.scr scanning does not prove the OpenWrt script is reached.",
            "Official GPT rootfs is a named GPT partition at a different contract than OpenWrt's MBR partition 2 PARTUUID boot argument.",
            "OpenWrt boot.scr loads kernel.img from partition 1 and derives root=PARTUUID from partition 2; this cannot be copied unchanged to the official GPT map.",
            "No reviewed conversion defines kernel/boot/resource/rootfs packaging for the official U-Boot flow.",
            "No non-production NanoPi R76S has booted the converted image; hardware status remains NOT TESTED.",
        ],
        "file_sha256": {
            "uboot_defconfig": sha256(uboot_defconfig),
            "uboot_dts": sha256(uboot_dts),
            "uboot_uboot_dtsi": sha256(uboot_uboot_dtsi),
            "openwrt_profile": sha256(openwrt_profile),
            "openwrt_dts_patch": sha256(openwrt_dts_patch),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--openwrt-image", type=Path, required=True)
    parser.add_argument("--uboot-defconfig", type=Path, required=True)
    parser.add_argument("--uboot-dts", type=Path, required=True)
    parser.add_argument("--uboot-uboot-dtsi", type=Path, required=True)
    parser.add_argument("--openwrt-profile", type=Path, required=True)
    parser.add_argument("--openwrt-dts-patch", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit_contract(
        args.template, args.openwrt_image, args.uboot_defconfig, args.uboot_dts,
        args.uboot_uboot_dtsi, args.openwrt_profile, args.openwrt_dts_patch,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "installer_emitted": report["installer_emitted"],
        "output": str(args.output),
        "gates": report["gates"],
    }, ensure_ascii=False))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
