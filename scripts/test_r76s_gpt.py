import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import uuid
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"feeds/luci-app-r76s-updater/files"))
import gpt

SECTORS = 0x600000


def disk(f):
    f.truncate(512*SECTORS)
    m = bytearray(512)
    m[450] = 238
    m[-2:] = b"\x55\xaa"
    f.write(m)
    table = bytearray(16384)
    for i,(name,start) in enumerate(gpt.LAYOUT):
        end = gpt.LAYOUT[i+1][1]-1 if i<9 else SECTORS-34
        struct.pack_into("<16s16sQQQ72s",table,i*128,uuid.uuid4().bytes_le,uuid.uuid4().bytes_le,
                         start,end,4 if i==5 else 0,name.encode("utf-16le"))
    guid = uuid.uuid4().bytes_le
    for pos,back,arr in [(1,SECTORS-1,2),(SECTORS-1,1,SECTORS-33)]:
        header = bytearray(struct.pack("<8s4I4Q16sQ3I",b"EFI PART",65536,92,0,0,pos,back,34,
                                       SECTORS-34,guid,arr,128,128,zlib.crc32(table)))
        struct.pack_into("<I",header,16,zlib.crc32(header))
        f.seek(pos*512)
        f.write(header)
        f.seek(arr*512)
        f.write(table)


class DiskTests(unittest.TestCase):
    def test_mbr_and_gpt(self):
        with tempfile.TemporaryFile() as f:
            disk(f)
            self.assertEqual(gpt.layout(f,SECTORS)[0],"GPT")
            f.seek(450)
            f.write(b"\x83")
            with self.assertRaises(ValueError):
                gpt.layout(f,SECTORS)
            f.seek(512)
            f.write(bytes(512))
            with self.assertRaises(ValueError):
                gpt.layout(f,SECTORS)
            f.seek((SECTORS-1)*512)
            f.write(bytes(512))
            self.assertEqual(gpt.layout(f,SECTORS)[0],"MBR")

    def test_backup_corruption(self):
        with tempfile.TemporaryFile() as f:
            disk(f)
            f.seek((SECTORS-1)*512)
            f.write(b"X")
            with self.assertRaises(ValueError):
                gpt.layout(f,SECTORS)

    def test_interruption_requires_external_recovery(self):
        # No block device argument. An independent copy models a lab rescue host.
        with tempfile.TemporaryFile() as f, tempfile.TemporaryDirectory() as tmp:
            disk(f)
            before = gpt.layout(f,SECTORS)
            offsets = [start*512 for _,start in gpt.LAYOUT]
            for i, offset in enumerate(offsets):
                f.seek(offset)
                f.write(bytes([i+1])*4096)
            def read_region(i):
                f.seek(offsets[i])
                return f.read(4096)
            original = [read_region(i) for i in range(10)]
            rescue = Path(tmp)
            for i in (5,7):
                (rescue/str(i)).write_bytes(original[i])
            for stop in (1,2,3,4):
                for step,i in enumerate((7,7,5,5),1):
                    f.seek(offsets[i]+((step-1)%2)*2048)
                    f.write(b"N"*2048)
                    if step==stop:
                        f.flush()
                        os.fsync(f.fileno())
                        break
                self.assertEqual(gpt.layout(f,SECTORS),before)
                self.assertNotEqual(read_region(7),original[7])
                for i in (5,7):
                    f.seek(offsets[i])
                    f.write((rescue/str(i)).read_bytes())
                self.assertEqual([read_region(i) for i in range(10)],original)

    def test_signed_rehearsal(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            def ssl(*args):
                subprocess.run(["openssl",*args],cwd=temp,check=True)
            ssl("genpkey","-algorithm","ED25519","-out","private")
            ssl("pkey","-in","private","-pubout","-out","public")
            src = Path(os.environ.get("R76S_GPT_INPUT", ROOT/"outputs/verify33-inner"))
            info = dict(device=gpt.BOARD,layout="r76s-gpt-v1",kernel="7.3.9",project="taipeione.r76s.openwrt.v2",scope="GPT_PREFLIGHT",sha256={})
            for name in gpt.SIZES:
                with (src/name).open("rb") as f:
                    h=hashlib.sha256()
                    for b in iter(lambda:f.read(1048576),b""):
                        h.update(b)
                    info["sha256"][name]=h.hexdigest()
            package = base/"test.zip"
            def sign():
                (base/"metadata").write_text(json.dumps(info))
                ssl("pkeyutl","-sign","-inkey","private","-rawin","-in","metadata","-out","signature")
            info["device"]="wrong-board"
            sign()
            with zipfile.ZipFile(package,"w") as z:
                for name in gpt.SIZES:
                    z.writestr(name,b"wrong")
                for name in ("metadata","signature"):
                    z.write(base/name,name)
            with self.assertRaisesRegex(ValueError,"target mismatch"):
                gpt.verify(package,base/"public")
            info["device"]=gpt.BOARD
            sign()
            with zipfile.ZipFile(package,"w",zipfile.ZIP_DEFLATED) as z:
                for n in gpt.SIZES:
                    z.write(src/n,n)
                for n in ("metadata","signature"):
                    z.write(base/n,n)
            gpt.verify(package,base/"public")
            with zipfile.ZipFile(package) as z:
                for keep in (True,False):
                    with tempfile.TemporaryFile() as f:
                        disk(f)
                        before = gpt.layout(f,SECTORS)
                        config = {"r76s_reboot":"disabled","network":"lab"}
                        backup = config.copy() if keep else {}
                        for i,n in [(5,"boot.img"),(7,"rootfs.img")]:
                            start = gpt.LAYOUT[i][1]*512
                            f.seek(start)
                            with z.open(n) as stream:
                                for b in iter(lambda:stream.read(1048576),b""):
                                    f.write(b)
                            f.seek(start)
                            h=hashlib.sha256()
                            for _ in range(gpt.SIZES[n]//1048576):
                                h.update(f.read(1048576))
                            self.assertEqual(h.hexdigest(),info["sha256"][n])
                        self.assertEqual(before,gpt.layout(f,SECTORS))
                        self.assertEqual(bool(backup),keep)
            with package.open("r+b") as f:
                f.seek(1024)
                f.write(b"bad")
            with self.assertRaises((ValueError,zipfile.BadZipFile,zlib.error)):
                gpt.verify(package,base/"public")
