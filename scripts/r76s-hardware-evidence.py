#!/usr/bin/env python3
"""Build HardwareEvidence.json from live observations and operator logs.

The packager stays fail-closed: RKDevTool, reboot, power-loss recovery, and
OTA-boundary tests require separately supplied logs beginning with STATUS=PASS.
Missing evidence remains NOT_TESTED and can never become a release pass here.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path


LIVE_TESTS = {
    "gpt_partition_contract": ("PARTITION_TABLE", "partitions.txt"),
    "kernel_rootfs_contract": ("ROOT_MOUNT", "mounts.txt"),
    "emmc_boot": ("EMMC_ROOT", "mounts.txt"),
    "root_partuuid_storage": ("ROOT_PARTUUID", "block-identifiers.txt"),
    "dual_2p5g": ("DUAL_2P5G", "link-drivers.txt"),
}
EXTERNAL_TESTS = {
    "rkdevtool_download": "rkdevtool-download.log",
    "reboot": "reboot.log",
    "powerloss_recovery": "powerloss-recovery.log",
    "ota_boundary": "ota-boundary.log",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(errors="replace").splitlines():
        if "=" in raw:
            key, value = raw.split("=", 1)
            values[key] = value
    return values


def identity(observations: Path) -> tuple[str, str]:
    model = (observations / "model.txt").read_text(errors="replace").strip()
    compatible = (observations / "compatible.txt").read_text(errors="replace").strip()
    target = "friendlyarm_nanopi-r76s" if "r76s" in model.lower() else model
    soc = "RK3576" if "rk3576" in compatible.lower() else compatible
    return target, soc


def copy_evidence(source: Path, destination: Path) -> str:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    return sha256(destination)


def build(observations: Path, output: Path, external: Path | None) -> None:
    if not observations.is_dir():
        raise SystemExit(f"missing observation directory: {observations}")
    output.mkdir(parents=True, exist_ok=True)
    evidence_dir = output / "evidence"
    env = read_env(observations / "live-checks.env")
    target, soc = identity(observations)
    tests: dict[str, dict[str, object]] = {}

    for name, (status_key, source_name) in LIVE_TESTS.items():
        source = observations / source_name
        status = "PASS" if env.get(status_key) == "PASS" and source.is_file() else "NOT_TESTED"
        item: dict[str, object] = {"status": status, "source": "live-read-only-observation"}
        if source.is_file():
            item["evidence_file"] = f"evidence/{name}.txt"
            item["sha256"] = copy_evidence(source, evidence_dir / f"{name}.txt")
        tests[name] = item

    for name, filename in EXTERNAL_TESTS.items():
        source = external / filename if external else None
        status = "NOT_TESTED"
        if source and source.is_file() and source.read_text(errors="replace").splitlines()[:1] == ["STATUS=PASS"]:
            status = "PASS"
        item = {"status": status, "source": "operator-supplied-test-log"}
        if source and source.is_file():
            item["evidence_file"] = f"evidence/{name}.log"
            item["sha256"] = copy_evidence(source, evidence_dir / f"{name}.log")
        tests[name] = item

    all_pass = target == "friendlyarm_nanopi-r76s" and soc == "RK3576" and all(
        item.get("status") == "PASS" for item in tests.values()
    )
    payload = {
        "schema": "r76s-hardware-evidence/v1",
        "target": target,
        "soc": soc,
        "hardware_boot_tested": all_pass,
        "collection_mode": "live-read-only-observation-plus-operator-evidence",
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "tests": tests,
        "notes": [
            "Generated only from collected observations and supplied test logs.",
            "Missing external operator evidence remains NOT_TESTED.",
            "No production device operation is performed by this tool.",
        ],
    }
    (output / "HardwareEvidence.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    print(f"HARDWARE_EVIDENCE={'PASS' if all_pass else 'INCOMPLETE'}")
    print(f"HARDWARE_BOOT_TESTED={'PASS' if all_pass else 'NOT TESTED'}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--observations", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--external", type=Path)
    args = parser.parse_args()
    build(args.observations.resolve(), args.output.resolve(), args.external.resolve() if args.external else None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
