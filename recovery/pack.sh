#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export SOURCE_DATE_EPOCH=0
root=$(mktemp -d)
zip=../input/R76S-V2.0.0-RKDEV.zip
(cd ../input && sha256sum -c R76S-V2.0.0-RKDEV.zip.sha256)
python3 - <<'CHECK'
import json, os
d=json.load(open("../input/BuildInfo.json"))
assert d["source_commit"]==os.environ["GITHUB_SHA"]
assert d["source_run"]==int(os.environ["GITHUB_RUN_ID"])==int(os.environ["KERNEL_RUN"])
assert d["repository"]==os.environ["GITHUB_REPOSITORY"] and d["target"]=="rockchip/armv8"
assert d["kernel_release"]=="7.3.9" and d["device"]=="friendlyarm_nanopi-r76s"
assert d["project_id"]=="taipeione.r76s.openwrt.v2"
CHECK
unzip -q "$zip" boot.img rootfs.img parameter.txt
go test -v main.go upload_test.go
grep -F '0x00010000@0x00036000(recovery),0x00280000@0x00046000(rootfs)' parameter.txt
sha256sum -c KernelHashes
python3 kernel_audit.py --root . --verify
grep -aFq 'Linux version 7.3.9 ' Image
debugfs -R 'dump /kernel.img source.fit' boot.img
test -s source.fit
dumpimage -T flat_dt -p 1 -o r76s.dtb source.fit
test "$(fdtget r76s.dtb / compatible)" = 'friendlyarm,nanopi-r76s rockchip,rk3576'
unsquashfs -d "$root/fs" rootfs.img bin/busybox lib/libc.so lib/ld-musl-aarch64.so.1 'lib/firmware/rtl_nic/rtl8125*.fw'
test -e "$root/fs/lib/firmware/rtl_nic/rtl8125b-2.fw"
test -e "$root/fs/lib/ld-musl-aarch64.so.1"
mkdir -p "$root/fs"/{dev,sys,proc,tmp}
install -m755 init "$root/fs/init"
if test -s ../config/ota-openwrt-v2.pem; then
    cp ../config/ota-openwrt-v2.pem "$root/fs/ota-public.pem"
fi
CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go build -trimpath -ldflags="-s -w" -o "$root/fs/rescue" main.go
(cd "$root/fs" && find . -exec touch -h -d @0 {} + && find . -print0 | LC_ALL=C sort -z | cpio --null -o -H newc --reproducible --owner=0:0 | gzip -n -9) > initramfs.gz
mkdir out
cp Image kernel.config RecoveryKernelAudit.json r76s.dtb initramfs.gz recovery.its README.md out/
cd out
mkimage -E -B 0x1000 -f recovery.its recovery.img
python3 ../check.py
sha256sum BuildInfo.json RecoveryKernelAudit.json recovery.img Image kernel.config r76s.dtb initramfs.gz recovery.its README.md > SHA256SUMS
sha256sum -c SHA256SUMS
