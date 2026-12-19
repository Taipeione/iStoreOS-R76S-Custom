"""Positive and negative fixtures for the dual-image audit. No release artifacts."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

path = Path(__file__).with_name("r76s_kernel_audit.py")
spec = importlib.util.spec_from_file_location("kernel_audit",path)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class KernelTests(unittest.TestCase):
    def test_abi(self):
        magic = "b"*32
        abi = "7.3.9~"+magic+"-r1"
        manifest = "kernel - "+abi+"\n"+"\n".join(
            p+" - 7.3.9-r1" for p in (
                "kmod-r8169","kmod-phy-realtek","firewall4","kmod-nft-core",
                "apk-mbedtls","luci-app-r76s-scheduled-reboot","luci-app-r76s-updater",
                "luci-app-passwall","luci-app-passwall2","smartdns","adguardhome"))
        self.assertEqual(audit.check_manifest(manifest,magic),abi)
        for altered in (manifest.replace(magic,"a"*32),manifest+"\nkmod-old - 6.12.112-r1",
                        manifest.replace("kmod-r8169","dropped"),manifest+"\nopkg - 1"):
            with self.assertRaises(ValueError):
                audit.check_manifest(altered,magic)

    def test_mixed_modules(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)/"lib/modules/7.3.9"
            d.mkdir(parents=True)
            blob = b"\x7fELF\x02"+bytes(13)+b"\xb7\x00vermagic=7.3.9 SMP\x00"
            for n in ("r8169.ko","realtek.ko"):
                (d/n).write_bytes(blob)
            self.assertEqual(audit.inspect_root(Path(tmp)), ["r8169","realtek"])
            for legacy in (blob.replace(b"7.3.9",b"6.12.112"),blob.replace(b"\xb7",b"\x3e")):
                (d/"other.ko").write_bytes(legacy)
                with self.assertRaises(ValueError):
                    audit.inspect_root(Path(tmp))
