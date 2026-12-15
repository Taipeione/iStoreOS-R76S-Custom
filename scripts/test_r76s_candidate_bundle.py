#!/usr/bin/env python3
"""Tests for candidate-only packaging without hardware claims."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/r76s-candidate-bundle.py"


class CandidateBundleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.artifacts = self.root / "artifacts"
        self.release = self.artifacts / "cloud-build" / "R76S-V2.0.0"
        self.release.mkdir(parents=True)
        (self.release / "firmware.img.gz").write_bytes(b"firmware")
        (self.release / "firmware.manifest").write_text(
            "base-files - 1\nluci-app-r76s-scheduled-reboot - 1\n"
        )
        (self.release / "TestPlan.md").write_text("test plan\n")
        (self.release / "Version").write_text("R76S-V2.0.0\n")
        (self.release / "BuildInfo.json").write_text(json.dumps({
            "version": "R76S-V2.0.0",
            "target": "rockchip/armv8",
            "device": "friendlyarm_nanopi-r76s",
            "hardware_boot_tested": "NOT TESTED",
        }))
        firmware_sha = hashlib.sha256(b"firmware").hexdigest()
        (self.release / "SHA256SUMS").write_text(f"{firmware_sha}  firmware.img.gz\n")
        audit = self.artifacts / "emmc" / "EMMC-INSTALL-AUDIT.md"
        audit.parent.mkdir()
        audit.write_text("PASS_STATIC_ONLY\nRELEASE_ELIGIBLE: NO\nHARDWARE BOOT TESTED: NOT TESTED\n")
        (self.artifacts / "emmc" / "R76S-V2.0.0-RKDEV.zip").write_bytes(b"candidate")

    def tearDown(self):
        self.temp.cleanup()

    def test_bundle_has_candidate_markers_and_verified_sums(self):
        output = self.root / "candidate"
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--artifacts", str(self.artifacts), "--output", str(output),
             "--source-run", "49288601867", "--source-run-number", "30"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        info = json.loads((output / "BuildInfo.json").read_text())
        self.assertEqual(info["artifact_status"], "CANDIDATE_STATIC_ONLY")
        self.assertEqual(info["hardware_boot_tested"], "NOT TESTED")
        self.assertFalse(info["release_eligible"])
        status = (output / "CandidateStatus.md").read_text()
        self.assertIn("CANDIDATE_STATIC_ONLY", status)
        self.assertIn("HARDWARE BOOT TESTED: NOT TESTED", status)
        self.assertIn("RELEASE_ELIGIBLE: NO", status)
        self.assertEqual(subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=output, check=False).returncode, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
