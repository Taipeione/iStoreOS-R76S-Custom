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

    def test_external_modules_are_required_after_compilation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            kernel = root/"linux-7.3.9"
            kernel.mkdir()
            (kernel/".config").write_text("")
            (kernel/"modules.order").write_text("")
            (kernel/"modules.builtin").write_text("")
            selected = root/"selected"
            selected.write_text("CONFIG_PACKAGE_kmod-cfg80211=y\n")
            module = root/"backports-6.18.55/net/cfg80211.ko"
            inventory = root/"inventory"
            inventory.write_text(f"kmod-cfg80211||{module}|cfg80211\n")
            self.assertEqual(audit.inspect(kernel, selected, inventory, True)["rows"][0]["status"], "DEFERRED")
            self.assertEqual(audit.inspect(kernel, selected, inventory)["failures"], 1)
            module.parent.mkdir(parents=True)
            module.write_bytes(b"\x7fELF\x02"+bytes(13)+b"\xb7\x00vermagic=7.3.9 SMP\0depends=\0")
            self.assertEqual(audit.inspect(kernel, selected, inventory)["failures"], 0)

    def test_shared_implementation_requires_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/".config").write_text("CONFIG_NF_LOG_SYSLOG=m\n")
            (root/"modules.order").write_text("")
            (root/"modules.builtin").write_text("")
            selected = root/"selected"
            selected.write_text("CONFIG_PACKAGE_kmod-nf-log6=y\n")
            inventory = root/"inventory"
            inventory.write_text("kmod-nf-log6|CONFIG_NF_LOG_SYSLOG||\n")
            result = audit.inspect(root, selected, inventory)
            self.assertEqual(result["rows"][-1]["status"], "DEPENDENCY_MISSING")
            self.assertEqual(result["failures"], 1)

    def test_module_package_dependencies_are_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/".config").write_text("")
            (root/"modules.order").write_text("a.o\nb.o\n")
            (root/"modules.builtin").write_text("")
            for name, deps in (("a", "b"), ("b", "")):
                (root/(name+".ko")).write_bytes(
                    b"\x7fELF\x02"+bytes(13)+b"\xb7\x00vermagic=7.3.9 SMP\0depends="+deps.encode()+b"\0")
            selected = root/"selected"
            selected.write_text("CONFIG_PACKAGE_kmod-a=y\nCONFIG_PACKAGE_kmod-b=y\n")
            inventory = root/"inventory"
            inventory.write_text(f"kmod-a||{root}/a.ko||\nkmod-b||{root}/b.ko||\n")
            self.assertEqual(audit.inspect(root, selected, inventory)["failures"], 1)
            inventory.write_text(f"kmod-a||{root}/a.ko||kmod-b\nkmod-b||{root}/b.ko||\n")
            self.assertEqual(audit.inspect(root, selected, inventory)["failures"], 0)

    def test_conditional_dependency_with_pipe_operators(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/".config").write_text("")
            (root/"modules.order").write_text("a.o\nb.o\n")
            (root/"modules.builtin").write_text("")
            for name, deps in (("a", "b"), ("b", "")):
                (root/(name+".ko")).write_bytes(
                    b"\x7fELF\x02"+bytes(13)+b"\xb7\x00vermagic=7.3.9 SMP\0depends="+deps.encode()+b"\0")
            selected = root/"selected"
            selected.write_text("CONFIG_PACKAGE_kmod-a=y\nCONFIG_PACKAGE_kmod-b=y\nCONFIG_FEATURE=y\n")
            inventory = root/"inventory"
            inventory.write_text(f"kmod-a||{root}/a.ko||+(OTHER||FEATURE):kmod-b\nkmod-b||{root}/b.ko||\n")
            self.assertEqual(audit.inspect(root, selected, inventory)["failures"], 0)

    def test_missing_inventory_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p/".config").write_text("")
            (p/"modules.order").write_text("")
            (p/"modules.builtin").write_text("")
            (p/"selected").write_text("CONFIG_PACKAGE_kmod-missing=y\n")
            (p/"inventory").write_text("")
            self.assertEqual(audit.inspect(p,p/"selected",p/"inventory")["failures"],1)
