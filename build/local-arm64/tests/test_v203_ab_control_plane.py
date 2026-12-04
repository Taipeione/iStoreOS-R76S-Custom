"""Host-only tests for the R76S-V2.0.3 A/B control plane.

These tests use temporary files as state records, U-Boot environment and
partitions. They never open /dev/mmc*, /dev/mtd*, SPI, or a router. A passing
result is SIMULATED, never hardware validation.
"""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[3]
R76S = ROOT / "feeds/r76s-core/files/usr/libexec/r76s"
STATE = R76S / "r76s-ab-state"
OTA = R76S / "r76s-ab-ota"
HEALTH = R76S / "r76s-ab-health"
VERIFY = R76S / "r76s-ab-verify"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(path: Path, args, env=None, check=True):
    merged = os.environ.copy()
    if env:
        merged.update({str(k): str(v) for k, v in env.items()})
    return subprocess.run(
        ["sh", str(path), *map(str, args)],
        env=merged,
        text=True,
        capture_output=True,
        check=check,
    )


class AbControlPlaneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="r76s-v203-ab-")
        self.base = Path(self.tmp.name)
        self.state = self.base / "state"
        self.parts = self.base / "partitions"
        self.parts.mkdir()
        self.env_file = self.base / "uboot.env"
        self.env_file.write_text(
            "r76s_active=a\n"
            "r76s_last_good=a\n"
            "r76s_pending=none\n"
            "r76s_attempts=0\n"
            "bootcount=0\n"
            "r76s_bootlimit=3\n"
            "r76s_upgrade_available=0\n"
        )
        self.base_env = {
            "R76S_AB_STATE_DIR": self.state,
            "R76S_AB_TEST_UBOOT_ENV": self.env_file,
            "R76S_AB_TEST_MODE": "1",
            "R76S_AB_ENABLED": "1",
            "R76S_AB_TEST_PARTITION_DIR": self.parts,
            "R76S_AB_CURRENT_ROOTFS_PARTUUID": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
        }

    def tearDown(self):
        self.tmp.cleanup()

    def seed_state(self):
        run(STATE, ["init", "TEST-GEOMETRY-1", "R76S-V2.0.3", "3"], self.base_env)

    def make_payloads_and_manifest(self, slot="b"):
        kernel = self.base / f"kernel-{slot}.img"
        rootfs = self.base / f"rootfs-{slot}.img"
        kernel.write_bytes((f"kernel-{slot}\n" * 128).encode())
        rootfs.write_bytes((f"rootfs-{slot}\n" * 256).encode())
        kuuid = ("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb" if slot == "b"
                 else "cccccccc-cccc-cccc-cccc-cccccccccccc")
        ruuid = ("dddddddd-dddd-dddd-dddd-dddddddddddd" if slot == "b"
                 else "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee")
        (self.parts / kuuid).write_bytes(b"\0" * kernel.stat().st_size)
        (self.parts / ruuid).write_bytes(b"\0" * rootfs.stat().st_size)
        manifest = self.base / f"manifest-{slot}.txt"
        manifest.write_text(
            "schema=1\n"
            "target=rockchip/armv8\n"
            "device=friendlyarm_nanopi-r76s\n"
            "soc=rk3576\n"
            "openwrt=25.12.6\n"
            "version=R76S-V2.0.3\n"
            "geometry_id=TEST-GEOMETRY-1\n"
            f"target_slot={slot}\n"
            "files=kernel,rootfs\n"
            f"kernel_partuuid={kuuid}\n"
            f"rootfs_partuuid={ruuid}\n"
            f"kernel_sha256={sha(kernel)}\n"
            f"rootfs_sha256={sha(rootfs)}\n"
            f"kernel_size={kernel.stat().st_size}\n"
            f"rootfs_size={rootfs.stat().st_size}\n"
            "migration_schema=1\n"
        )
        private = self.base / "test-signing-key.pem"
        public = self.base / "test-signing-public.pem"
        if not private.exists():
            subprocess.run(
                ["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", str(private)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            subprocess.run(["openssl", "pkey", "-in", str(private), "-pubout", "-out", str(public)], check=True, stdout=subprocess.DEVNULL)
        signature = self.base / f"manifest-{slot}.sig"
        subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(private), "-out", str(signature), str(manifest)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return manifest, signature, kernel, rootfs, public

    def test_state_rotation_and_corruption_falls_back(self):
        self.seed_state()
        kernel_sha = "1" * 64
        rootfs_sha = "2" * 64
        run(STATE, ["commit", "a", "a", "b", "0", "pending", "TEST-GEOMETRY-1", "R76S-V2.0.3", kernel_sha, rootfs_sha, "stage", "3"], self.base_env)
        records = [self.state / "record-a", self.state / "record-b"]
        latest = max(records, key=lambda p: int(next(x.split("=", 1)[1] for x in p.read_text().splitlines() if x.startswith("generation="))))
        latest.write_text("corrupted\n")
        result = run(STATE, ["get", "active_slot"], self.base_env)
        self.assertEqual(result.stdout.strip(), "a")
        self.assertEqual(run(STATE, ["get", "pending_slot"], self.base_env).stdout.strip(), "none")

    def test_manifest_signature_and_payload_coverage(self):
        manifest, signature, kernel, rootfs, public = self.make_payloads_and_manifest()
        env = dict(self.base_env, R76S_AB_PUBLIC_KEY=public)
        result = run(VERIFY, [manifest, signature, kernel, rootfs], env)
        self.assertIn("R76S_AB_VERIFY=PASS", result.stdout)
        kernel.write_bytes(kernel.read_bytes() + b"tamper")
        failed = run(VERIFY, [manifest, signature, kernel, rootfs], env, check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("kernel size mismatch", failed.stderr)

    def test_manifest_rejects_candidate_geometry_and_wrong_device(self):
        manifest, signature, kernel, rootfs, public = self.make_payloads_and_manifest()
        private = self.base / "test-signing-key.pem"
        manifest.write_text(manifest.read_text().replace("geometry_id=TEST-GEOMETRY-1", "geometry_id=CANDIDATE-1"))
        subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(private), "-out", str(signature), str(manifest)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        failed = run(VERIFY, [manifest, signature, kernel, rootfs], dict(self.base_env, R76S_AB_PUBLIC_KEY=public), check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("candidate geometry", failed.stderr)

        manifest.write_text(manifest.read_text().replace("geometry_id=CANDIDATE-1", "geometry_id=TEST-GEOMETRY-1").replace("device=friendlyarm_nanopi-r76s", "device=other-device"))
        subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(private), "-out", str(signature), str(manifest)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        failed = run(VERIFY, [manifest, signature, kernel, rootfs], dict(self.base_env, R76S_AB_PUBLIC_KEY=public), check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("device mismatch", failed.stderr)

    def test_stage_confirm_and_failed_health_rollback(self):
        self.seed_state()
        manifest, signature, kernel, rootfs, public = self.make_payloads_and_manifest("b")
        env = dict(self.base_env, R76S_AB_PUBLIC_KEY=public, R76S_AB_ENABLE_WRITE="1", R76S_AB_NONPRODUCTION_APPROVED="1")
        staged = run(OTA, ["stage", manifest, signature, kernel, rootfs], env)
        self.assertIn("R76S_AB_STAGE=PASS", staged.stdout)
        self.assertEqual(run(STATE, ["get", "pending_slot"], env).stdout.strip(), "b")
        self.assertEqual(run(R76S / "r76s-ab-uboot", ["get", "r76s_pending"], env).stdout.strip(), "b")
        kuuid = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
        ruuid = "dddddddd-dddd-dddd-dddd-dddddddddddd"
        self.assertEqual((self.parts / kuuid).read_bytes(), kernel.read_bytes())
        self.assertEqual((self.parts / ruuid).read_bytes(), rootfs.read_bytes())

        probe = self.base / "probe-ok.sh"
        probe.write_text("#!/bin/sh\nexit 0\n")
        probe.chmod(0o755)
        confirmed = run(HEALTH, ["confirm", "b"], dict(env, R76S_AB_HEALTH_PROBE=probe))
        self.assertIn("R76S_AB_HEALTH=PASS", confirmed.stdout)
        self.assertEqual(run(STATE, ["get", "active_slot"], env).stdout.strip(), "b")
        self.assertEqual(run(STATE, ["get", "pending_slot"], env).stdout.strip(), "none")

        manifest2, signature2, kernel2, rootfs2, public2 = self.make_payloads_and_manifest("a")
        env2 = dict(env, R76S_AB_PUBLIC_KEY=public2, R76S_AB_CURRENT_ROOTFS_PARTUUID="dddddddd-dddd-dddd-dddd-dddddddddddd")
        run(OTA, ["stage", manifest2, signature2, kernel2, rootfs2], env2)
        probe_fail = self.base / "probe-fail.sh"
        probe_fail.write_text("#!/bin/sh\nexit 1\n")
        probe_fail.chmod(0o755)
        failed = run(HEALTH, ["confirm", "a"], dict(env2, R76S_AB_HEALTH_PROBE=probe_fail), check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(run(STATE, ["get", "active_slot"], env2).stdout.strip(), "b")
        self.assertEqual(run(STATE, ["get", "pending_slot"], env2).stdout.strip(), "a")
        rollback = run(HEALTH, ["rollback", "health_failed"], env2)
        self.assertIn("R76S_AB_ROLLBACK=PASS", rollback.stdout)
        self.assertEqual(run(STATE, ["get", "pending_slot"], env2).stdout.strip(), "none")
        self.assertEqual(run(R76S / "r76s-ab-uboot", ["get", "r76s_active"], env2).stdout.strip(), "b")

    def test_default_stage_is_dry_run_and_does_not_write(self):
        self.seed_state()
        manifest, signature, kernel, rootfs, public = self.make_payloads_and_manifest("b")
        env = dict(self.base_env, R76S_AB_PUBLIC_KEY=public)
        before = {(p.name, p.read_bytes()) for p in self.parts.iterdir()}
        result = run(OTA, ["stage", manifest, signature, kernel, rootfs], env)
        self.assertIn("R76S_AB_STAGE=DRY_RUN", result.stdout)
        self.assertEqual(before, {(p.name, p.read_bytes()) for p in self.parts.iterdir()})
        self.assertEqual(run(STATE, ["get", "pending_slot"], env).stdout.strip(), "none")

    def test_active_rootfs_guard_and_interrupted_write_preserve_active_slot(self):
        self.seed_state()
        manifest, signature, kernel, rootfs, public = self.make_payloads_and_manifest("b")
        env = dict(self.base_env, R76S_AB_PUBLIC_KEY=public, R76S_AB_ENABLE_WRITE="1", R76S_AB_NONPRODUCTION_APPROVED="1")
        blocked = run(OTA, ["stage", manifest, signature, kernel, rootfs], dict(env, R76S_AB_CURRENT_ROOTFS_PARTUUID="dddddddd-dddd-dddd-dddd-dddddddddddd"), check=False)
        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn("current rootfs", blocked.stderr)

        interrupted = run(OTA, ["stage", manifest, signature, kernel, rootfs], dict(env, R76S_AB_FAILPOINT="after-kernel"), check=False)
        self.assertEqual(interrupted.returncode, 99)
        self.assertEqual(run(STATE, ["get", "active_slot"], env).stdout.strip(), "a")
        self.assertEqual(run(STATE, ["get", "pending_slot"], env).stdout.strip(), "b")
        self.assertEqual(run(STATE, ["get", "phase"], env).stdout.strip(), "written")
        self.assertEqual(run(R76S / "r76s-ab-uboot", ["get", "r76s_pending"], env).stdout.strip(), "none")

    def test_both_state_records_corrupt_fail_closed(self):
        self.seed_state()
        run(STATE, ["commit", "a", "a", "b", "0", "pending", "TEST-GEOMETRY-1", "R76S-V2.0.3", "1" * 64, "2" * 64, "stage", "3"], self.base_env)
        for record in self.state.glob("record-*"):
            record.write_text("corrupt\n")
        result = run(STATE, ["status"], self.base_env, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no valid", result.stderr)


if __name__ == "__main__":
    unittest.main()
