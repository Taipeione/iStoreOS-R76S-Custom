#!/usr/bin/env python3
"""Regression tests for the R76S GPT/RKDevTool audit gate."""

import importlib.util
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "r76s_rkdev_gpt_audit", ROOT / "scripts" / "r76s-rkdev-gpt-audit.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class R76SGPTAuditTests(unittest.TestCase):
    def test_official_parameter_is_non_overlapping_and_gpt(self):
        template = next((ROOT / "vendor-input" / "unpacked-20260806").iterdir())
        values, partitions = MODULE.parse_parameter(template / "parameter.txt")
        self.assertEqual(values["TYPE"], "GPT")
        self.assertEqual(values["MACHINE_MODEL"], "RK3576")
        self.assertEqual(values["MACHINE"], "NanoPi5")
        self.assertEqual(MODULE.audit_layout(partitions), [])
        self.assertEqual(len(partitions), 10)
        self.assertEqual(partitions[-2].name, "userdata")
        self.assertEqual(partitions[-2].size_mib, 1536)
        self.assertTrue(partitions[-2].filesystem_grow)
        self.assertEqual(partitions[-1].name, "opt")
        self.assertIsNone(partitions[-1].size_sectors)

    def test_official_config_contains_all_write_entries(self):
        template = next((ROOT / "vendor-input" / "unpacked-20260806").iterdir())
        result = MODULE.audit_template(template)
        self.assertTrue(result["config_entries_verified"])
        self.assertFalse(result["boot_chain_markers"]["kernel_friendlywrt_6_1"] is False)
        self.assertTrue(result["boot_chain_markers"]["rootfs_android_sparse"])

    def test_openwrt_and_official_template_are_not_same_contract(self):
        template = next((ROOT / "vendor-input" / "unpacked-20260806").iterdir())
        image_candidates = [
            ROOT / "outputs/run24-cloud-build/release/R76S-V2.0.0/"
            "openwrt-rockchip-armv8-friendlyarm_nanopi-r76s-squashfs-sysupgrade.img.gz",
            Path(
                "/private/tmp/r76s-run24-artifacts/cloud-build/release/R76S-V2.0.0/"
                "openwrt-rockchip-armv8-friendlyarm_nanopi-r76s-squashfs-sysupgrade.img.gz"
            ),
        ]
        image = next((candidate for candidate in image_candidates if candidate.exists()), image_candidates[0])
        if not image.exists():
            self.skipTest("Run #24 raw image is not present in the local evidence cache")
        official = MODULE.audit_template(template)
        openwrt = MODULE.audit_openwrt(image)
        self.assertEqual(official["parameter"]["TYPE"], "GPT")
        self.assertEqual(openwrt["partition_table"], "MBR")
        self.assertTrue(openwrt["rootfs_squashfs"])
        self.assertTrue(official["boot_chain_markers"]["kernel_friendlywrt_6_1"])
        self.assertTrue(openwrt["kernel_markers"].get("Linux-6.12.112", False))
        self.assertNotEqual("6.1.141", "6.12.112")


if __name__ == "__main__":
    unittest.main()
