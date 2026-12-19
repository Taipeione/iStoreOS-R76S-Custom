"""In-memory fixtures for the isolated recovery audit. No router or block I/O."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from recovery import kernel_audit as audit


def fixture(config):
    header = bytearray(64)
    struct.pack_into("<QQQ",header,8,0,0x200000,10)
    header[56:60] = b"ARM\x64"
    return bytes(header)+b"Linux version 7.3.9 (unit-test)\0IKCFG_ST"+gzip.compress(config)+b"IKCFG_ED"


class RescueKernelTest(unittest.TestCase):
    def setUp(self):
        self.config = ("".join("CONFIG_"+name+"=y\n" for name in audit.REQUIRED)
                       +'CONFIG_CMDLINE="rdinit=/init panic=0"\n').encode()
        self.image = fixture(self.config)

    def test_identity_and_header(self):
        report=audit.inspect(self.image,self.config,"a"*40,100)
        self.assertEqual(report["image_sha256"],hashlib.sha256(self.image).hexdigest())
        self.assertEqual(report["memory_bytes"],0x200000)
        self.assertFalse(report["release_eligible"])
        self.assertFalse(report["live_install"])
        self.assertEqual(report["hardware_boot_tested"],"NOT TESTED")
        for bad in (self.image[:48],self.image.replace(b"7.3.9",b"6.12.1"),
                    self.image.replace(b"ARM\x64",b"ARM\x00"),self.image[:-1],
                    self.image+self.image):
            with self.assertRaises(ValueError):
                audit.inspect(bad,self.config,"a"*40,100)
        for field in (8,16,24):
            bad=bytearray(self.image)
            struct.pack_into("<Q",bad,field,0x20000001)
            with self.assertRaises(ValueError):
                audit.inspect(bytes(bad),self.config,"a"*40,100)

    def test_config_mismatch_or_unexpected_options(self):
        with self.assertRaisesRegex(ValueError,"differs"):
            audit.inspect(self.image,self.config+b"\n","a"*40,100)
        for key in audit.FORBIDDEN:
            for value in ("y","m"):
                with self.assertRaisesRegex(ValueError,key):
                    audit.check_config(self.config+f"CONFIG_{key}={value}\n".encode())
        for key in audit.REQUIRED:
            with self.assertRaisesRegex(ValueError,key):
                audit.check_config(self.config.replace(f"CONFIG_{key}=y\n".encode(),b""))
        with self.assertRaisesRegex(ValueError,"command line"):
            audit.check_config(self.config.replace(b"/init ",b"/init root=/dev/other "))

    def test_transfer_must_match_exact_run_and_image(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/"Image").write_bytes(self.image)
            (root/"kernel.config").write_bytes(self.config)
            cmd=[sys.executable,audit.__file__,"--root",folder]
            env=dict(os.environ,GITHUB_SHA="b"*40,GITHUB_RUN_ID="101")
            def run(*args):
                return subprocess.run(cmd+list(args),env=env,capture_output=True,text=True)
            self.assertEqual(run().returncode,0)
            self.assertEqual(run("--verify").returncode,0)
            env["GITHUB_RUN_ID"]="102"
            self.assertNotEqual(run("--verify").returncode,0)
            env["GITHUB_RUN_ID"]="101"
            env["GITHUB_SHA"]="a"*40
            self.assertNotEqual(run("--verify").returncode,0)
            env["GITHUB_SHA"]="b"*40
            (root/"Image").write_bytes(self.image+b"changed")
            self.assertNotEqual(run("--verify").returncode,0)
            self.assertEqual(json.loads((root/"RecoveryKernelAudit.json").read_text())["source_run"],101)
