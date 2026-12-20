"""Synthetic fixtures only. No historical hashes are approved for release."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import r76s_delivery as delivery


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.run, self.number, self.sha = "1039", "57", "a"*40
        self.selection = (self.run, self.number, self.sha)
        self.data = dict(headSha=self.sha, headBranch="main", event="push", databaseId=1039, number=57,
                         status="completed", conclusion="success", workflowName=delivery.VERSION,
                         jobs=[dict(name=name, conclusion="success") for name in delivery.JOBS])
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.info = dict(source_commit=self.sha, source_run=1039, source_run_id=self.run,
                         source_run_number=self.number, kernel_release="7.3.9",
                         kmod_abi="7.3.9~"+"b"*32+"-r1", linux_commit=delivery.LOCK["linux"]["commit"],
                         openwrt_commit=delivery.LOCK["openwrt"]["commit"], openwrt_version="25.12.6",
                         project_id="taipeione.r76s.openwrt.v2", version=delivery.VERSION, apk=True,
                         target="rockchip/armv8", device="friendlyarm_nanopi-r76s",
                         hardware_boot_tested="NOT TESTED", repository=delivery.REPOSITORY,
                         artifact_status="CANDIDATE_STATIC_ONLY", release_eligible=False, stable_ota_published=False)
        (self.root/"BuildInfo.json").write_text(json.dumps(self.info))
        evidence = dict(login="provisioned", revision=delivery.VERSION)
        self.kernel = dict(kernel_release="7.3.9", kmod_abi=self.info["kmod_abi"],
                           images=dict(ext4=evidence, squashfs=evidence))
        (self.root/"KernelAudit.json").write_text(json.dumps(self.kernel))
        for name in (delivery.IMAGE, delivery.EXT4, delivery.ZIP):
            (self.root/name).write_text("fixture "+name)
        (self.root/(delivery.ZIP+".sha256")).write_text(delivery.digest(self.root/delivery.ZIP)+"  "+delivery.ZIP)

    def candidate(self):
        with patch("r76s_plugin_audit.verify") as plugins:
            result = delivery.candidate(self.root, self.data, *self.selection)
            plugins.assert_called_once_with(self.root)
            return result

    def test_no_missing_or_skipped_job(self):
        delivery.jobs(self.data, *self.selection)
        for job in self.data["jobs"]:
            for state in ("skipped", "failure", "cancelled"):
                job["conclusion"] = state
                with self.assertRaises(ValueError):
                    delivery.jobs(self.data, *self.selection)
            job["conclusion"] = "success"
        self.data["jobs"].pop()
        with self.assertRaises(ValueError):
            delivery.jobs(self.data, *self.selection)

    def test_run_and_revision_must_match(self):
        for field, value in (("headSha", "b"*40), ("event","pull_request"), ("headBranch","other"),
                             ("workflowName","other"), ("status","queued"), ("conclusion","failure"),
                             ("number",38), ("databaseId",50319356446)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                delivery.jobs({**self.data, field:value}, *self.selection)
        for run in ("", "01039", "1039/1", "--help"):
            with self.assertRaises(ValueError):
                delivery.jobs(self.data, run, self.number, self.sha)

    def test_wrong_kernel_and_mixed_files(self):
        for field, value in (("kernel_release","6.12.112"), ("source_run",38), ("release_eligible",0),
                             ("hardware_boot_tested","PASS"), ("linux_commit","other"), ("apk",1)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                delivery.identity({**self.info, field:value}, *self.selection)
        (self.root/delivery.ZIP).write_bytes(b"replaced")
        with self.assertRaisesRegex(ValueError, "installer checksum"):
            self.candidate()
        self.kernel["images"]["ext4"] = {}
        (self.root/"KernelAudit.json").write_text(json.dumps(self.kernel))
        with self.assertRaisesRegex(ValueError, "dual image"):
            self.candidate()

    def test_missing_or_mismatched_binding(self):
        bound = self.candidate()
        proof = dict(bound, hardware_boot_tested=True)
        delivery.bind(proof, bound)
        for key in bound:
            with self.assertRaises(ValueError):
                delivery.bind({**proof, key:"mismatch"}, bound)
        for bad in ({}, bound, dict(proof,hardware_boot_tested=1)):
            with self.assertRaises(ValueError):
                delivery.bind(bad, bound)

    def test_missing_and_corrupt_signature(self):
        bound = self.candidate()
        p = self.root
        with patch("r76s_delivery.verify"), patch.dict("os.environ", REVIEW_KEY=str(p/"key")):
            for name in ("absent", "corrupt"):
                if name == "corrupt":
                    (p/"HardwareEvidence.sig").write_bytes(b"invalid")
                with self.assertRaises(subprocess.CalledProcessError):
                    delivery.review(p,p,p/"out",bound)

    def test_absolute_manifest(self):
        (self.root/"SHA256SUMS").write_text("0"*64 + "  /outside")
        with self.assertRaises(ValueError):
            delivery.verify(self.root, {})
