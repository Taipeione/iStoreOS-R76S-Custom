#!/bin/sh
# NanoPi R76S V1.4.6 production preflight.
#
# This script is intentionally read-only. It does not invoke sysupgrade, dd,
# mount, kexec -l, fw_setenv, sfdisk without -d, or any erase/write tool.
# Redirect its stdout to a file on a workstation, not to a production block
# device. Missing utilities are reported as UNKNOWN rather than guessed.

set -u

section() {
    printf '\n===== %s =====\n' "$1"
}

show_file() {
    label="$1"
    path="$2"
    printf '%s: %s\n' "$label" "$path"
    if [ -r "$path" ]; then
        sed -n '1,240p' "$path" 2>&1 || printf 'READ_ERROR\n'
    else
        printf 'UNAVAILABLE\n'
    fi
}

show_command() {
    label="$1"
    shift
    printf '%s:\n' "$label"
    "$@" 2>&1 || printf 'COMMAND_FAILED_OR_UNAVAILABLE\n'
}

printf 'R76S_READONLY_PREFLIGHT=1\n'
printf 'WRITE_OPERATIONS_EXECUTED=0\n'
printf 'HARDWARE_TEST_STATUS=NOT_TESTED_BY_THIS_SCRIPT\n'

section 'SYSTEM IDENTITY'
show_file 'openwrt_release' /etc/openwrt_release
show_command 'uname' uname -a
show_file 'kernel_cmdline' /proc/cmdline

section 'BOOT AND ROOT MOUNTS'
show_file 'bootdisk_helper' /tmp/.bootdisk
show_command 'findmnt' sh -c 'if command -v findmnt >/dev/null 2>&1; then findmnt -o SOURCE,TARGET,FSTYPE,OPTIONS; else cat /proc/mounts; fi'
show_file 'proc_mounts' /proc/mounts
show_command 'blkid' sh -c 'if command -v blkid >/dev/null 2>&1; then blkid; else echo UNAVAILABLE; fi'

section 'BLOCK DEVICES AND PARTITIONS'
show_command 'proc_partitions' cat /proc/partitions
show_command 'lsblk' sh -c 'if command -v lsblk >/dev/null 2>&1; then lsblk -o NAME,SIZE,TYPE,FSTYPE,START,PARTUUID,MOUNTPOINTS; else echo UNAVAILABLE; fi'
show_command 'sfdisk_read_only_dump' sh -c 'if command -v sfdisk >/dev/null 2>&1; then for d in /dev/mmcblk* /dev/mtdblock*; do [ -b "$d" ] && sfdisk --dump "$d" 2>&1 || true; done; else echo UNAVAILABLE; fi'

for disk in /sys/block/mmcblk*; do
    [ -e "$disk" ] || continue
    name=${disk##*/}
    printf 'MMC_DEVICE=%s\n' "$name"
    for field in size logical_block_size removable ro; do
        if [ -r "$disk/$field" ]; then
            printf '  %s=%s\n' "$field" "$(cat "$disk/$field" 2>/dev/null)"
        fi
    done
    for field in type name cid csd serial manfid ocr; do
        if [ -r "$disk/device/$field" ]; then
            printf '  device_%s=%s\n' "$field" "$(cat "$disk/device/$field" 2>/dev/null)"
        fi
    done
    for part in "$disk"/"$name"p*; do
        [ -e "$part" ] || continue
        printf '  PARTITION=%s\n' "${part##*/}"
        for field in start size partition dev; do
            [ -r "$part/$field" ] && printf '    %s=%s\n' "$field" "$(cat "$part/$field" 2>/dev/null)"
        done
    done
done

section 'SPI, SPL, U-BOOT, FIT EVIDENCE'
show_file 'mtd_table' /proc/mtd
show_command 'boot_related_dmesg' sh -c 'dmesg 2>/dev/null | grep -Ei "mmc|emmc|mtd|spi|u-boot|spl|fit|partition|rootfs|kernel" | tail -n 240 || true'
if command -v fw_printenv >/dev/null 2>&1; then
    printf 'uboot_environment_read_only:\n'
    fw_printenv 2>&1 | sed -E 's/((password|secret|token|key)[^=]*)=.*/\1=<REDACTED>/I' || printf 'FW_PRINTENV_FAILED\n'
else
    printf 'uboot_environment_read_only=UNAVAILABLE\n'
fi

section 'MEMORY AND TEMPORARY STORAGE'
show_file 'meminfo' /proc/meminfo
show_command 'free' sh -c 'if command -v free >/dev/null 2>&1; then free -h; else echo UNAVAILABLE; fi'
show_command 'filesystem_space' df -h / /tmp /overlay 2>&1

section 'KEXEC AND ROLLBACK CAPABILITY'
if command -v kexec >/dev/null 2>&1; then
    printf 'kexec_binary=present\n'
else
    printf 'kexec_binary=absent\n'
fi
show_file 'kexec_loaded' /sys/kernel/kexec_loaded
show_file 'kexec_load_disabled' /proc/sys/kernel/kexec_load_disabled
if [ -r /proc/config.gz ] && command -v zcat >/dev/null 2>&1; then
    zcat /proc/config.gz 2>/dev/null | grep -E 'CONFIG_KEXEC|CONFIG_KEXEC_FILE|CONFIG_CRASH_DUMP' || true
else
    printf 'kernel_config_kexec=UNAVAILABLE\n'
fi
printf 'backup_slot_or_rollback=UNKNOWN_UNTIL_HARDWARE_EVIDENCE\n'
printf 'ram_staging_safety=UNKNOWN_UNTIL_HARDWARE_EVIDENCE\n'
printf 'emmc_in_place_repartition_safety=BLOCKED\n'

section 'READ-ONLY SAFETY RESULT'
printf 'NO_PRODUCTION_WRITE_COMMANDS=PASS\n'
printf 'V1_4_6_TO_V2_X_DIRECT_ONLINE_MIGRATION=BLOCKED_UNTIL_EVIDENCE\n'
printf 'REQUIRED_NEXT_STEP=COLLECT_THIS_REPORT_AND_RUN_MIGRATION_AUDIT_OFF_DEVICE\n'
