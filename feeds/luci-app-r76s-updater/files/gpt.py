#!/usr/bin/python3
"""Read-only live preflight. Offline writer lives exclusively in the test suite."""
import hashlib
import json
import struct
import subprocess
import sys
import uuid
import zipfile
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory

BOARD = "friendlyarm,nanopi-r76s"
LAYOUT = [("uboot",0x4000),("misc",0x6000),("dtbo",0x8000),("resource",0xa000),
          ("kernel",0x12000),("boot",0x26000),("recovery",0x36000),("rootfs",0x46000),
          ("userdata",0x2c6000),("opt",0x5c6000)]
SIZES = {"boot.img":32<<20,"rootfs.img":512<<20}


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def layout(f, sectors):
    def block(lba, size=512):
        f.seek(lba*512)
        data = f.read(size)
        check(len(data)==size, "short disk")
        return data
    mbr = block(0)
    check(mbr[-2:]==b"\x55\xaa", "invalid MBR")
    types = [mbr[450+i*16] for i in range(4)]
    if 238 not in types:
        check(block(1)[:8]!=b"EFI PART" and block(sectors-1)[:8]!=b"EFI PART" and any(types), "missing protective MBR")
        return "MBR", []
    check(types==[238,0,0,0], "hybrid MBR")

    def header(lba, other):
        h = block(lba)
        check(h[:8]==b"EFI PART", "GPT signature")
        size,crc = struct.unpack_from("<II",h,12)
        check(size==92 and zlib.crc32(h[:16]+bytes(4)+h[20:size])==crc,"GPT CRC")
        here,back,first,last = struct.unpack_from("<4Q",h,24)
        start,count,width,checksum = struct.unpack_from("<QIII",h,72)
        check((here,back)==(lba,other) and (count,width)==(128,128),"GPT header")
        check(start==(2 if lba==1 else sectors-33) and 34<=first<=last<=sectors-34,"GPT bounds")
        entries = block(start,16384)
        check(zlib.crc32(entries)==checksum,"GPT entries CRC")
        return h[40:72],entries
    primary = header(1,sectors-1)
    check(primary==header(sectors-1,1),"backup GPT mismatch")
    bounds,entries = primary
    first,last = struct.unpack_from("<QQ",bounds)
    ids = []
    for i,(name,start) in enumerate(LAYOUT):
        e = entries[i*128:i*128+128]
        a,b,flags = struct.unpack_from("<QQQ",e,32)
        uid = str(uuid.UUID(bytes_le=e[16:32]))
        check(e[:16]!=bytes(16) and e[16:32]!=bytes(16) and uid not in ids,"partition identity")
        check(e[56:].decode("utf-16le").rstrip("\0")==name and first<=a==start<=b<=last,name)
        if i+1<len(LAYOUT):
            check(b+1==LAYOUT[i+1][1],"partition size")
        if name=="boot":
            check(flags & 4,"boot attribute missing")
        ids.append(uid)
    check(not any(entries[1280:]),"unexpected partitions")
    return "GPT",ids


def verify(package,key,scope="GPT_PREFLIGHT"):
    with zipfile.ZipFile(package) as z, TemporaryDirectory() as tmp:
        check(sorted(z.namelist())==sorted([*SIZES,"metadata","signature"]),"package contents")
        for n,size in {**SIZES,"signature":64,"metadata":4096}.items():
            check(0<z.getinfo(n).file_size<=size,n)
        for n in ("metadata","signature"):
            (Path(tmp)/n).write_bytes(z.read(n))
        subprocess.run(["openssl","pkeyutl","-verify","-pubin","-inkey",str(Path(key).resolve()),
                        "-rawin","-in","metadata","-sigfile","signature"],cwd=tmp,check=True,stdout=subprocess.DEVNULL)
        info = json.loads(z.read("metadata"))
        check(info["device"]==BOARD and info["layout"]=="r76s-gpt-v1" and info["kernel"]=="7.3.9" and
              info.get("project")=="taipeione.r76s.openwrt.v2" and info.get("scope")==scope,"target mismatch")
        for name,size in SIZES.items():
            check(z.getinfo(name).file_size==size,"payload size")
            with z.open(name) as stream:
                h = hashlib.sha256()
                head = stream.read(4096)
                check(head[:4]==b"hsqs" if name=="rootfs.img" else head[1080:1082]==b"\x53\xef","filesystem")
                if name=="rootfs.img":
                    info["overlay_offset"] = overlay_offset(head)
                h.update(head)
                for chunk in iter(lambda:stream.read(1<<20),b""):
                    h.update(chunk)
                check(h.hexdigest()==info["sha256"][name],"payload hash")
        return info


CONFIGS = ("network","dhcp","firewall","passwall","passwall2","smartdns","r76s_reboot",
           "r76s","r76s_ip_policy","ddns","dockerd","adguardhome","chinadns-ng")
FILES = ["etc/config/"+n for n in CONFIGS]+["etc/adguardhome.yaml","etc/adguardhome/adguardhome.yaml"]
RULE_DIRS = ("etc/passwall","etc/passwall2","etc/smartdns")


def snapshot(root, mode):
    check(mode in ("keep","clean"),"mode")
    if mode == "clean":
        return {}
    paths = [root/n for n in FILES]
    for name in RULE_DIRS:
        folder = root/name
        check(not folder.is_symlink(),"linked rule directory")
        paths.extend(p for p in folder.rglob("*") if p.suffix in (".list",".txt",".conf",".json") or p.parent.name=="rules")
    result = {}
    total = 0
    for path in paths:
        check(not path.is_symlink(),"linked config")
        if not path.exists() or path.is_dir():
            continue
        check(path.resolve()==path and path.is_file() and not path.stat().st_mode & 0o111,"unsafe config")
        total += path.stat().st_size
        check(total<=16<<20,"backup too large")
        content = path.read_bytes()
        check(b"\\0" not in content,"binary config")
        result[str(path.relative_to(root))] = content
    for name in ("network","firewall","dhcp"):
        check(result.get("etc/config/"+name),"missing essential config")
    return result


def overlay_offset(head):
    check(head[:4]==b"hsqs" and len(head)>=96,"SquashFS")
    used = struct.unpack_from("<Q",head,40)[0]
    check(96<=used<=SIZES["rootfs.img"],"SquashFS bounds")
    return (used+65535)//65536*65536


def live():
    compat = Path("/proc/device-tree/compatible").read_bytes().split(b"\0")
    check(BOARD.encode() in compat and b"rockchip,rk3576" in compat,"board")
    disks = [p for p in Path("/sys/class/block").glob("mmcblk[0-9]") if (p/"device/type").read_text().strip()=="MMC"]
    check(len(disks)==1,"eMMC identity")
    disk = disks[0]
    check((disk/"queue/logical_block_size").read_text().strip()=="512","sector size")
    with open("/dev/"+disk.name,"rb") as f:
        kind,ids = layout(f,int((disk/"size").read_text()))
    part = "8" if kind=="GPT" else "2"
    dev = (disk.parent/(disk.name+"p"+part)/"dev").read_text().strip()
    check(any(l.split()[2]==dev and l.split()[4] in ("/rom","/") and " - squashfs " in l
              for l in Path("/proc/self/mountinfo").read_text().splitlines()),"root mount")
    if ids:
        check("root=partuuid="+ids[7] in Path("/proc/cmdline").read_text().lower().split(),"root PARTUUID")
    return kind


if __name__=="__main__":
    try:
        kind = live()
        if sys.argv[1]=="legacy":
            check(kind=="MBR","GPT requires dedicated OTA")
        else:
            check(kind=="GPT","GPT required")
            check(sys.argv[3] in ("keep","clean"),"mode")
            info = verify(sys.argv[2],"/usr/share/r76s/ota-public.pem")
            files = snapshot(Path("/"),sys.argv[3])
            print("GPT 预检通过。模式 %s，计划迁移 %d 个文件，SquashFS 64 KiB 对齐边界 %d。未写入，独立恢复尚未验证。" %
                  (sys.argv[3],len(files),info["overlay_offset"]))
    except Exception as exc:
        print("BLOCKED",type(exc).__name__)
        sys.exit(1)
