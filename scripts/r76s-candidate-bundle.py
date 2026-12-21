#!/usr/bin/env python3
"""Assemble a fail-closed candidate bundle from an existing cloud run."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path


VERSION = "R76S-V2.0.0"


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def fail(message: str) -> None:
    raise SystemExit(f"CANDIDATE_BUNDLE=FAIL {message}")


def files_named(root: Path, name: str) -> list[Path]:
    return sorted(p for p in root.rglob(name) if p.is_file())


def find_cloud_release(root: Path) -> Path:
    for info_path in files_named(root, "BuildInfo.json"):
        try:
            info = json.loads(info_path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if (
            info.get("version") == VERSION
            and info.get("artifact_kind") is None
            and info.get("target") == "rockchip/armv8"
            and info.get("device") == "friendlyarm_nanopi-r76s"
            and any(p.name.endswith((".img", ".img.gz", ".img.xz", ".img.zst")) for p in info_path.parent.iterdir())
        ):
            return info_path.parent
    fail("cloud build release directory not found")


def copy_unique(root: Path, output: Path, names: tuple[str, ...]) -> None:
    copied: set[str] = set()
    for name in names:
        for source in files_named(root, name):
            if name in copied:
                break
            destination = output / name
            shutil.copy2(source, destination)
            copied.add(name)
            break


def write_sums(output: Path) -> None:
    lines = []
    for path in sorted(output.iterdir()):
        if path.is_file() and path.name != "SHA256SUMS":
            lines.append(f"{digest(path)}  {path.name}")
    if not lines:
        fail("candidate bundle is empty")
    (output / "SHA256SUMS").write_text("\n".join(lines) + "\n")


def verify_sums(output: Path) -> None:
    for raw in (output / "SHA256SUMS").read_text().splitlines():
        expected, name = raw.split("  ", 1)
        path = (output / name).resolve()
        if output.resolve() not in path.parents or not path.is_file():
            fail(f"SHA256SUMS references invalid file: {name}")
        actual = digest(path)
        if actual != expected:
            fail(f"SHA256 mismatch: {name}")


def verify_scheduled_reboot_manifest(output: Path) -> None:
    manifests = sorted(output.glob("*.manifest"))
    if not manifests:
        fail("firmware manifest missing; cannot verify scheduled reboot integration")
    package = "luci-app-r76s-scheduled-reboot"
    if not any(
        any(line.split(" - ", 1)[0].strip() == package for line in path.read_text(errors="replace").splitlines())
        for path in manifests
    ):
        fail(f"firmware manifest does not contain {package}")


def assemble(
    artifacts: Path,
    output: Path,
    source_run: str,
    source_run_number: str,
    repo: Path | None = None,
) -> None:
    release = find_cloud_release(artifacts)
    verify_sums(release)
    output.mkdir(parents=True)
    for source in release.iterdir():
        if source.is_file():
            shutil.copy2(source, output / source.name)

    # Preserve the cloud checksums separately before creating the candidate
    # bundle checksum over the complete delivered directory.
    original_sums = output / "SHA256SUMS"
    if original_sums.exists():
        original_sums.rename(output / "Build-SHA256SUMS")

    copy_unique(
        artifacts,
        output,
        (
            "EMMC-INSTALL-AUDIT.md",
            "R76S-V2.0.0-RKDEV.zip",
            "R76S-V2.0.0-RKDEV.zip.sha256",
            "RKDEV-SHA256SUMS",
            "firmware-audit.md",
            "rule-audit.md",
            "domain-rule-audit.md",
            "source-validation.md",
            "scheduled-reboot-tests.txt",
            "CONFIGURATION-MIGRATION-AUDIT.md",
            "OTA-COMPATIBILITY-AUDIT.md",
            "RECOVERY-AUDIT.md",
            "LOGIN-SECURITY-AUDIT.md",
            "V1.4.6-FEATURE-PRESERVATION.md",
        ),
    )
    if repo is not None:
        archive = output / f"{VERSION}-RKDEV.zip"
        sidecar = archive.with_suffix(".zip.sha256")
        if sidecar.read_text().split()[0] != digest(archive):
            fail("RKDEV archive checksum mismatch")
        sidecar.write_text(f"{digest(archive)}  {archive.name}\n")
        shutil.copy2(output / "BuildInfo.json", output / "Build-Info.json")
        sums = output / "Build-SHA256SUMS"
        sums.write_text(sums.read_text().replace("BuildInfo.json", "Build-Info.json"))
        copy_unique(
            repo / "docs",
            output,
            (
                "R76S-V2.0.0-OTA-GUIDE.md",
                "R76S-V2.0.0-OTA-COMPATIBILITY.md",
                "R76S-V2.0.0-RECOVERY-GUIDE.md",
                "R76S-V2.0.0-RKDEV-WINDOWS-GUIDE.md",
                "R76S-V2.0.0-RKDEV-RECOVERY-GUIDE.md",
                "R76S-V2.0.0-RKDEV-HARDWARE-TESTPLAN.md",
                "R76S-V2.0.0-SCHEDULED-REBOOT.md",
                "R76S-V2.0.0-PROJECT-PROGRESS.md",
            ),
        )

    info_path = output / "BuildInfo.json"
    info = json.loads(info_path.read_text())
    info.update(
        {
            "artifact_status": "CANDIDATE_STATIC_ONLY",
            "hardware_boot_tested": "NOT TESTED",
            "release_eligible": False,
            "stable_ota_published": False,
            "source_run_id": source_run,
            "source_run_number": source_run_number,
        }
    )
    info_path.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n")

    (output / "CandidateStatus.md").write_text(
        f"""# {VERSION} Candidate Artifact

CANDIDATE_STATIC_ONLY
Source cloud run: `{source_run}` / `#{source_run_number}`
HARDWARE BOOT TESTED: NOT TESTED
RELEASE_ELIGIBLE: NO
HardwareEvidence.json: intentionally absent; no hardware result is inferred.
Formal GitHub Release: not created.
"""
    )
    write_sums(output)
    verify_sums(output)
    verify_scheduled_reboot_manifest(output)
    required = ("BuildInfo.json", "SHA256SUMS", "CandidateStatus.md", "TestPlan.md")
    for name in required:
        if not (output / name).is_file():
            fail(f"missing required candidate file: {name}")
    if not any(p.name.endswith((".img", ".img.gz", ".img.xz", ".img.zst")) for p in output.iterdir()):
        fail("candidate firmware image missing")
    print(f"CANDIDATE_BUNDLE=PASS files={len(list(output.iterdir()))} sha256s=verified")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-run", required=True)
    parser.add_argument("--source-run-number", required=True)
    parser.add_argument("--repo", type=Path)
    args = parser.parse_args(argv)
    assemble(
        args.artifacts.resolve(),
        args.output.resolve(),
        args.source_run,
        args.source_run_number,
        args.repo.resolve() if args.repo else None,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
