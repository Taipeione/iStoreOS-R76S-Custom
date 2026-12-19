#!/bin/bash
set -euo pipefail
base=$PWD
mkdir -p "$RUNNER_TEMP/kernel"
cd "$RUNNER_TEMP/kernel"
git clone -q --filter=blob:none --no-checkout https://github.com/openwrt/openwrt.git ow
git -C ow sparse-checkout set include scripts target/linux/generic target/linux/rockchip
git -C ow checkout -q --detach "$OPENWRT_COMMIT"
test "$(git -C ow rev-parse HEAD)" = "$OPENWRT_COMMIT"
url=https://cdn.kernel.org/pub/linux/kernel/v7.x/linux-7.3.9.tar.xz
curl --fail --location --retry 4 -O "$url"
echo "0b4e36affa68dcfe85fee4575e1760060fbf5d47b1794d63f9509c1a5dcc34ae  linux-7.3.9.tar.xz" | sha256sum -c -
tar -xf linux-7.3.9.tar.xz
k=$PWD/linux-7.3.9
ow=$PWD/ow
python3 "$base/build/v2/linux73.py" "$ow" --rescue
g=$ow/target/linux/generic
r=$ow/target/linux/rockchip
for tree in "$g/files" "$g/files-7.3" "$r/files" "$r/files-7.3"; do
    if test -d "$tree"; then cp -a "$tree/." "$k/"; fi
done
for patches in "$g/pending-7.3" "$g/hack-7.3" "$r/patches-7.3"; do
    "$ow/scripts/patch-kernel.sh" "$k" "$patches"
done
cd "$k"
export ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu-
"$ow/scripts/kconfig.pl" + "$g/config-7.3" "$r/armv8/config-7.3" > .config
# The RAM preflight serves only an initramfs. Keep storage drivers in
# the full firmware. A separate board-tested installer is required for writes.
scripts/config -e EXPERT -d BLOCK -d BLK_DEV_SD -d BLK_DEV_NVME -d USB_STORAGE -d SCSI_UFSHCD \
    -d SCSI_UFS_ROCKCHIP -d NVMEM_SYSFS -d DEVMEM -e BLK_DEV_INITRD -e RD_GZIP -e DEVTMPFS -e TMPFS -e PROC_FS -e SYSFS \
    -e NET -e INET -e PCI -e NETDEVICES -e ETHERNET -e NET_VENDOR_REALTEK -e R8169 -e REALTEK_PHY \
    -e FW_LOADER -e BINFMT_ELF -e BINFMT_SCRIPT -e UNIX -e IKCONFIG -e IKCONFIG_PROC \
    -e CMDLINE_FORCE --set-str CMDLINE 'rdinit=/init panic=0' -d MODULES -d MMC_BLOCK -d MTD -d SPI_ROCKCHIP_SFC -d SPI_SPIDEV \
    -d EXT4_FS -d SQUASHFS -d KEXEC -d KEXEC_FILE -d SWAP -d DEBUG_INFO -d DEBUG_INFO_BTF
make olddefconfig
for flag in BLK_DEV_INITRD RD_GZIP R8169 TMPFS DEVTMPFS CMDLINE_FORCE INET PCI BINFMT_ELF; do
    grep -Fx "CONFIG_$flag=y" .config
done
if grep -E '^CONFIG_(MMC_BLOCK|MTD|SPI_SPIDEV)=[ym]' .config; then exit 1; fi
PYTHONPATH="$base/recovery" python3 -B -c 'from pathlib import Path; from kernel_audit import check_config; check_config(Path(".config").read_bytes())'
make -j"$(nproc)" Image
cp arch/arm64/boot/Image "$base/recovery/Image"
cp .config "$base/recovery/kernel.config"
(cd "$base/recovery" && sha256sum Image kernel.config > KernelHashes)
python3 "$base/recovery/kernel_audit.py" --root "$base/recovery"
