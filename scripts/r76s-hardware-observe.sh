#!/bin/sh
# Collect read-only observations from a NanoPi R76S.
# This writes only to the explicitly selected output directory (default /tmp).

set -eu
OUT=/tmp/r76s-hardware-evidence
while [ "$#" -gt 0 ]; do
    case "$1" in
        -o|--output)
            [ "$#" -ge 2 ] || { echo "missing output directory" >&2; exit 2; }
            OUT=$2
            shift 2
            ;;
        -h|--help)
            echo "usage: $0 [--output DIR]"
            exit 0
            ;;
        *)
            echo "unknown argument: $1" >&2
            exit 2
            ;;
    esac
done

mkdir -p "$OUT"

capture() {
    name=$1
    shift
    if command -v "$1" >/dev/null 2>&1; then
        "$@" > "$OUT/$name" 2>&1 || true
    else
        printf 'COMMAND_UNAVAILABLE=%s\n' "$1" > "$OUT/$name"
    fi
}

read_dt() {
    path=$1
    destination=$2
    if [ -r "$path" ]; then
        tr '\000' '\n' < "$path" > "$OUT/$destination" 2>/dev/null || cp "$path" "$OUT/$destination"
    else
        printf 'MISSING=%s\n' "$path" > "$OUT/$destination"
    fi
}

read_dt /proc/device-tree/model model.txt
read_dt /proc/device-tree/compatible compatible.txt
capture kernel.txt uname -a
capture cmdline.txt cat /proc/cmdline
capture mounts.txt findmnt -rn -o SOURCE,TARGET,FSTYPE,OPTIONS
capture partitions.txt cat /proc/partitions
capture block-devices.txt lsblk -O
capture block-identifiers.txt blkid
capture network.txt ip -details address
capture routes.txt ip -details route
capture link-drivers.txt sh -c 'for n in /sys/class/net/*; do [ -e "$n" ] || continue; i=${n##*/}; printf "[%s] " "$i"; readlink -f "$n/device/driver" 2>/dev/null || true; done'
capture services.txt sh -c 'for s in dnsmasq pppoe luci rpcd cron; do if command -v service >/dev/null 2>&1; then service "$s" status 2>&1 || true; else printf "%s: service-command-unavailable\n" "$s"; fi; done'
capture system-board.txt ubus call system board
capture storage.txt sh -c 'for d in /sys/class/block/mmcblk[0-9]; do echo "$d"; cat "$d/device/type"; done'
capture speeds.txt sh -c 'for n in /sys/class/net/*; do echo "$n"; cat "$n/speed"; done'

model=$(tr '\n' ' ' < "$OUT/model.txt" 2>/dev/null || true)
root_mount=$(findmnt -rn -o SOURCE / 2>/dev/null || true)
rom_mount=$(findmnt -rn -o SOURCE /rom 2>/dev/null || true)
root_source="$root_mount $rom_mount"
partition_table=FAIL
root_mount_status=FAIL
emmc_root=FAIL
root_partuuid=FAIL
dual_2p5g=FAIL
target=FAIL
soc=FAIL

# Observation alone cannot establish boot provenance or a GPT contract.
grep -qi r76s "$OUT/model.txt" && target=PASS || true
grep -qi rk3576 "$OUT/compatible.txt" && soc=PASS || true
partition_table=NOT_TESTED
root_mount_status=NOT_TESTED
emmc_root=NOT_TESTED
root_partuuid=NOT_TESTED
dual_2p5g=NOT_TESTED

cat > "$OUT/live-checks.env" <<EOF
TARGET_MATCH=$target
SOC_RK3576=$soc
PARTITION_TABLE=$partition_table
ROOT_MOUNT=$root_mount_status
EMMC_ROOT=$emmc_root
ROOT_PARTUUID=$root_partuuid
DUAL_2P5G=$dual_2p5g
EOF

date -u '+%Y-%m-%dT%H:%M:%SZ' > "$OUT/collected-at.txt"
printf '%s\n' 'READ_ONLY_COLLECTION=PASS' > "$OUT/collection-status.txt"
printf '%s\n' 'External operator evidence required: rkdevtool-download.log reboot.log powerloss-recovery.log ota-boundary.log' > "$OUT/README.txt"

echo "R76S_HARDWARE_OBSERVE=PASS output=$OUT"
echo "R76S_HARDWARE_OBSERVE=NOTICE no hardware test is inferred by this collector"
