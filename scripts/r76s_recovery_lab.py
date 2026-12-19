"""Offline GPT rehearsal. Only anonymous temporary files may be write targets."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

from test_r76s_gpt import disk, SECTORS, gpt

M = 1048576
P6 = 0x26000*512
P8 = 0x46000*512
END = 0x2c6000*512
RANGES = [(P6,32*M),(P8,END-P8)]


def copy(src,dst,count):
    while count:
        buf = src.read(min(count,M))
        gpt.check(buf,"short source")
        gpt.check(dst.write(buf)==len(buf),"short write")
        count -= len(buf)


def digest(stream,start,count):
    stream.seek(start)
    h = hashlib.sha256()
    while count:
        data = stream.read(min(count,M))
        gpt.check(data,"short read")
        h.update(data)
        count -= len(data)
    return h.hexdigest()


def regions(f):
    edges = [0]+[start*512 for _,start in gpt.LAYOUT]+[(SECTORS-33)*512,SECTORS*512]
    return [digest(f,a,b-a) for a,b in zip(edges,edges[1:])]


def bundle(src,out):
    # Ephemeral lab key is never a firmware trust anchor.
    with tempfile.TemporaryDirectory() as d:
        key = Path(d)/"lab.key"
        def ssl(*args):
            subprocess.run(["openssl",*args],check=True)
        ssl("genpkey","-algorithm","ED25519","-out",key)
        ssl("pkey","-in",key,"-pubout","-out",out/"LAB.pem")
        info = dict(device=gpt.BOARD,layout="r76s-gpt-v1",kernel="7.3.9",project="taipeione.r76s.openwrt.v2",sha256={},scope="LAB_ONLY")
        for name,size in gpt.SIZES.items():
            with (src/name).open("rb") as f:
                info["sha256"][name] = digest(f,0,size)
        (Path(d)/"metadata").write_text(json.dumps(info))
        ssl("pkeyutl","-sign","-inkey",key,"-rawin","-in",Path(d)/"metadata","-out",Path(d)/"signature")
        package = out/"R76S-V2.0.0-GPT-LAB.zip"
        with zipfile.ZipFile(package,"x",zipfile.ZIP_DEFLATED) as z:
            for n in gpt.SIZES:
                z.write(src/n,n)
            for n in ("metadata","signature"):
                z.write(Path(d)/n,n)
        return package


def overlay(tmp,files,length):
    tree = tmp/"tree"
    (tree/"upper").mkdir(parents=True)
    (tree/"work").mkdir()
    for name,data in files.items():
        p = tree/"upper"/name
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(data)
        p.chmod(0o600)
    img = tmp/"overlay.ext4"
    with img.open("xb") as f:
        f.truncate(length)
    subprocess.run(["mke2fs","-q","-F","-t","ext4","-L","rootfs_data","-d",tree,img],check=True)
    return img


def run(src,out):
    out.mkdir()
    pkg = bundle(src,out)
    info = gpt.verify(pkg,out/"LAB.pem",scope="LAB_ONLY")
    offset = info["overlay_offset"]
    with tempfile.TemporaryDirectory() as t, tempfile.TemporaryFile() as f, tempfile.TemporaryFile() as rescue:
        gpt.check(stat.S_ISREG(os.fstat(f.fileno()).st_mode),"regular lab file only")
        disk(f)
        ids = gpt.layout(f,SECTORS)
        root = Path(t).resolve()
        for n in gpt.FILES+["etc/passwall/rules/custom","etc/passwall2/rules/custom","etc/smartdns/custom.conf"]:
            p = root/n
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_text("fixture "+n+"\n")
        for name in ("network","dhcp","firewall","passwall","passwall2","r76s_reboot"):
            data = {"network":"config interface 'lan'\n option ipaddr '192.168.50.1'\nconfig interface 'wan'\n option proto 'pppoe'\n option ipv6 'auto'",
                    "dhcp":"config dnsmasq\n list server '127.0.0.1#15355'",
                    "firewall":"config redirect\n option src_dport '12345'",
                    "r76s_reboot":"config scheduled_reboot 'main'\n option enabled '0'"}
            (root/"etc/config"/name).write_text(data.get(name,"config shunt_rules 'WeChatDirect'\n option network 'tcp,udp'\n option node '_direct'\nconfig shunt_rules 'AppleEcosystem'"))
        (root/"etc/shadow").write_text("excluded")
        # Seed old filesystem and stale data beyond the 512 MiB image.
        for name,start in (("boot.img",P6),("rootfs.img",P8)):
            f.seek(start)
            with (src/name).open("rb") as stream:
                copy(stream,f,gpt.SIZES[name])
        f.seek(END-4096)
        f.write(b"stale"*800)
        f.seek(P6+1024*1024)
        f.write(b"old boot")
        f.seek(P8+1024)
        f.write(b"old payload")
        before = regions(f)
        for start,length in RANGES:
            f.seek(start)
            copy(f,rescue,length)
        rescue.flush()
        os.fsync(rescue.fileno())
        checksum = digest(rescue,0,32*M+END-P8)
        for mode,interrupt in [("keep","root"),("clean","boot"),("keep",None),("clean",None)]:
            files = gpt.snapshot(root,mode)
            gpt.check(("etc/config/network" in files)==(mode=="keep") and "etc/shadow" not in files,"selection")
            with tempfile.TemporaryDirectory() as work, zipfile.ZipFile(pkg) as z:
                work = Path(work)
                img = overlay(work,files,END-P8-offset)
                f.seek(P8)
                with z.open("rootfs.img") as stream:
                    copy(stream,f,offset//2 if interrupt=="root" else offset)
                if interrupt!="root":
                    with img.open("rb") as stream:
                        copy(stream,f,END-P8-offset)
                    f.seek(P6)
                    with z.open("boot.img") as stream:
                        copy(stream,f,16*M if interrupt else 32*M)
                f.flush()
                os.fsync(f.fileno())
                after = regions(f)
                gpt.check(after[8]!=before[8], "root write missing")
                gpt.check(all(a==b for i,(a,b) in enumerate(zip(before,after)) if i not in (6,8)),"protected region changed")
                gpt.check(gpt.layout(f,SECTORS)==ids,"identity")
                if not interrupt:
                    gpt.check(after[6]==info["sha256"]["boot.img"],"boot")
                    with (src/"rootfs.img").open("rb") as stream:
                        gpt.check(digest(f,P8,offset)==digest(stream,0,offset),"squashfs")
                    with img.open("rb") as stream:
                        gpt.check(digest(f,P8+offset,END-P8-offset)==digest(stream,0,END-P8-offset),"overlay")
                    subprocess.run([shutil.which("7zz") or "7z","x","-y","-o"+str(work/"verify"),img],check=True,stdout=subprocess.DEVNULL)
                    upper = work/"verify/upper"
                    gpt.check(upper.is_dir() and {str(p.relative_to(upper)):p.read_bytes() for p in upper.rglob("*") if p.is_file()}==files,"restored settings")
                gpt.check(digest(rescue,0,32*M+END-P8)==checksum,"rescue hash")
                rescue.seek(0)
                for start,length in RANGES:
                    f.seek(start)
                    copy(rescue,f,length)
                gpt.check(regions(f)==before,"full recovery")
                print("SIMULATION",mode,interrupt or "complete","all partitions verified")
    (out/"Recovery-LAB.json").write_text(json.dumps(dict(status="SIMULATION_ONLY",boot="NOT TESTED",
        offset=offset,source=info,backup="temporary, not a board recovery image"),indent=2))


if __name__=="__main__":
    run(Path(sys.argv[1]),Path(sys.argv[2]))
