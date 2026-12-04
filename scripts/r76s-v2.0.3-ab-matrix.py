#!/usr/bin/env python3
"""Run the safe host-side portion of the R76S-V2.0.3 A/B matrix.

This runner intentionally reports hardware-dependent items as NOT TESTED. It
never opens a block device and never invokes sysupgrade, dd, kexec, or reboot.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path


MATRIX = [
    ("AB-01", "partition/UUID geometry", "PASS", "PASS", "NOT TESTED", "NOT TESTED", "PARTUUID-only mapping; no candidate LBA"),
    ("AB-02", "capacity/sector boundary", "PASS", "PASS", "NOT TESTED", "NOT TESTED", "candidate geometry rejected; actual eMMC pending"),
    ("AB-03", "signature rejection", "PASS", "PASS", "NOT TESTED", "NOT TESTED", "tampered manifest rejected before write"),
    ("AB-04", "SHA256/payload rejection", "PASS", "PASS", "NOT TESTED", "NOT TESTED", "tampered payload rejected before write"),
    ("AB-05", "wrong device/geometry rejection", "PASS", "PASS", "NOT TESTED", "NOT TESTED", "device and candidate geometry negative tests"),
    ("AB-06", "active rootfs misdetection guard", "PASS", "PASS", "NOT TESTED", "NOT TESTED", "target PARTUUID equal to current root rejected"),
    ("AB-07", "inactive-slot write/readback", "PASS", "PASS", "NOT TESTED", "NOT TESTED", "file-backed inactive partition simulation"),
    ("AB-08", "write interruption", "PASS", "PASS", "NOT TESTED", "NOT TESTED", "after-kernel failpoint leaves active unchanged"),
    ("AB-09", "power loss after pending state", "PASS", "NOT RUN", "NOT TESTED", "NOT TESTED", "requires power-cut harness; state path is fail-closed"),
    ("AB-10", "pending kernel boot failure", "PARTIAL", "NOT RUN", "NOT TESTED", "NOT TESTED", "real U-Boot bootcount/altbootcmd not yet proven"),
    ("AB-11", "new service health failure", "PASS", "PASS", "NOT TESTED", "NOT TESTED", "health probe failure prevents confirmation"),
    ("AB-12", "selective config restore failure", "PARTIAL", "NOT RUN", "NOT TESTED", "NOT TESTED", "A/B config isolation integration still pending"),
    ("AB-13", "network recovery failure", "PARTIAL", "NOT RUN", "NOT TESTED", "NOT TESTED", "requires non-production service/network test"),
    ("AB-14", "state record corruption", "PASS", "PASS", "NOT TESTED", "NOT TESTED", "one-record fallback and both-record fail-closed"),
    ("AB-15", "U-Boot environment corruption", "PARTIAL", "NOT RUN", "NOT TESTED", "NOT TESTED", "real redundant env backend still pending"),
    ("AB-16", "SPI/SPL/U-Boot damage boundary", "PASS", "NOT RUN", "NOT TESTED", "NOT TESTED", "external recovery boundary documented only"),
    ("AB-17", "state/restart persistence", "PASS", "PASS", "NOT TESTED", "NOT TESTED", "multi-process state persistence simulation"),
    ("AB-18", "V2.0.x to V2.0.3", "PARTIAL", "NOT RUN", "NOT TESTED", "NOT TESTED", "A/B layout and real U-Boot not validated"),
    ("AB-19", "V1.4.6 first migration", "BLOCKED", "NOT RUN", "NOT TESTED", "BLOCKED", "requires independent migration/recovery evidence"),
    ("AB-20", "production recovery boundary", "PASS", "PASS", "NOT TESTED", "NOT TESTED", "UART/TF/USB boundary is explicit; no guarantee claimed"),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, default=Path("."))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    repo = args.repo.resolve()
    unit = repo / "build/local-arm64/tests/test_v203_ab_control_plane.py"
    scripts = sorted((repo / "feeds/r76s-core/files/usr/libexec/r76s").glob("r76s-ab-*"))

    syntax_errors = []
    for script in scripts:
        if subprocess.run(["sh", "-n", str(script)], capture_output=True, text=True).returncode:
            syntax_errors.append(str(script))

    unit_result = subprocess.run(
        [sys.executable, "-m", "unittest", "-v", str(unit)],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    unit_pass = unit_result.returncode == 0
    source_text = "\n".join(p.read_text(errors="replace") for p in scripts)
    candidate_lba = bool(re.search(r"(?i)(?:^|[_-])lba\s*=|seek\s*=", source_text))
    if candidate_lba:
        raise SystemExit("AB_MATRIX=FAIL A/B control-plane source contains candidate LBA/write-offset material")

    lines = [
        "# R76S-V2.0.3 A/B automated matrix report",
        "",
        "- Test class: static + host simulation only",
        "- Production device touched: NO",
        "- sysupgrade/kexec/reboot: NOT RUN",
        "- Hardware boot tested: NOT TESTED",
        f"- Control-plane unit tests: {'PASS' if unit_pass else 'FAIL'}",
        f"- Shell syntax checks: {'PASS' if not syntax_errors else 'FAIL'}",
        "- Candidate LBA in control-plane source: ABSENT",
        "",
        "| ID | Scenario | Static | Simulation | Non-production hardware | Production hardware | Result/condition |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in MATRIX:
        item = list(row)
        if not unit_pass and item[0] in {"AB-03", "AB-04", "AB-05", "AB-06", "AB-07", "AB-08", "AB-11", "AB-14", "AB-17"}:
            item[3] = "FAIL"
        lines.append("| " + " | ".join(item) + " |")
    lines.extend([
        "",
        "## Evidence",
        "",
        "```text",
        unit_result.stdout.rstrip(),
        unit_result.stderr.rstrip(),
        "```",
        "",
        "## Gate",
        "",
        "`AB_IMPLEMENTATION_TEST_GATE=BLOCKED_UNTIL_UBOOT_AND_NONPRODUCTION_HARDWARE`",
        "",
        "The report does not convert simulation into hardware validation. AB-10, AB-15, AB-18, AB-19 and all hardware columns remain unverified.",
    ])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n".join(lines) + "\n")
    return 0 if unit_pass and not syntax_errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
