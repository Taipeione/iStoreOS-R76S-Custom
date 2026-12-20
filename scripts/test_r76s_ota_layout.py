"""Synthetic read-only OTA checks. No access to host block devices."""
import gzip
import io
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"feeds/luci-app-r76s-updater/files"))
import gpt


def sector():
    m = bytearray(512)
    struct.pack_into("<I",m,440,0x1234abcd)
    struct.pack_into("<B3xB3xII",m,446,128,131,65536,131072)
    struct.pack_into("<B3xB3xII",m,462,0,131,262144,1048576)
    m[-2:]=b"\x55\xaa"
    return m


def synthetic_gzip():
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf,mode="wb",compresslevel=1) as out:
        out.write(sector())
        out.seek((32<<20)+1080)
        out.write(b"\x53\xef")
        out.seek(128<<20)
        out.write(b"hsqs"+bytes(36)+struct.pack("<Q",4096))
        out.seek((640<<20)-1)
        out.write(b"\0")
    return buf.getvalue()


def frame(kind):
    return b"fixture"+b"FWx0"+bytes(4)+bytes([kind,0,0,0])+struct.pack(">I",23)


class OTALayoutTests(unittest.TestCase):
    def test_private_labels_only(self):
        self.assertIn("etc/config/r76s_clients",gpt.FILES)
        self.assertFalse(any("var/run" in path for path in gpt.FILES))

    def test_partition_contract(self):
        self.assertEqual(gpt.mbr_v2(sector()),"1234abcd-02")
        for idx in (450,454,458,466,470,474,478,510):
            m=sector()
            m[idx]^=1
            with self.assertRaises(ValueError):
                gpt.mbr_v2(m)
        m=sector()
        m[440:444]=bytes(4)
        with self.assertRaises(ValueError):
            gpt.mbr_v2(m)

    def test_boot_resolution(self):
        args=("mmcblk1","1234abcd-02","ro root=PARTUUID=1234abcd-02 rootwait",
              "mmcblk1\nmmcblk1p1\nmmcblk1p2\n")
        gpt.check_boot_identity(*args)
        for bad in (args[3].replace("blk1","blk2"),args[3].replace("p2","p8"),""):
            with self.assertRaises(ValueError):
                gpt.check_boot_identity(*args[:3],bad)
        for root in ("root=PARTUUID=1234abcd-01","root=/dev/mmcblk1p2",
                     "root=PARTUUID=1234abcd-02 root=PARTUUID=1234abcd-02"):
            with self.assertRaises(ValueError):
                gpt.check_boot_identity(*args[:2],root,args[3])

    def test_sysfs_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            disk=Path(tmp)/"mmcblk0"
            disk.mkdir()
            (disk/"size").write_text(str(8<<21))
            for n,(start,size) in enumerate(((65536,131072),(262144,1048576)),1):
                part=Path(tmp)/("mmcblk0p"+str(n))
                part.mkdir()
                (part/"start").write_text(str(start))
                (part/"size").write_text(str(size))
            def verify():
                gpt.check_ota_disk(disk,io.BytesIO(sector()),"root=PARTUUID=1234abcd-02",
                                   "mmcblk0\nmmcblk0p1\nmmcblk0p2\n")
            verify()
            (part/"size").write_text("524288")
            with self.assertRaises(ValueError):
                verify()

    def test_gzip_member_and_metadata_boundaries(self):
        compressed=synthetic_gzip()
        gpt.check_ota_image(io.BytesIO(compressed+frame(1)))
        gpt.check_ota_image(io.BytesIO(compressed+frame(1)+frame(0)))
        for bad in (compressed[:-1],compressed+gzip.compress(b"extra")+frame(1),
                    compressed+frame(0),gzip.compress(b"short")+frame(1)):
            with self.assertRaises(ValueError):
                gpt.check_ota_image(io.BytesIO(bad))

    def test_read_only_tf_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def write(name,value):
                target=root/name
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(value.encode() if isinstance(value,str) else value)
            block="sys/class/block/mmcblk3"
            mount="90 12 179:98 / /rom ro,relatime - squashfs /dev/root ro\n"
            setup={
                "proc/device-tree/compatible":b"friendlyarm,nanopi-r76s\0rockchip,rk3576\0",
                "usr/share/r76s/openwrt-v2":"taipeione.r76s.openwrt.v2\n",
                "etc/openwrt_release":"DISTRIB_REVISION='R76S-V2.0.0'\nDISTRIB_RELEASE='25.12.6'\nDISTRIB_TARGET='rockchip/armv8'\n",
                "proc/sys/kernel/osrelease":"7.3.9\n","proc/self/mountinfo":mount,
                "sys/dev/block/179:98/uevent":"DEVNAME=mmcblk3p2\n",block+"/device/type":"SD\n",
                block+"/size":"16777216",block+"/queue/logical_block_size":"512",block+"p2/dev":"179:98",
                block+"p1/start":"65536",block+"p1/size":"131072",block+"p2/start":"262144",block+"p2/size":"1048576",
                "dev/mmcblk3":sector()+bytes(512),"proc/cmdline":"root=PARTUUID=1234abcd-02 rw rootwait extra=PRIVATE",
            }
            for k,v in setup.items():
                write(k,v)
            self.assertEqual(gpt.tf_identity(root),dict(medium="TF",device="mmcblk3p2",partuuid="1234abcd-02",
                                                      kernel="7.3.9",version="R76S-V2.0.0"))
            for k,v in [(block+"/device/type","MMC"),(block+"p2/dev","179:2"),(block+"p2/size","1000"),
                        ("proc/self/mountinfo",mount*2),("proc/self/mountinfo",mount.replace("ro,","rw,")),
                        ("sys/dev/block/179:98/uevent","DEVNAME=mmcblk3p8"),("proc/sys/kernel/osrelease","6.12.112"),
                        ("proc/cmdline","root=PARTUUID=1234abcd-01"),("dev/mmcblk3",sector()+b"EFI PART"),
                        ("etc/openwrt_release","DISTRIB_REVISION='other'"),("usr/share/r76s/openwrt-v2","legacy")]:
                write(k,v)
                with self.subTest(k=k),self.assertRaises(ValueError):
                    gpt.tf_identity(root)
                write(k,setup[k])
