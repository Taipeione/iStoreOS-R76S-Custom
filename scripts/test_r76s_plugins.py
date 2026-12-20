"""Synthetic APK fixtures. Never install packages on the test host."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest


def module(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    instance = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(instance)
    return instance


audit = module(Path(__file__).with_name("r76s_plugin_audit.py"))
store = module(audit.ROOT / "build/v2/istore.py")


class PluginTests(unittest.TestCase):
    def setUp(self):
        self.names = sorted(audit.packages())
        self.manifest = "".join(f"{name} - 1-r1\n" for name in self.names)
        self.db = "".join(f"C:test\nP:{name}\nV:1-r1\nA:aarch64_generic\n\n" for name in self.names)

    def test_resolved_config(self):
        self.assertEqual(len(audit.mapping()), 86)
        config = (audit.ROOT / "config/R76S-V2.config").read_text()
        config += "CONFIG_PACKAGE_python3=y\nCONFIG_PACKAGE_xray-core=y\nCONFIG_PACKAGE_sing-box=y\n"
        for name in ("xz", "tar", "TAR_XZ", "taskd", "luci-lib-taskd", "luci-lib-xterm"):
            config += f"CONFIG_PACKAGE_{name}=y\n"
        audit.check_config(config)
        self.assertNotIn("TAR_XZ", self.names)
        for name in audit.STORE_REQUIRED | {"TAR_XZ"}:
            with self.subTest(store=name), self.assertRaisesRegex(ValueError, name):
                audit.check_config(config.replace(f"CONFIG_PACKAGE_{name}=y", f"CONFIG_PACKAGE_{name}=m"))
        for name in ("quickstart", "wget-ssl", "luci-app-passwall2_Basic_Core_All",
                     "nftables-json", "luci-theme-argon", "sing-box", "luci-i18n-passwall-zh-cn"):
            with self.assertRaisesRegex(ValueError, "missing after defconfig"):
                audit.check_config(config.replace(f"CONFIG_PACKAGE_{name}=y", ""))
        for name in ("opkg", "luci-app-ota"):
            with self.assertRaises(ValueError):
                audit.check_config(config + f"CONFIG_PACKAGE_{name}=y\n")

    def test_database(self):
        evidence = audit.compare(self.manifest, self.db)
        self.assertEqual(evidence["installed_count"], len(self.names))
        self.assertIn("wget-ssl", evidence["required_versions"])
        self.assertTrue(audit.STORE_REQUIRED <= evidence["required_versions"].keys())
        for bad in (self.db.replace("V:1-r1", "V:2-r1", 1), self.db + self.db,
                    self.db.replace("P:quickstart\n", ""), self.db.replace("P:quickstart\n", "P:opkg\n")):
            with self.assertRaises(ValueError):
                audit.compare(self.manifest, bad)
        with self.assertRaisesRegex(ValueError, "missing installed packages"):
            audit.compare(self.manifest.replace("quickstart -", "other -"),
                          self.db.replace("quickstart\n", "other\n"))
        with self.assertRaises(ValueError):
            audit.compare(self.manifest + self.manifest, self.db)

    def test_image_and_release(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            def put(path, data):
                f = root / path
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(data)
                f.chmod(0o755)
                return f
            put("lib/apk/db/installed", self.db.encode())
            for path in ("usr/libexec/r76s/r76s-ota", "usr/libexec/r76s/gpt.py",
                         "usr/libexec/r76s/r76s-clients", "etc/init.d/r76s-clients", "usr/sbin/bridge", "usr/sbin/nlbwmon", "etc/init.d/nlbwmon",
                         "usr/share/quickstart/manuf", "usr/lib/lua/luci/controller/r76s_clients.lua",
                         "usr/lib/lua/luci/model/r76s/leases.lua", "usr/lib/lua/luci/view/r76s_control/clients.htm", "www/luci-static/resources/r76s/clients.js",
                         "usr/libexec/r76s/r76s-scheduled-reboot", "etc/init.d/quickstart"):
                put(path, b"fixture")
            installer = put("bin/is-opkg", store.LOCAL_APK.encode())
            put("usr/libexec/r76s/r76s-docker-storage", b"fixture")
            put("etc/init.d/dockerd", b"boot|start|restart|reload|trace) r76s_guard r76scheck" +
                b"r76s_guard /usr/libexec/r76s/r76s-docker-storage" * 2)
            server = put("usr/sbin/quickstart", b"\x7fELF\x02" + bytes(13) + b"\xb7\x00")
            put("usr/lib/docker/cli-plugins/docker-compose", server.read_bytes())
            put("usr/lib/pppd/2.5.2/pppoe.so", server.read_bytes()).chmod(0o644)
            start = put("etc/rc.d/S99dockerd", b"fixture")
            with self.assertRaisesRegex(ValueError, "autostart"):
                audit.check_image(root, self.manifest)
            start.unlink()
            with self.assertRaisesRegex(ValueError, "sampler startup"):
                audit.check_image(root, self.manifest)
            (root/"etc/rc.d/S96r76s-clients").symlink_to("../init.d/r76s-clients")
            with self.assertRaisesRegex(ValueError, "nlbw client link"):
                audit.check_image(root, self.manifest)
            (root/"usr/sbin/nlbw").symlink_to("nlbwmon")
            with self.assertRaisesRegex(ValueError, "nlbwmon startup"):
                audit.check_image(root, self.manifest)
            (root/"etc/rc.d/S60nlbwmon").symlink_to("../init.d/nlbwmon")
            evidence = audit.check_image(root, self.manifest)
            pins = json.loads((audit.ROOT / "config/r76s-v2-sources.lock.json").read_text())["management_sources"]
            images = dict(ext4=evidence, squashfs=evidence)
            report = audit.report(images, pins)
            self.assertEqual(report["runtime"], "NOT TESTED")
            with self.assertRaises(ValueError):
                audit.report(dict(ext4=evidence, squashfs={}), pins)
            with self.assertRaises(ValueError):
                audit.report(images, {})
            (root / "PluginAudit.json").write_text(json.dumps(report))
            kernel = {"images": {fs: dict(plugins=evidence) for fs in images}}
            (root / "KernelAudit.json").write_text(json.dumps(kernel))
            manifest = root / "image.manifest"
            manifest.write_text(self.manifest)
            audit.verify(root)
            manifest.write_text(self.manifest.replace("1-r1", "2-r1"))
            with self.assertRaisesRegex(ValueError, "version drift"):
                audit.verify(root)
            server.chmod(0o644)
            with self.assertRaisesRegex(ValueError, "missing executable"):
                audit.check_image(root, self.manifest)
            server.chmod(0o755)
            installer.write_text("apk add --allow-untrusted")
            with self.assertRaisesRegex(ValueError, "unverified"):
                audit.check_image(root, self.manifest)

    def test_local_upload_guard(self):
        with tempfile.TemporaryDirectory() as d:
            file = Path(d) / "local app.apk"
            file.touch()
            def invoke(path, ok):
                script = '''
apk() { printf "%s\\n" "$*"; return "$status"; }
dotrun() {
    path="$1"
    USE_APK=true
''' + store.LOCAL_APK + '''
}
dotrun "$1"
'''
                return subprocess.run(["sh", "-c", "status=" + ("0" if ok else "1") + script,
                                       "fixture", str(path)], capture_output=True, text=True)
            self.assertEqual(invoke(file, True).stdout.splitlines(), [f"add --simulate {file}", f"add {file}"])
            failure = invoke(file, False)
            self.assertNotEqual(failure.returncode, 0)
            self.assertEqual(failure.stdout.splitlines(), [f"add --simulate {file}"])
            link = Path(d) / "link.apk"
            link.symlink_to(file)
            for bad in (link, file.with_suffix(".run"), file.with_suffix(".ipk")):
                result = invoke(bad, True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
