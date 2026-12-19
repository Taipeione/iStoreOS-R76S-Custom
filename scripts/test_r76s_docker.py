"""Read-only fixtures. No real mounts, service calls or device modifications."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
helper = runpy.run_path(str(REPO / "feeds/r76s-core/files/usr/libexec/r76s/r76s-docker-storage"))
patch = runpy.run_path(str(REPO / "build/v2/docker.py"))
SYSTEM = """1 0 0:1 / / rw - overlay overlay rw
2 1 179:2 / /rom ro - squashfs /dev/root ro
3 1 179:3 / /overlay rw - ext4 /dev/mmcblk0p3 rw
"""
DISK = r"4 1 8:1 / /mnt/Home\040data rw,nosuid shared:5 - ext4 /dev/sda1 rw"
TARGET = Path("/mnt/Home data/containers")


class StorageTests(unittest.TestCase):
    def check(self, disk=DISK, dev="8:1", free=1024**3, ro=False, driver=""):
        mounts = list(helper["mounts"](SYSTEM + disk))
        return helper["validate"](TARGET, driver, mounts, dev, free, ro)

    def test_backing_store(self):
        self.assertIn("1.00 GiB", self.check(driver="overlay2"))
        self.assertIn("btrfs", self.check(DISK.replace("ext4", "btrfs"), driver="btrfs"))
        for args in (dict(disk="", dev="0:1"), dict(free=1024**3 - 1), dict(ro=True),
                     dict(disk=DISK.replace("rw,nosuid", "rw,noexec")),
                     dict(disk=DISK.replace("rw,nosuid", "ro,nosuid")),
                     dict(disk=DISK.replace("ext4", "exfat")), dict(driver="btrfs"),
                     dict(disk=DISK.replace("8:1", "179:3"), dev="179:3"),
                     dict(dev="8:2"), dict(disk=DISK.replace("data", "dat"))):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.check(**args)

    def test_effective_json(self):
        settings = helper["settings"]
        self.assertEqual(settings(str(TARGET), "", ""), (TARGET, ""))
        for bad in ("", "containers", "/mnt/../etc", "//mnt/docker", "/mnt/a\nb"):
            with self.assertRaises(ValueError):
                settings(bad, "", "")
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "daemon.json"
            file.write_text(json.dumps({"data-root": str(TARGET), "storage-driver": "vfs"}))
            self.assertEqual(settings("/opt/docker", "", str(file)), (TARGET, "vfs"))
            for bad in ('{}', '[]', '{"data-root": 5}', '{"data-root":"a","data-root":"/mnt/a"}',
                        '{"data-root":"/mnt/data","containerd":"/run/external.sock"}', '{'):
                file.write_text(bad)
                with self.assertRaises(ValueError):
                    settings(str(TARGET), "", str(file))
            with self.assertRaises(ValueError):
                settings(str(TARGET), "", str(file.parent / "missing"))
            link = file.parent / "link"
            link.symlink_to(file.parent)
            with self.assertRaises(ValueError):
                helper["inspect"](link / "docker", "")
            self.assertFalse((file.parent / "docker").exists())

    def test_dispatch(self):
        # rc.common sources the init script before dispatching any action.
        # Replace every external dependency with a shell stub.
        hook = patch["CHECK"]
        if os.environ.get("R76S_DOCKER_INIT"):
            init = Path(os.environ["R76S_DOCKER_INIT"]).read_text()
            self.assertIn(hook, init)
            self.assertEqual(init.count("r76s_guard /usr/libexec/r76s/r76s-docker-storage"), 2)
            self.assertLess(init.index("r76s_guard r76scheck"), init.index("boot() {"))
            hook = init
        code = r'''
extra_command() { :; }
config_load() { return 0; }
config_get() { :; }
logger() { :; }
fake_check() { echo "checked" >&2; return "$rc"; }
action=$1
rc=$2
''' + hook.replace("/usr/libexec/r76s/r76s-docker-storage", "fake_check") + '\necho dispatched'
        for action in ("start", "boot", "trace", "restart", "reload", "stop", "disable", "status"):
            for rc in ("0", "1"):
                result = subprocess.run(["sh", "-c", code, "fixture", action, rc],
                                        text=True, capture_output=True)
                denied = rc == "1" and action not in ("stop", "disable", "status")
                self.assertEqual(result.returncode, int(denied), (action, result.stderr))
                self.assertEqual("dispatched" in result.stdout, not denied)

    def test_preserve_settings_only(self):
        keep = (REPO / "feeds/r76s-core/files/lib/upgrade/keep.d/r76s").read_text().splitlines()
        self.assertIn("/etc/config/dockerd", keep)
        self.assertIn("/etc/docker/", keep)
        self.assertNotIn("/var/lib/docker/", keep)
        self.assertNotIn("/opt/docker/", keep)
