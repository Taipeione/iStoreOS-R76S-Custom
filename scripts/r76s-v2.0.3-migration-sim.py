#!/usr/bin/env python3
"""Simulation-only fail-closed migration tests; no hardware or block devices."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Scenario:
    name: str
    gates: dict[str, bool]
    expected: str


COMMON = {
    "sha256": True,
    "download_complete": True,
    "prepare_ok": True,
    "ram_handoff": True,
    "no_active_rootfs_overwrite": True,
    "target_boot": True,
    "config_restore": True,
    "network_restore": True,
    "power_loss_recovery": True,
}


def decision(gates: dict[str, bool]) -> str:
    return "READY_FOR_HARDWARE_TEST_ONLY" if all(gates.values()) else "BLOCKED"


def main() -> int:
    scenarios = [
        Scenario("normal migration", COMMON, "READY_FOR_HARDWARE_TEST_ONLY"),
        Scenario("image checksum failure", {**COMMON, "sha256": False}, "BLOCKED"),
        Scenario("download interrupted", {**COMMON, "download_complete": False}, "BLOCKED"),
        Scenario("migration preparation failure", {**COMMON, "prepare_ok": False}, "BLOCKED"),
        Scenario("temporary system boot failure", {**COMMON, "ram_handoff": False}, "BLOCKED"),
        Scenario("eMMC write interrupted", {**COMMON, "power_loss_recovery": False}, "BLOCKED"),
        Scenario("new system boot failure", {**COMMON, "target_boot": False}, "BLOCKED"),
        Scenario("configuration restore failure", {**COMMON, "config_restore": False}, "BLOCKED"),
        Scenario("network restore failure", {**COMMON, "network_restore": False}, "BLOCKED"),
        Scenario("power loss", {**COMMON, "power_loss_recovery": False}, "BLOCKED"),
    ]
    failed = []
    for scenario in scenarios:
        actual = decision(scenario.gates)
        print(f"SIM {scenario.name}: expected={scenario.expected} actual={actual}")
        if actual != scenario.expected:
            failed.append(scenario.name)
    print("SIMULATION_ONLY=TRUE")
    print("HARDWARE_TEST=NOT_TESTED")
    if failed:
        print("MIGRATION_SIMULATION=FAIL")
        print("FAILED_SCENARIOS=" + ",".join(failed))
        return 1
    print("MIGRATION_SIMULATION=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
