"""Synthetic Kbuild and package inventory fixtures."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("audit", Path(__file__).with_name("r76s-kernel-module-audit.py"))
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class ModuleAuditTests(unittest.TestCase):
    def test_all_errors_and_kbuild_object_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            kernel = root/"linux"
            kernel.mkdir()
            (kernel/".config").write_text("CONFIG_FOO=m\nCONFIG_BAR=y\n")
            (kernel/"modules.order").write_text("net/foo.o\n")
            (kernel/"modules.builtin").write_text("kernel/net/bar.ko\n")
            module = kernel/"net/foo.ko"
            module.parent.mkdir()
            module.write_bytes(b"\x7fELF\x02"+bytes(13)+b"\xb7\x00vermagic=7.3.9 SMP\0depends=bar\0")
            config = root/"config"
            config.write_text("CONFIG_PACKAGE_kmod-foo=y\nCONFIG_PACKAGE_kmod-bar=y\nCONFIG_PACKAGE_kmod-bad=y\n")
            inventory = root/"inventory"
            inventory.write_text(f"kmod-foo|CONFIG_FOO|{module}|foo\n"
                f"kmod-bar|CONFIG_BAR|{kernel}/net/bar.ko|bar\n"
                f"kmod-bad|CONFIG_NO|{kernel}/old/foo.ko|foo\n")
            report = audit.inspect(kernel, config, inventory)
            self.assertEqual(report["failures"], 1)
            self.assertEqual([r["status"] for r in report["rows"]], ["PASS","BUILTIN","MOVED"])
            module.write_bytes(b"bad")
            self.assertEqual(audit.inspect(kernel, config, inventory)["failures"], 2)

    def test_missing_inventory_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p/".config").write_text("")
            (p/"modules.order").write_text("")
            (p/"modules.builtin").write_text("")
            (p/"selected").write_text("CONFIG_PACKAGE_kmod-missing=y\n")
            (p/"inventory").write_text("")
            self.assertEqual(audit.inspect(p,p/"selected",p/"inventory")["failures"],1)
