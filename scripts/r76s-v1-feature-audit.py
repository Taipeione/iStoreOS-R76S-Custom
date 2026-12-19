#!/usr/bin/env python3
"""Static V1.4.6 -> V2.0.0 preservation gate.

This gate intentionally proves only repository/configuration coverage. It does
not claim that a package builds, that a LuCI page works, or that hardware has
booted. Those require later build and hardware evidence.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


def selected_config(path: Path) -> set[str]:
    values: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"CONFIG_PACKAGE_(.+)=y$", line.strip())
        if m:
            values.add(m.group(1))
    return values


def require(condition: bool, message: str, failures: list[str]) -> None:
    if not condition:
        failures.append(message)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, default=Path("."))
    ap.add_argument("--output", type=Path)
    args = ap.parse_args()
    repo = args.repo.resolve()
    baseline = json.loads((repo / "config/v1.4.6-feature-baseline.json").read_text())
    selected = selected_config(repo / "config/R76S-V2.config")
    failures: list[str] = []
    rows: list[tuple[str, str, str]] = []

    replacements = baseline["allowed_replacements"].copy()
    replacements.update({"nftables": {"replacement":"nftables-json"},
                         "wget": {"replacement":"wget-ssl"}})
    replacements["opkg"] = {"replacement":"apk-mbedtls"}
    for package in baseline["direct_packages"]:
        if package in selected:
            status, evidence = "PRESERVED", "selected in config/R76S-V2.config"
        elif package in replacements:
            replacement = replacements[package]["replacement"]
            status, evidence = "COMPATIBLE_REPLACEMENT", replacement
            if replacement not in selected:
                failures.append(f"{package}: replacement {replacement} is not selected")
        else:
            status, evidence = "BLOCKED", "not selected and no approved replacement"
            failures.append(f"missing V1.4.6 package without replacement: {package}")
        rows.append((package, status, evidence))

    feeds = (repo / "config/feeds-v2.conf").read_text(encoding="utf-8")
    require("src-git store " in feeds, "iStore store feed is absent", failures)
    require("src-git third_party " in feeds, "iStore third_party feed is absent", failures)

    source_markers = {
        "selective config migration": repo / "feeds/r76s-core/files/usr/libexec/r76s/r76s-config-migrate",
        "signed OTA verifier": repo / "feeds/r76s-core/files/usr/libexec/r76s/r76s-ota",
        "OTA state restore": repo / "files/etc/init.d/r76s-ota-restore",
        "service lifecycle manager": repo / "feeds/r76s-core/files/usr/libexec/r76s/r76s-service-manager",
        "PassWall/PassWall2 state": repo / "files/usr/libexec/r76s/r76s-ota-preserve-state",
        "R76S updater LuCI controller": repo / "feeds/luci-app-r76s-updater/files/controller/r76s_updater.lua",
    }
    for label, path in source_markers.items():
        require(path.is_file() and path.stat().st_size > 0, f"{label} source is absent", failures)

    rules = baseline["rules"]
    app_manifest = repo / "config/rules/r76s-rules.json"
    require(app_manifest.is_file(), "legacy rule manifest is absent", failures)
    if app_manifest.is_file():
        rule_doc = json.loads(app_manifest.read_text(encoding="utf-8"))
        require(len(rule_doc.get("rules", [])) == rules["legacy_manifest_count"],
                f"legacy rule manifest count is not {rules['legacy_manifest_count']}", failures)

    lines = [
        "# V1.4.6 Feature Preservation Audit",
        "",
        f"- Baseline: `{baseline['release']}` / `{baseline['commit']}`",
        f"- Target: `R76S-V2.0.0` / `{baseline['device']}`",
        "- Scope: static source/configuration audit only",
        "- Hardware boot: NOT TESTED",
        "",
        "## Package mapping",
        "",
        "| V1.4.6 package | Status | Evidence |",
        "|---|---|---|",
    ]
    lines.extend(f"| `{p}` | **{s}** | {e} |" for p, s, e in rows)
    lines += [
        "",
        "## Rule and behavior baseline",
        "",
        f"- Legacy V1 rule manifest: **{rules['legacy_manifest_count']}** entries (actual tag evidence)",
        f"- Application groups: **{rules['application_groups']}**",
        f"- AppleEcosystem: **{rules['apple_domains']}** domains",
        f"- User domains: **{rules['user_domains']}**",
        f"- Total domain baseline: **{rules['total_domains']}**",
        f"- Duplicate warnings retained: **{rules['duplicate_warnings']}**",
        "- Hardware and service runtime behavior remain subject to build/runtime tests.",
        "",
        f"## Result: {'PASS' if not failures else 'BLOCKED'}",
        "",
    ]
    if failures:
        lines.extend(f"- BLOCKED: {item}" for item in failures)
    else:
        lines.append("- All V1.4.6 package selections have a direct selection or an explicitly approved APK-era replacement.")
    report = "\n".join(lines) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report, encoding="utf-8")
    print(f"V1_FEATURE_AUDIT={'PASS' if not failures else 'BLOCKED'} baseline_packages={len(baseline['direct_packages'])} selected_packages={len(selected)}")
    if failures:
        for item in failures:
            print(f"BLOCKED: {item}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
