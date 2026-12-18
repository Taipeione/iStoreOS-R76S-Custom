import unittest
from r76s_delivery import BOUND, JOBS, jobs, bind, verify, review
import tempfile
from pathlib import Path
from unittest.mock import patch


class DeliveryTests(unittest.TestCase):
    def test_no_missing_or_skipped_job(self):
        data = dict(headSha=BOUND["source_commit"], jobs=[
            dict(name=name, conclusion="success") for name in JOBS])
        jobs(data)
        for j in data["jobs"]:
            for state in ["skipped", "failure", "cancelled"]:
                j["conclusion"] = state
                with self.assertRaises(ValueError):
                    jobs(data)
            j["conclusion"] = "success"

    def test_missing_or_mismatched_binding(self):
        for key in BOUND:
            with self.assertRaises(ValueError):
                bind({**BOUND, key: "mismatch"})
        with self.assertRaises(ValueError):
            bind({})

    def test_missing_and_corrupt_signature(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            with patch("r76s_delivery.verify"), patch("r76s_delivery.digest", return_value=BOUND["installer_sha256"]), patch.dict("os.environ", REVIEW_KEY=str(p/"key")):
                import subprocess
                for name in ("absent", "corrupt"):
                    if name == "corrupt":
                        (p/"HardwareEvidence.sig").write_bytes(b"invalid")
                    with self.assertRaises(subprocess.CalledProcessError):
                        review(p,p,p/"out")

    def test_absolute_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p/"SHA256SUMS").write_text("0"*64 + "  /outside")
            with self.assertRaises(ValueError):
                verify(p)
