#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export SOURCE_DATE_EPOCH=0
root=$(mktemp -d)
zip=../input/R76S-V2.0.0-RKDEV.zip
echo "266801862c9183b0152a332ec46e43642ac051b93edd17e858ff450e5eb56fae  $zip" | sha256sum -c -
unzip -q "$zip" boot.img rootfs.img parameter.txt
go test -v main.go upload_test.go
grep -F '0x00010000@0x00036000(recovery),0x00280000@0x00046000(rootfs)' parameter.txt
echo '04e2719edd8cba20c5472ca537e4d70e4be5f30a901e4245c6cdac34eee6e4ff  Image
a0d5691a1939a8ef8ca4790ef975fc2fdb8072523e5f44255659c08ea98d340b  kernel.config' | sha256sum -c -
debugfs -R 'dump /kernel.img source.fit' boot.img
test -s source.fit
dumpimage -T flat_dt -p 1 -o r76s.dtb source.fit
test "$(fdtget r76s.dtb / compatible)" = 'friendlyarm,nanopi-r76s rockchip,rk3576'
unsquashfs -d "$root/fs" rootfs.img bin/busybox lib/libc.so lib/ld-musl-aarch64.so.1 'lib/firmware/rtl_nic/rtl8125*.fw'
test -e "$root/fs/lib/firmware/rtl_nic/rtl8125b-2.fw"
test -e "$root/fs/lib/ld-musl-aarch64.so.1"
mkdir -p "$root/fs"/{dev,sys,proc,tmp}
install -m755 init "$root/fs/init"
cp ../config/ota-public.pem "$root/fs/"
CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go build -trimpath -ldflags="-s -w" -o "$root/fs/rescue" main.go
(cd "$root/fs" && find . -exec touch -h -d @0 {} + && find . -print0 | LC_ALL=C sort -z | cpio --null -o -H newc --reproducible --owner=0:0 | gzip -n -9) > initramfs.gz
mkdir out
cp Image kernel.config r76s.dtb initramfs.gz recovery.its README.md out/
cd out
mkimage -E -B 0x1000 -f recovery.its recovery.img
python3 ../check.py
sha256sum BuildInfo.json recovery.img Image kernel.config r76s.dtb initramfs.gz recovery.its README.md > SHA256SUMS
sha256sum -c SHA256SUMS
