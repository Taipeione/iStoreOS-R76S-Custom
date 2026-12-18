#!/usr/bin/env python3
"""Fail-closed regression tests for the final R76S release gate."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts/r76s-release-gate.py"
TEST_NAMES = (
    "gpt_partition_contract",
    "kernel_rootfs_contract",
    "rkdevtool_download",
    "emmc_boot",
    "root_partuuid_storage",
    "dual_2p5g",
    "reboot",
    "powerloss_recovery",
    "ota_boundary",
)


class ReleaseGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.release = self.root / "release"
        self.release.mkdir()
        (self.release / "firmware.img.gz").write_bytes(b"verified firmware")
        (self.release / "TestPlan.md").write_text("test plan\n")
        (self.release / "Version").write_text("R76S-V2.0.0\n")
        (self.release / "BuildInfo.json").write_text(json.dumps({
            "version": "R76S-V2.0.0",
            "target": "rockchip/armv8",
            "device": "friendlyarm_nanopi-r76s",
            "openwrt_version": "25.12.6",
            "hardware_boot_tested": "NOT TESTED",
        }))
        self.audit = self.root / "EMMC-INSTALL-AUDIT.md"
        self.audit.write_text(
            "Result: PASS\nRELEASE_ELIGIBLE: YES\nHARDWARE BOOT TESTED: PASS\n"
        )
        self.evidence = self.root / "HardwareEvidence.json"
        tests = {}
        for name in TEST_NAMES:
            item = self.root / f"{name}.log"
            item.write_text(f"PASS {name}\n")
            tests[name] = {
                "status": "PASS",
                "evidence_file": item.name,
                "sha256": hashlib.sha256(item.read_bytes()).hexdigest(),
            }
        self.evidence.write_text(json.dumps({
            "schema": "r76s-hardware-evidence/v1",
            "target": "friendlyarm_nanopi-r76s",
            "soc": "RK3576",
            "hardware_boot_tested": True,
            "tests": tests,
        }))
        digest = hashlib.sha256((self.release / "firmware.img.gz").read_bytes()).hexdigest()
        (self.release / "SHA256SUMS").write_text(f"{digest}  firmware.img.gz\n")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_gate(self, *, audit=None, evidence=None, candidate=None):
        cmd = [
            sys.executable, str(GATE),
            "--release", str(self.release),
            "--emmc-audit", str(audit or self.audit),
            "--hardware-evidence", str(evidence or self.evidence),
        ]
        if candidate is None:
            candidate = self.root / "fixture.zip"
            with zipfile.ZipFile(candidate, "w") as archive:
                for name in ("BuildInfo.json", "manifest.json", "SHA256SUMS", "boot.img", "rootfs.img"):
                    archive.writestr(name, "fixture")
        if candidate:
            cmd += ["--candidate", str(candidate)]
        return subprocess.run(cmd, text=True, capture_output=True, check=False)

    def test_all_required_gates_pass(self):
        result = self.run_gate()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("RELEASE_GATE=PASS", result.stdout)

    def test_blocked_gpt_audit_denies_release(self):
        audit = self.root / "blocked.md"
        audit.write_text("Result: BLOCKED\nRELEASE_ELIGIBLE: NO\n")
        self.assertNotEqual(self.run_gate(audit=audit).returncode, 0)

    def test_missing_hardware_evidence_denies_release(self):
        evidence = self.root / "missing.json"
        evidence.write_text("{}")
        self.assertNotEqual(self.run_gate(evidence=evidence).returncode, 0)

    def test_static_candidate_denies_release(self):
        candidate = self.root / "candidate.zip"
        with zipfile.ZipFile(candidate, "w") as archive:
            archive.writestr("BuildInfo.json", '{"artifact_status":"CANDIDATE_STATIC_ONLY"}')
        self.assertNotEqual(self.run_gate(candidate=candidate).returncode, 0)

    def test_absolute_checksum(self):
        sums = self.release / "SHA256SUMS"
        sums.write_text(sums.read_text().replace("firmware.img.gz", str(self.release / "firmware.img.gz")))
        self.assertNotEqual(self.run_gate().returncode, 0)

    def test_conflicting_audit(self):
        self.audit.write_text(self.audit.read_text() + "RELEASE_ELIGIBLE: NO\n")
        self.assertNotEqual(self.run_gate().returncode, 0)

    def test_sha256_mismatch_denies_release(self):
        (self.release / "firmware.img.gz").write_bytes(b"tampered")
        self.assertNotEqual(self.run_gate().returncode, 0)


if __name__ == "__main__":
    unittest.main()
