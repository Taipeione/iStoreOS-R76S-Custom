import io
from pathlib import Path
import runpy
import tarfile
import tempfile
import unittest

helper = Path(__file__).resolve().parents[1]/"feeds/r76s-core/files/usr/libexec/r76s/r76s-config-restore-selective"
migration = runpy.run_path(str(helper))


class MigrationTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.base=Path(d.name).resolve()
        self.path=self.base/"backup.tar.gz"

    def archive(self,entries):
        with tarfile.open(self.path,"w:gz") as tar:
            for name,kind in entries:
                item=tarfile.TarInfo(name)
                item.type=kind
                if kind==tarfile.REGTYPE:
                    item.size=4
                    tar.addfile(item,io.BytesIO(b"data"))
                else:
                    item.linkname="somewhere"
                    tar.addfile(item)
        return migration["inspect"](self.path)

    def test_allowlist(self):
        keep=["etc/config/"+s for s in ("network","dhcp","passwall","passwall2","dockerd","r76s_reboot","r76s_clients")]
        ignored=["etc/config/uhttpd","etc/opkg/lists","etc/passwd","etc/shadow",
                 "etc/modules.d/r8169","etc/init.d/start","etc/passwall/hook.sh"]
        self.assertEqual(set(self.archive([(n,tarfile.REGTYPE) for n in keep+ignored])),set(keep))

    def test_unsafe_paths(self):
        valid=("etc/config/network",tarfile.REGTYPE)
        for path in ("/etc/config/network","etc/../root","etc//config/dhcp","etc/a\nb","usr/lib/opkg/status",valid[0]):
            with self.assertRaises(ValueError):
                self.archive([valid,(path,tarfile.REGTYPE)])
        for kind in (tarfile.SYMTYPE,tarfile.LNKTYPE,tarfile.FIFOTYPE,tarfile.CHRTYPE):
            with self.assertRaises(ValueError):
                self.archive([valid,("etc/config/dhcp",kind)])

    def test_rollback(self):
        p=self.base/"etc/config/network"
        p.parent.mkdir(parents=True)
        p.write_bytes(b"original")
        settings={"etc/config/network":b"updated","etc/config/dhcp":b"dhcp"}
        def fail():
            self.assertEqual(p.read_bytes(),b"updated")
            raise RuntimeError("injected migration error")
        with self.assertRaises(RuntimeError):
            migration["apply"](self.base,settings,fail)
        self.assertEqual(p.read_bytes(),b"original")
        self.assertFalse((p.parent/"dhcp").exists())
        migration["apply"](self.base,settings,lambda:None)
        self.assertEqual(p.read_bytes(),b"updated")
        self.assertEqual(p.stat().st_mode & 0o777,0o600)

    def test_linked_destination(self):
        (self.base/"etc").symlink_to(self.base)
        with self.assertRaises(ValueError):
            migration["apply"](self.base,{"etc/config/network":b"data"},lambda:None)
