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
    def test_login_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shadow = root/"etc/shadow"
            shadow.parent.mkdir()
            value = b"$6$notARealHash$fixture"
            entry = b"root:"+value+b":0:0:99999:7:::\n"
            shadow.write_bytes(entry)
            shadow.chmod(0o600)
            self.assertEqual(audit.check_login(root,value),"provisioned")
            for bad in (b"",b"!",value+b"\n",b"$6$other$fixture"):
                with self.assertRaises(ValueError) as error:
                    audit.check_login(root,bad)
                self.assertNotIn("fixture",str(error.exception))
            with self.assertRaises(ValueError):
                audit.check_login(root,None)
            shadow.write_bytes(entry+entry)
            with self.assertRaisesRegex(ValueError,"invalid root record"):
                audit.check_login(root,value)
            shadow.write_bytes(entry.replace(value,b"!"))
            self.assertEqual(audit.check_login(root,None),"local_locked")
            shadow.chmod(0o644)
            with self.assertRaisesRegex(ValueError,"permissions"):
                audit.check_login(root,None)

    def test_provisioning_shell(self):
        # Run the workflow block on a synthetic base-files tree only.
        import os
        import subprocess
        import textwrap
        workflow = (path.parents[1]/".github/workflows/r76s-v2.0.0.yml").read_text()
        start = workflow.index('          : "${R76S_ROOT_PASSWORD_HASH:?')
        end = workflow.index("          echo 'ROOT_PASSWORD_HASH_INJECTION=PASS'",start)
        script = "set -Eeuo pipefail\nexport -n R76S_ROOT_PASSWORD_HASH\n" + textwrap.dedent(workflow[start:end])
        script += "if env | grep -q '^R76S_ROOT_PASSWORD_HASH='; then exit 1; fi\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)/"package/base-files/files"
            shadow = root/"etc/shadow"
            shadow.parent.mkdir(parents=True)
            fixture = "$6$notARealHash$fixture"
            for text,value,valid in (("root::0:0:99999:7:::\n",fixture,True),
                                     ("root::0:0:99999:7:::\n",fixture+"\nother",False),
                                     ("root::0:0:99999:7:::\n","",False),
                                     ("",fixture,False)):
                shadow.write_text(text+"daemon:*:1::::::\n")
                proc = subprocess.run(["bash","-c",script],cwd=tmp,capture_output=True,
                    env={"PATH":os.environ["PATH"],"RUNNER_TEMP":tmp,"R76S_ROOT_PASSWORD_HASH":value})
                self.assertEqual(proc.returncode==0,valid)
                self.assertNotIn(b"fixture",proc.stdout+proc.stderr)
                if valid:
                    self.assertEqual(audit.check_login(root,value.encode()),"provisioned")
                    self.assertIn("daemon:*:1::::::",shadow.read_text())

    def test_abi(self):
        magic = "b"*32
        abi = "7.3.9~"+magic+"-r1"
        manifest = "kernel - "+abi+"\n"+"\n".join(
            p+" - 7.3.9-r1" for p in (
                "kmod-lib-raid6","kmod-lib-xor","kmod-lib-crc-ccitt","kmod-fs-btrfs",
                "kmod-gpio-button-hotplug","kmod-r8169","kmod-phy-realtek","firewall4","kmod-nft-core",
                "apk-mbedtls","luci-app-r76s-scheduled-reboot","luci-app-r76s-updater",
                "luci-app-passwall","luci-app-passwall2","smartdns","adguardhome"))
        self.assertEqual(audit.check_manifest(manifest,magic),abi)
        for altered in (manifest.replace(magic,"a"*32),manifest+"\nkmod-old - 6.12.112-r1",
                        manifest.replace("kmod-lib-xor","dropped"),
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
            for name in ("raid6_pq", "xor", "crc-ccitt", "crc16", "btrfs", "nf_conntrack_netlink"):
                with self.assertRaisesRegex(ValueError,"missing "+name):
                    audit.inspect_root(Path(tmp))
                (d/(name+".ko")).write_bytes(blob)
            self.assertEqual(audit.inspect_root(Path(tmp)), sorted(p.stem for p in d.iterdir()))
            (d/"crc16.ko").unlink()
            self.assertNotIn("crc16", audit.inspect_root(Path(tmp), builtin=["kernel/lib/crc/crc16.ko"]))
            with self.assertRaisesRegex(ValueError, "missing crc16"):
                audit.inspect_root(Path(tmp), builtin=[])
            (d/"crc16.ko").write_bytes(blob)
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
            (root/"usr/lib").mkdir(parents=True,exist_ok=True)
            (root/"etc/os-release").symlink_to("../usr/lib/os-release")
            (root/"usr/lib/os-release").write_text('BUILD_ID="R76S-V2.0.0"')
            (root/"etc/openwrt_release").write_text(
                "DISTRIB_REVISION='R76S-V2.0.0'\nDISTRIB_TARGET='rockchip/armv8'\nDISTRIB_RELEASE='25.12.6'\n")
            shadow=root/"etc/shadow"
            shadow.write_bytes(b"root:!:0:0:99999:7:::\n")
            shadow.chmod(0o600)
            share = root/"usr/share/r76s"
            share.mkdir(parents=True)
            (share/"openwrt-v2").write_text("taipeione.r76s.openwrt.v2")
            wrapper = root/"etc/rc.d/S99r76s-root-password"
            wrapper.unlink()
            wrapper.symlink_to("../init.d/r76s-root-password")
            resources = ("usr/share/quickstart/manuf", "usr/lib/lua/luci/controller/r76s_clients.lua",
                         "usr/lib/lua/luci/model/r76s/leases.lua", "usr/lib/lua/luci/view/r76s_control/clients.htm", "www/luci-static/resources/r76s/clients.js")
            for resource in resources:
                f = root/resource
                f.parent.mkdir(parents=True,exist_ok=True)
                f.write_text(resource)
            image = Path(tmp)/"fixture.img"
            if fs == "ext4":
                subprocess.run(["mkfs.ext4","-q","-F","-d",root,image,"16M"],check=True)
            else:
                subprocess.run(["mksquashfs",root,image,"-noappend","-no-xattrs","-no-progress","-quiet"],check=True)
            tree = Path(tmp)/"out"
            audit.unpack_root(fs,image,tree)
            for resource in resources:
                self.assertEqual((tree/resource).read_text(),resource)
            self.assertEqual(audit.check_login(tree,None),"local_locked")
            meta={"version":{"version":"25.12.6","target":"rockchip/armv8",
                             "revision":"R76S-V2.0.0","board":"friendlyarm_nanopi-r76s"}}
            self.assertEqual(audit.check_identity(tree,meta),"R76S-V2.0.0")
            meta["version"]["revision"]="r33311-981c978eff"
            with self.assertRaisesRegex(ValueError,"fwtool"):
                audit.check_identity(tree,meta)
            meta["version"]["revision"]="R76S-V2.0.0"
            with (tree/"etc/openwrt_release").open("a") as f:
                f.write("DISTRIB_REVISION='r33311-981c978eff'\n")
            with self.assertRaisesRegex(ValueError,"rootfs"):
                audit.check_identity(tree,meta)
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
            for name in ("raid6_pq", "xor", "crc-ccitt", "crc16", "btrfs", "nf_conntrack_netlink"):
                (d/(name+".ko")).write_bytes(blob)
            self.assertEqual(audit.inspect_root(root,"y"),sorted(p.stem for p in d.iterdir()))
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
