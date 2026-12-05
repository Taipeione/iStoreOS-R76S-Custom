#!/usr/bin/env python3
"""Recovery-boundary audit; no automatic hardware recovery is inferred."""
from __future__ import annotations

import argparse
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, default=Path("."))
    ap.add_argument("--output", type=Path)
    args = ap.parse_args()
    root = args.repo.resolve()
    guide = root / "docs/R76S-V2.0.0-RECOVERY-GUIDE.md"
    testplan = root / "docs/R76S-V2.0.0-TEST-PLAN.md"
    errors: list[str] = []
    checks: list[tuple[str, bool]] = []

    def check(name: str, ok: bool) -> None:
        checks.append((name, ok))
        if not ok:
            errors.append(name)

    g = guide.read_text(encoding="utf-8") if guide.is_file() else ""
    t = testplan.read_text(encoding="utf-8") if testplan.is_file() else ""
    check("recovery boundary document exists", guide.is_file())
    check("automatic rollback is not claimed", "does not provide a proven automatic rollback" in g)
    check("UART-free recovery is not overstated", "not claimed until tested" in g)
    check("production eMMC/SPI writes are prohibited", "does not authorize automatic eMMC flashing" in g and "SPI writes" in g)
    check("hardware test plan separates physical testing", "physical TF-device checks" in t and "production eMMC" in t)
    lines = [
        "# Recovery Audit",
        "",
        "- Static result: **" + ("PASS" if not errors else "BLOCKED") + "**",
        "- Automatic rollback: NOT CLAIMED",
        "- Hardware recovery test: NOT TESTED",
        "- Production device: NOT TOUCHED",
        "",
        "## Checks",
        "",
    ]
    lines += [f"- {'PASS' if ok else 'BLOCKED'}: {name}" for name, ok in checks]
    if errors:
        lines += ["", "## Blocking findings", ""] + [f"- {e}" for e in errors]
    report = "\n".join(lines) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report, encoding="utf-8")
    print(f"RECOVERY_AUDIT={'PASS' if not errors else 'BLOCKED'} checks={len(checks)}")
    for e in errors:
        print(f"BLOCKED: {e}")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
