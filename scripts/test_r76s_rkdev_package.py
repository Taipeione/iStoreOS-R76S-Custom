#!/usr/bin/env python3
"""Static regression tests for the R76S RKDevTool candidate builder."""

import importlib.util
import json
import os
import struct
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "r76s_rkdev_package", ROOT / "scripts" / "r76s-rkdev-package.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


PACKAGE = Path(os.environ.get(
    "R76S_RKDEV_PACKAGE",
    str(ROOT / "outputs" / "rkdev-candidate" / "R76S-V2.0.0-RKDEV"),
))
BOOT_SCRIPT = Path(os.environ["R76S_RKDEV_BOOT_SCRIPT"]) if os.environ.get(
    "R76S_RKDEV_BOOT_SCRIPT"
) else None


class R76SRKDevPackageTests(unittest.TestCase):
    def test_legacy_script_retargets_gpt_partitions(self):
        source = (Path("/private/tmp/r76s-extract-qhuy/p1/boot.scr")
                  if Path("/private/tmp/r76s-extract-qhuy/p1/boot.scr").exists()
                  else None)
        if BOOT_SCRIPT is not None:
            text = BOOT_SCRIPT.read_bytes()[64:].decode("ascii", "ignore")
            self.assertIn("${devnum}:8 uuid", text)
            self.assertIn("${devnum}:6 ${kernel_addr_r} kernel.img", text)
            return
        if source is None:
            self.skipTest("Run #24 extraction cache is not present")
        result = MODULE.legacy_script(source.read_bytes())
        self.assertEqual(struct.unpack(">I", result[:4])[0], 0x27051956)
        text = result[64:].decode("ascii")
        self.assertIn("${devnum}:8 uuid", text)
        self.assertIn("${devnum}:6 ${kernel_addr_r} kernel.img", text)
        self.assertNotIn("${devnum}:2 uuid", text)
        self.assertNotIn("${devnum}:1 ${kernel_addr_r}", text)

    def test_candidate_manifest_has_explicit_blockers(self):
        manifest = PACKAGE / "manifest.json"
        if not manifest.exists():
            self.skipTest("candidate package has not been generated")
        data = json.loads(manifest.read_text())
        self.assertEqual(data["status"], "CANDIDATE_STATIC_ONLY")
        self.assertEqual(data["hardware_boot_tested"], "NOT TESTED")
        self.assertFalse(data["production_write_performed"])
        self.assertFalse(data["spi_write_performed"])
        self.assertFalse(data["update_img_emitted"])
        self.assertEqual(data["boot_contract"]["boot_script_root_partition"], 8)
        self.assertEqual(data["boot_contract"]["boot_script_kernel_partition"], 6)
        self.assertGreaterEqual(len(data["blocking_conditions"]), 3)

    def test_candidate_checksums_and_parameter(self):
        parameter = PACKAGE / "parameter.txt"
        if not parameter.exists():
            self.skipTest("candidate package has not been generated")
        text = parameter.read_text()
        self.assertIn("TYPE: GPT", text)
        self.assertIn("(boot:bootable)", text)
        self.assertIn("@0x00046000(rootfs)", text)
        sums = (PACKAGE / "SHA256SUMS").read_text().splitlines()
        self.assertTrue(sums)
        for line in sums:
            digest, name = line.split("  ", 1)
            self.assertEqual(digest, MODULE.sha256(PACKAGE / name))


if __name__ == "__main__":
    unittest.main()
