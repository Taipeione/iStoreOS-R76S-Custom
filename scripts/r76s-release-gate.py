#!/usr/bin/env python3
"""Fail-closed release gate for the R76S eMMC installer.

This gate is deliberately stricter than the ordinary firmware audit.  A
successful CI audit job is not hardware evidence, and a static candidate is
not a releasable installer.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path


REQUIRED_HARDWARE_TESTS = (
    "gpt_partition_contract",
    "kernel_rootfs_contract",
    "rkdevtool_download",
    "emmc_boot",
    "root_partuuid_storage",
    "dual_2p5g",
    "reboot",
    "powerloss_recovery",
    "ota_boundary",
)


class GateFailure(Exception):
    pass


def fail(message: str) -> None:
    raise GateFailure(f"RELEASE_GATE=FAIL {message}")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_sha256sums(release: Path) -> None:
    sums = release / "SHA256SUMS"
    if not sums.is_file() or not sums.read_text().strip():
        fail("missing or empty SHA256SUMS")
    entries = 0
    for line_number, raw in enumerate(sums.read_text().splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        match = re.fullmatch(r"([0-9a-fA-F]{64})  (.+)", line)
        if not match:
            fail(f"invalid SHA256SUMS line {line_number}")
        expected, name = match.groups()
        if Path(name).is_absolute() or ".." in Path(name).parts:
            fail("checksum path must be relative")
        candidate = (release / name).resolve()
        if release.resolve() not in candidate.parents:
            fail(f"SHA256SUMS path escapes release directory: {name}")
        if not candidate.is_file():
            fail(f"SHA256SUMS references missing file: {name}")
        actual = sha256(candidate)
        if actual.lower() != expected.lower():
            fail(f"SHA256 mismatch for {name}: expected={expected} actual={actual}")
        entries += 1
    if entries == 0:
        fail("SHA256SUMS has no entries")


def load_json(path: Path, label: str) -> dict:
    if not path.is_file() or not path.read_text().strip():
        fail(f"missing {label}: {path}")
    try:
        value = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        fail(f"invalid {label}: {exc}")
    if not isinstance(value, dict):
        fail(f"{label} must be a JSON object")
    return value


def verify_build_info(release: Path) -> None:
    info = load_json(release / "BuildInfo.json", "BuildInfo.json")
    expected = {
        "version": "R76S-V2.0.0",
        "target": "rockchip/armv8",
        "device": "friendlyarm_nanopi-r76s",
        "openwrt_version": "25.12.6",
    }
    for key, value in expected.items():
        if info.get(key) != value:
            fail(f"BuildInfo {key}={info.get(key)!r}, expected {value!r}")
    if info.get("artifact_status") == "CANDIDATE_STATIC_ONLY" or info.get("release_eligible") is False:
        fail("static BuildInfo is not releasable")
    if info.get("hardware_boot_tested") not in ("NOT TESTED", "PASS"):
        fail("BuildInfo hardware_boot_tested has an invalid value")


def verify_emmc_audit(path: Path) -> None:
    if not path.is_file():
        fail(f"missing eMMC install audit: {path}")
    text = path.read_text(errors="replace")
    if re.search(r"(?i)PASS_STATIC_ONLY|RELEASE_ELIGIBLE:\s*[*]*NO|NOT TESTED", text):
        fail("conflicting or static audit")
    if "CANDIDATE_STATIC_ONLY" in text:
        fail("RKDevTool package is CANDIDATE_STATIC_ONLY")
    if re.search(r"(?im)^.*\bBLOCKED\b.*$", text):
        fail("eMMC install audit contains BLOCKED")
    if not re.search(r"(?im)^.*RELEASE_ELIGIBLE:\s*(?:\*\*)?YES(?:\*\*)?\s*$", text):
        fail("eMMC install audit does not declare RELEASE_ELIGIBLE: YES")
    if not re.search(r"(?im)^.*HARDWARE BOOT TESTED:\s*(?:\*\*)?PASS(?:\*\*)?\s*$", text):
        fail("eMMC install audit does not declare HARDWARE BOOT TESTED: PASS")


def verify_hardware_evidence(path: Path, root: Path) -> None:
    evidence = load_json(path, "HardwareEvidence.json")
    if evidence.get("schema") != "r76s-hardware-evidence/v1":
        fail("unsupported HardwareEvidence schema")
    if evidence.get("target") != "friendlyarm_nanopi-r76s" or evidence.get("soc") != "RK3576":
        fail("HardwareEvidence target is not NanoPi R76S/RK3576")
    if evidence.get("hardware_boot_tested") is not True:
        fail("HardwareEvidence hardware_boot_tested is not true")
    tests = evidence.get("tests")
    if not isinstance(tests, dict):
        fail("HardwareEvidence tests is not an object")
    root = root.resolve()
    for name in REQUIRED_HARDWARE_TESTS:
        item = tests.get(name)
        if not isinstance(item, dict) or item.get("status") != "PASS":
            fail(f"hardware test is not PASS: {name}")
        relative = item.get("evidence_file")
        expected = item.get("sha256")
        if not isinstance(relative, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", str(expected)):
            fail(f"hardware evidence hash missing: {name}")
        evidence_file = (root / relative).resolve()
        if root not in evidence_file.parents or not evidence_file.is_file():
            fail(f"hardware evidence file missing or outside artifact: {name}")
        if not evidence_file.stat().st_size or Path(relative).is_absolute():
            fail(f"empty or absolute evidence: {name}")
        actual = sha256(evidence_file)
        if actual.lower() != expected.lower():
            fail(f"hardware evidence SHA256 mismatch: {name}")


def verify_candidate_marker(candidate: Path | None) -> None:
    if candidate is None:
        fail("missing installer")
    if not candidate.is_file():
        fail(f"candidate package path does not exist: {candidate}")
    try:
        with zipfile.ZipFile(candidate) as archive:
            names = archive.namelist()
            if not {"BuildInfo.json", "manifest.json", "SHA256SUMS", "boot.img", "rootfs.img"}.issubset(names) or archive.testzip():
                fail("incomplete installer")
            text = "\n".join(
                archive.read(name).decode("utf-8", errors="replace")
                for name in names
                if not name.endswith("/") and (
                    name.endswith(".json") or name.endswith(".md") or name.endswith(".txt")
                )
            )
    except (zipfile.BadZipFile, OSError) as exc:
        fail(f"invalid RKDevTool candidate ZIP: {exc}")
    if "CANDIDATE_STATIC_ONLY" in text or "RELEASE_ELIGIBLE: NO" in text:
        fail("candidate installer cannot be released")


def run(args: argparse.Namespace) -> None:
    release = args.release.resolve()
    if not release.is_dir():
        fail(f"release directory does not exist: {release}")
    verify_sha256sums(release)
    verify_build_info(release)
    verify_emmc_audit(args.emmc_audit.resolve())
    verify_hardware_evidence(args.hardware_evidence.resolve(), args.hardware_evidence.resolve().parent)
    verify_candidate_marker(args.candidate.resolve() if args.candidate else None)
    print("RELEASE_GATE=PASS R76S-V2.0.0 hardware and installer evidence verified")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--emmc-audit", type=Path, required=True)
    parser.add_argument("--hardware-evidence", type=Path, required=True)
    parser.add_argument("--candidate", type=Path)
    args = parser.parse_args(argv)
    try:
        run(args)
    except GateFailure as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
