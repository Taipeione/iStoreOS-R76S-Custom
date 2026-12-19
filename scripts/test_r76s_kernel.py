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
                "kmod-gpio-button-hotplug","kmod-r8169","kmod-phy-realtek","firewall4","kmod-nft-core",
                "apk-mbedtls","luci-app-r76s-scheduled-reboot","luci-app-r76s-updater",
                "luci-app-passwall","luci-app-passwall2","smartdns","adguardhome"))
        self.assertEqual(audit.check_manifest(manifest,magic),abi)
        for altered in (manifest.replace(magic,"a"*32),manifest+"\nkmod-old - 6.12.112-r1",
                        manifest.replace("kmod-gpio-button-hotplug","dropped"),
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
            with self.assertRaisesRegex(ValueError,"gpio-button-hotplug"):
                audit.inspect_root(Path(tmp))
            (d/"gpio-button-hotplug.ko").write_bytes(blob)
            self.assertEqual(audit.inspect_root(Path(tmp)), ["gpio-button-hotplug","r8169","realtek"])
            for legacy in (blob.replace(b"7.3.9",b"6.12.112"),blob.replace(b"\xb7",b"\x3e")):
                (d/"other.ko").write_bytes(legacy)
                with self.assertRaises(ValueError):
                    audit.inspect_root(Path(tmp))

    def test_overlay_and_trust(self):
        import shutil
        with tempfile.TemporaryDirectory() as tmp:
            repo, root = Path(tmp)/"repo", Path(tmp)/"device"
            shutil.copytree(path.parents[1]/"files", repo/"files")
            shutil.copytree(repo/"files", root)
            share = root/"usr/share/r76s"
            share.mkdir(parents=True)
            (share/"openwrt-v2").write_text("taipeione.r76s.openwrt.v2")
            wrapper = root/"etc/rc.d/S99r76s-root-password"
            wrapper.unlink()
            wrapper.symlink_to("../init.d/r76s-root-password")
            self.assertIn("etc/uci-defaults/90-r76s-v2-defaults",audit.check_overlay(root,repo))
            key = share/"ota-public.pem"
            key.write_text("unrelated")
            with self.assertRaisesRegex(ValueError,"unexpected OTA"):
                audit.check_overlay(root,repo)
            (repo/"config").mkdir()
            (repo/"config/ota-openwrt-v2.pem").write_text("v2")
            with self.assertRaisesRegex(ValueError,"anchor mismatch"):
                audit.check_overlay(root,repo)
            key.write_text("v2")
            audit.check_overlay(root,repo)
            (root/"etc/uci-defaults/90-r76s-v2-defaults").unlink()
            with self.assertRaisesRegex(ValueError,"missing overlay"):
                audit.check_overlay(root,repo)

    def test_squashfs_overlay_roundtrip(self):
        self.roundtrip("squashfs")

    def roundtrip(self, fs):
        import shutil
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            repo, root = Path(tmp)/"repo", Path(tmp)/"device"
            shutil.copytree(path.parents[1]/"files", repo/"files")
            shutil.copytree(repo/"files", root)
            self.assertTrue((root/"lib/upgrade/keep.d/r76s-ota").is_file())
            share = root/"usr/share/r76s"
            share.mkdir(parents=True)
            (share/"openwrt-v2").write_text("taipeione.r76s.openwrt.v2")
            wrapper = root/"etc/rc.d/S99r76s-root-password"
            wrapper.unlink()
            wrapper.symlink_to("../init.d/r76s-root-password")
            image = Path(tmp)/"fixture.img"
            if fs == "ext4":
                subprocess.run(["mkfs.ext4","-q","-F","-d",root,image,"16M"],check=True)
            else:
                subprocess.run(["mksquashfs",root,image,"-noappend","-no-xattrs","-no-progress","-quiet"],check=True)
            tree = Path(tmp)/"out"
            audit.unpack_root(fs,image,tree)
            self.assertEqual(audit.check_overlay(tree,repo),audit.check_overlay(root,repo))
            (tree/"lib/upgrade/keep.d/r76s-ota").write_text("/etc/config/r76s")
            with self.assertRaisesRegex(ValueError,"modified overlay"):
                audit.check_overlay(tree,repo)

    def test_phy_build_evidence(self):
        builtin = ["kernel/drivers/net/phy/realtek/realtek.ko"]
        cfg = ["CONFIG_R8169=m","CONFIG_REALTEK_PHY=y"]
        self.assertEqual(audit.nic_config(cfg,builtin),"y")
        with self.assertRaises(ValueError):
            audit.nic_config(cfg,[])
        cfg[1]="CONFIG_REALTEK_PHY=m"
        self.assertEqual(audit.nic_config(cfg,[]),"m")
        with self.assertRaises(ValueError):
            audit.nic_config(cfg,builtin)
        with self.assertRaises(ValueError):
            audit.nic_config(cfg[:1],[])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            d = root/"lib/modules/7.3.9"
            d.mkdir(parents=True)
            blob = bytes.fromhex("7f454c4602")+bytes(13)+bytes.fromhex("b700")+b"vermagic=7.3.9 SMP"
            (d/"r8169.ko").write_bytes(blob)
            (d/"gpio-button-hotplug.ko").write_bytes(blob)
            self.assertEqual(audit.inspect_root(root,"y"),["gpio-button-hotplug","r8169"])
            with self.assertRaises(ValueError):
                audit.inspect_root(root,"m")
            (d/"realtek.ko").write_bytes(blob)
            with self.assertRaises(ValueError):
                audit.inspect_root(root,"y")

    def test_boot_fit_binding(self):
        sample=bytes.fromhex("d00dfeed")+b"Linux-7.3.9 friendlyarm,nanopi-r76s"
        self.assertEqual(len(audit.verify_fit(sample,sample)),64)
        for data in (sample+b"changed",sample[4:],sample.replace(b"r76s",b"r75s")):
            with self.assertRaises(ValueError):
                audit.verify_fit(data,sample)
