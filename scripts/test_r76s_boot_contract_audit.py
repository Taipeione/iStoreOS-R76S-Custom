#!/usr/bin/env python3
"""Regression tests for the R76S boot-contract safety gate."""

import importlib.util
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "r76s_boot_contract_audit", ROOT / "scripts" / "r76s-boot-contract-audit.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class R76SBootContractTests(unittest.TestCase):
    def setUp(self):
        self.template = next((ROOT / "vendor-input" / "unpacked-20260806").iterdir())
        self.openwrt = ROOT / "outputs/run24-cloud-build/release/R76S-V2.0.0/" \
            "openwrt-rockchip-armv8-friendlyarm_nanopi-r76s-squashfs-sysupgrade.img.gz"
        self.lock = ROOT / "vendor-input/source-lock"
        self.uboot = self.lock / "uboot-rockchip-52441a9e"
        self.openwrt_source = ROOT / "work/build-v2/source"

    def test_static_contract_is_detected_but_not_promoted(self):
        if not self.openwrt.exists():
            self.skipTest("Run #24 artifact is not present in the local evidence cache")
        report = MODULE.audit_contract(
            self.template,
            self.openwrt,
            self.uboot / "configs/nanopi_m5_defconfig",
            self.uboot / "arch/arm/dts/rk3576-nanopi-m5.dts",
            self.uboot / "arch/arm/dts/rk3576-u-boot.dtsi",
            self.openwrt_source / "target/linux/rockchip/image/armv8.mk",
            next((self.openwrt_source / "target/linux/rockchip/patches-6.12").glob(
                "052-v6.19-arm64-dts-rockchip-Add-devicetree-for-the-FriendlyElec-Na*.patch"
            )),
        )
        self.assertEqual(report["status"], "BLOCKED")
        self.assertFalse(report["installer_emitted"])
        self.assertTrue(report["gates"]["official_gpt_is_non_overlapping"])
        self.assertTrue(report["gates"]["source_markers_present"])
        self.assertFalse(report["gates"]["official_uboot_boot_path_matches_openwrt"])
        self.assertFalse(report["gates"]["non_production_hardware_boot_test"])

    def test_gate_does_not_treat_soc_match_as_contract_match(self):
        self.assertFalse(MODULE.openwrt_checks({
            "partition_table": "GPT",
            "partitions": [{"name": "rootfs"}],
            "rootfs_squashfs": True,
            "kernel_markers": {
                "ARM64 OpenWrt FIT": True,
                "friendlyarm,nanopi-r76s": True,
                "Linux-6.12.112": True,
            },
        })["openwrt_mbr"])


if __name__ == "__main__":
    unittest.main()
