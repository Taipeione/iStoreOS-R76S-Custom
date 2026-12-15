#!/usr/bin/env python3
"""Fail-closed tests for the real-hardware evidence packager."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/r76s-hardware-evidence.py"


class HardwareEvidenceTests(unittest.TestCase):
    def test_missing_operator_evidence_never_passes_hardware(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            observations = root / "observations"
            observations.mkdir()
            (observations / "model.txt").write_text("FriendlyElec NanoPi R76S\n")
            (observations / "compatible.txt").write_text("rockchip,rk3576\n")
            (observations / "live-checks.env").write_text(
                "PARTITION_TABLE=PASS\nROOT_MOUNT=PASS\nEMMC_ROOT=PASS\n"
                "ROOT_PARTUUID=PASS\nDUAL_2P5G=PASS\n"
            )
            for filename in ("partitions.txt", "mounts.txt", "block-identifiers.txt", "link-drivers.txt"):
                (observations / filename).write_text("live observation\n")
            output = root / "evidence"
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--observations", str(observations), "--output", str(output)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads((output / "HardwareEvidence.json").read_text())
            self.assertFalse(payload["hardware_boot_tested"])
            for name in ("rkdevtool_download", "reboot", "powerloss_recovery", "ota_boundary"):
                self.assertEqual(payload["tests"][name]["status"], "NOT_TESTED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
