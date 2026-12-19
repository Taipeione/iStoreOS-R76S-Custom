"""Check the R76S-only Makefile selection and the ARM64 evidence gate."""
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

root = Path(__file__).resolve().parents[1]
stage = runpy.run_path(str(root / "build/v2/linux73.py"))["stage_atm"]
audit = runpy.run_path(str(root / "scripts/r76s_ppp_audit.py"))["audit"]


class PPPTests(unittest.TestCase):
    def test_recipe(self):
        with tempfile.TemporaryDirectory() as tmp:
            ow = Path(tmp)
            path = ow / "package/network/utils/linux-atm/Makefile"
            path.parent.mkdir(parents=True)
            path.write_text("""ATM_DEBUG_TOOLS:=isp saaldump
PKG_BUILD_DIR:=srcroot
MAKE:=echo
MAKE_INSTALL_FLAGS:=DESTDIR=staged
define Build/Compile
\t@echo FULL
endef
define Build/InstallDev
endef
all:
\t$(Build/Compile)
\t$(Build/Install)
""")
            stage(ow)
            def run(*args):
                return subprocess.check_output(["make", "-s", "-f", str(path), *args], cwd=ow, text=True)
            partial = run()
            for folder in ("include", "lib"):
                self.assertIn(f"src/{folder} all", partial)
                self.assertIn(f"src/{folder} DESTDIR=staged install", partial)
            self.assertNotIn("FULL", partial)
            for app in ("atm-tools", "atm-diagnostics", "atm-debug-tools", "br2684ctl", "atm-saaldump"):
                self.assertEqual(run("CONFIG_PACKAGE_" + app + "=m").strip(), "FULL")

    def test_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            ow = Path(tmp)
            (ow / ".config").write_text("CONFIG_PACKAGE_ppp=y\nCONFIG_PACKAGE_ppp-mod-pppoe=y\nCONFIG_PACKAGE_kmod-pppoe=y\n")
            target = ow / "staging_dir/target-aarch64_generic_musl/usr"
            ppp = ow / "build_dir/target-aarch64_generic_musl/linux-rockchip_armv8/ppp-default/ppp-2.5.2/ipkg-install/usr"
            (target / "include").mkdir(parents=True)
            for name in ("atm.h", "atmsap.h", "atmd.h"):
                (target / "include" / name).write_text("fixture")
            for binary in (target / "lib/libatm.so", ppp / "sbin/pppd", ppp / "lib/pppd/2.5.2/pppoe.so"):
                binary.parent.mkdir(parents=True)
                binary.write_bytes(b"\x7fELF\x02\x01" + bytes(12) + b"\xb7\x00")
            audit(ow)
            binary.write_bytes(b"\x7fELF\x02\x01" + bytes(12) + b"\x3e\x00")
            with self.assertRaisesRegex(ValueError, "ARM64"):
                audit(ow)
            (ow / ".config").write_text("CONFIG_PACKAGE_ppp=y\n")
            with self.assertRaisesRegex(ValueError, "ppp-mod-pppoe"):
                audit(ow)
