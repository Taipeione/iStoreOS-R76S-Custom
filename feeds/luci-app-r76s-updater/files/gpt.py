#!/usr/bin/python3
"""Read-only live preflight. Offline writer lives exclusively in the test suite."""
import hashlib
import json
import re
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


CONFIGS = ("network","dhcp","firewall","passwall","passwall2","smartdns","r76s_reboot","r76s_clients",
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


# Exact ptgen -p 64m -p 512m -l 32768 geometry, in 512-byte sectors.
MBR_V2 = ((128, 0x83, 65536, 131072), (0, 0x83, 262144, 1048576))
IMAGE_SIZE = (MBR_V2[1][2]+MBR_V2[1][3])*512


def mbr_v2(sector):
    check(len(sector)==512 and sector[-2:]==b"\x55\xaa", "MBR signature")
    parts = tuple(struct.unpack_from("<B3xB3xII",sector,446+16*i) for i in range(2))
    check(parts==MBR_V2 and sector[478:510]==bytes(32), "V2 partition table")
    signature = struct.unpack_from("<I", sector, 440)[0]
    check(signature!=0, "empty disk signature")
    return f"{signature:08x}-02"


def check_ota_image(file):
    # fwtool appends metadata after the gzip member. Bound output, verify
    # the member CRC and size, and retain only the three necessary headers.
    wanted = {0:512, 512:8, MBR_V2[0][2]*512+1080:2, MBR_V2[1][2]*512:96}
    headers = {pos:bytearray() for pos in wanted}
    member = zlib.decompressobj(16+zlib.MAX_WBITS)
    offset = 0
    while not member.eof:
        chunk = member.unconsumed_tail or file.read(65536)
        check(chunk, "truncated OTA image")
        data = member.decompress(chunk, 1<<20)
        end = offset+len(data)
        check(end<=IMAGE_SIZE, "oversized OTA image")
        for pos,size in wanted.items():
            if pos<end and pos+size>offset:
                headers[pos].extend(data[max(0,pos-offset):pos+size-offset])
        offset=end
    check(offset==IMAGE_SIZE, "image length")
    # Do not accept a second gzip member, even when the boundary falls
    # exactly on a read. fwtool -i still verifies its own metadata checksum.
    trailer = member.unused_data+file.read(131073)
    check(16<=len(trailer)<=131072, "fwtool trailer length")
    types = []
    while trailer:
        check(len(trailer)>=16 and trailer[-16:-12]==b"FWx0", "fwtool frame")
        length = int.from_bytes(trailer[-4:],"big")
        check(16<length<=len(trailer) and len(types)<2, "fwtool length")
        types.append(trailer[-8])
        trailer = trailer[:-length]
    check(types in ([1],[0,1]), "fwtool metadata required")
    mbr_v2(headers[0])
    check(headers[512]!=b"EFI PART", "unexpected GPT")
    check(headers[MBR_V2[0][2]*512+1080]==b"\x53\xef", "boot filesystem")
    overlay_offset(headers[MBR_V2[1][2]*512])


def check_boot_identity(disk, partuuid, cmdline, resolved):
    roots = [x for x in cmdline.lower().split() if x.startswith("root=")]
    check(roots==["root=partuuid="+partuuid], "root PARTUUID")
    check(resolved.splitlines()==[disk,disk+"p1",disk+"p2"], "OpenWrt boot device mismatch")


def check_ota_disk(disk, device, cmdline, resolved):
    signature = mbr_v2(device.read(512))
    check(int((disk/"size").read_text())>=IMAGE_SIZE//512, "short eMMC")
    for i,(_,_,start,size) in enumerate(MBR_V2,1):
        part = disk.parent/(disk.name+"p"+str(i))
        check((int((part/"start").read_text()),int((part/"size").read_text()))==(start,size),
              "partition mapping mismatch")
    check_boot_identity(disk.name,signature,cmdline,resolved)


def tf_identity(root):
    """Identify the mounted read-only root. This cannot identify the SPL source."""
    def text(name):
        return (root/name).read_text().strip()

    compat = (root/"proc/device-tree/compatible").read_bytes().split(b"\0")
    check(BOARD.encode() in compat and b"rockchip,rk3576" in compat, "board")
    check(text("usr/share/r76s/openwrt-v2")=="taipeione.r76s.openwrt.v2", "project")
    version = "R76S-V2.0.0"
    kernel = text("proc/sys/kernel/osrelease")
    release = text("etc/openwrt_release").splitlines()
    for field,value in (("REVISION",version),("RELEASE","25.12.6"),("TARGET","rockchip/armv8")):
        check([s for s in release if s.startswith("DISTRIB_"+field+"=")] ==
              [f"DISTRIB_{field}='{value}'"], "version")
    check(kernel=="7.3.9", "kernel")
    mounts = [s.split() for s in text("proc/self/mountinfo").splitlines() if " - squashfs " in s]
    roots = [m for m in mounts if len(m)>5 and m[4] in ("/rom","/")]
    check(len(roots)==1 and roots[0][3]=="/" and "ro" in roots[0][5].split(","), "mount")
    dev = roots[0][2]
    check(re.fullmatch(r"[0-9]+:[0-9]+",dev), "device")
    names = re.findall(r"^DEVNAME=(mmcblk[0-9]+)p2$", text("sys/dev/block/"+dev+"/uevent"), re.M)
    check(len(names)==1, "partition")
    name = names[0]
    disk = root/"sys/class/block"/name
    check(text(disk/"device/type")=="SD", "not_tf")
    check(text(disk/"queue/logical_block_size")=="512", "sector")
    check(text(disk.parent/(name+"p2")/"dev")==dev, "binding")
    check(int(text(disk/"size"))>=IMAGE_SIZE//512, "capacity")
    for i,(_,_,start,size) in enumerate(MBR_V2,1):
        part = disk.parent/(name+"p"+str(i))
        check((int(text(part/"start")),int(text(part/"size")))==(start,size), "geometry")
    with (root/"dev"/name).open("rb") as device:
        partuuid = mbr_v2(device.read(512))
        check(device.read(8)!=b"EFI PART", "gpt")
    roots = [v.lower() for v in text("proc/cmdline").split() if v.startswith("root=")]
    check(roots==["root=partuuid="+partuuid], "partuuid")
    return dict(medium="TF",device=name+"p2",partuuid=partuuid,kernel=kernel,version=version)


def openwrt_devices():
    # Ask the exact read-only resolver also used by Rockchip platform_do_upgrade.
    resolver = """. /lib/functions.sh && . /lib/upgrade/common.sh &&
        export_bootdevice && export_partdevice diskdev 0 &&
        export_partdevice bootpart 1 && export_partdevice rootpart 2 &&
        printf '%s\\n' "$diskdev" "$bootpart" "$rootpart" """
    return subprocess.check_output(["/bin/sh","-c",resolver],text=True,timeout=15)


def live(ota=False):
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
    if ota:
        check(kind=="MBR","GPT requires dedicated OTA")
        check(Path("/usr/share/r76s/openwrt-v2").read_text().strip()=="taipeione.r76s.openwrt.v2", "wrong project")
        with open("/dev/"+disk.name,"rb") as device:
            check_ota_disk(disk,device,Path("/proc/cmdline").read_text(),openwrt_devices())
    if ids:
        check("root=partuuid="+ids[7] in Path("/proc/cmdline").read_text().lower().split(),"root PARTUUID")
    return kind


if __name__=="__main__":
    try:
        if sys.argv[1:]==["tf-identity"]:
            print(json.dumps(tf_identity(Path("/"))))
        elif sys.argv[1:]==["postboot"]:
            live(ota=True)
        elif len(sys.argv) in (2,3) and sys.argv[1]=="ota":
            image=Path(sys.argv[2] if len(sys.argv)==3 else "/tmp/firmware.img")
            if image!=Path("/tmp/firmware.img"):
                check(re.fullmatch(r"/tmp/r76s-upload\.[A-Za-z0-9]{8}/image",str(image)) and
                      image.resolve()==image and image.is_file(), "upload path")
            with image.open("rb") as file:
                check_ota_image(file)
            live(ota=True)
        else:
            kind = live()
            check(kind=="GPT","GPT required")
            check(sys.argv[3] in ("keep","clean"),"mode")
            info = verify(sys.argv[2],"/usr/share/r76s/ota-public.pem")
            files = snapshot(Path("/"),sys.argv[3])
            print("GPT 预检通过。模式 %s，计划迁移 %d 个文件，SquashFS 64 KiB 对齐边界 %d。未写入，独立恢复尚未验证。" %
                  (sys.argv[3],len(files),info["overlay_offset"]))
    except Exception as exc:
        print("BLOCKED",type(exc).__name__)
        sys.exit(1)
