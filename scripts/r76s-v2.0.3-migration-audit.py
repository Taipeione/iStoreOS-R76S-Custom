#!/usr/bin/env python3
"""Fail-closed audit for the proposed V1.4.6 -> V2.x migration.

The evidence file must be collected read-only from the real production R76S.
This audit never opens a block device and never authorizes sysupgrade, kexec,
partitioning, eMMC, SPI, USB or MASKROM writes.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


REQUIRED_TRUE = (
    ("evidence_collected_read_only", "read-only production evidence is missing"),
    ("device_is_nanopi_r76s", "device identity is not proven as NanoPi R76S"),
    ("storage_layout_recorded", "storage layout is not recorded"),
    ("boot_chain_recorded", "SPL/U-Boot/FIT boot chain is not recorded"),
    ("rootfs_and_boot_device_recorded", "rootfs and boot device are not recorded"),
    ("ram_staging_proven", "RAM staging environment is not proven"),
    ("kexec_or_equivalent_proven", "kexec or an equivalent safe handoff is not proven"),
    ("spare_slot_or_reliable_rollback_proven", "spare slot or reliable rollback is not proven"),
    ("power_loss_recovery_proven", "power-loss recovery is not proven"),
    ("no_active_rootfs_overwrite", "active rootfs overwrite safety is not proven"),
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    failures: list[str] = []
    if not args.evidence.is_file():
        failures.append(f"missing evidence file: {args.evidence}")
        data: dict = {}
    else:
        try:
            data = json.loads(args.evidence.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            failures.append(f"evidence is not valid JSON: {exc}")
            data = {}

    for key, message in REQUIRED_TRUE:
        if data.get(key) is not True:
            failures.append(message)

    if data.get("current_version") != "R76S-V1.4.6":
        failures.append("current_version must be exactly R76S-V1.4.6")
    if data.get("current_release") != "24.10.8":
        failures.append("current_release must be exactly 24.10.8")
    if data.get("target_device") != "friendlyarm_nanopi-r76s":
        failures.append("target_device is not friendlyarm_nanopi-r76s")
    if data.get("partition_table") not in {"mbr", "gpt"}:
        failures.append("partition_table must be recorded as mbr or gpt")
    if not isinstance(data.get("partitions"), list) or not data["partitions"]:
        failures.append("complete partitions list is missing")
    if data.get("active_rootfs_overwrite") is True:
        failures.append("active_rootfs_overwrite is true")
    if data.get("hardware_test_status") != "NOT_TESTED":
        failures.append("hardware_test_status must remain NOT_TESTED until actual test")

    result = "PASS" if not failures else "BLOCKED"
    report = [
        "# R76S V2.0.3 OTA Migration Audit",
        "",
        f"- Result: **{result}**",
        "- Scope: read-only evidence only; no production write was performed.",
        "- V1.4.6 direct LuCI migration: **BLOCKED unless every gate passes and is hardware-tested**.",
        "- Hardware test status: **NOT TESTED**.",
        "",
    ]
    if failures:
        report += ["## Blocking findings", ""] + [f"- {item}" for item in failures]
    else:
        report += [
            "## Gates",
            "",
            "All evidence gates are present. This is still a pre-hardware review and does not authorize writing.",
        ]
    text = "OTA_MIGRATION_AUDIT=" + result + "\n\n" + "\n".join(report) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text)
    print(text, end="")
    return 0 if not failures else 2


if __name__ == "__main__":
    raise SystemExit(main())
