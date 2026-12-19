#!/usr/bin/env python3
"""Static audit for V1.4.6 selective configuration migration."""
from __future__ import annotations

import argparse
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, default=Path("."))
    ap.add_argument("--output", type=Path)
    args = ap.parse_args()
    root = args.repo.resolve()
    restore = root / "feeds/r76s-core/files/usr/libexec/r76s/r76s-config-restore-selective"
    migrate = root / "feeds/r76s-core/files/usr/libexec/r76s/r76s-config-migrate"
    controller = root / "feeds/luci-app-r76s-updater/files/controller/r76s_updater.lua"
    errors: list[str] = []
    checks: list[tuple[str, bool]] = []

    def check(name: str, value: bool) -> None:
        checks.append((name, value))
        if not value:
            errors.append(name)

    check("selective restore helper exists", restore.is_file() and restore.stat().st_size > 0)
    check("migration helper exists", migrate.is_file() and migrate.stat().st_size > 0)
    check("LuCI restore uses selective helper", controller.is_file() and "r76s-config-restore-selective" in controller.read_text())
    text = restore.read_text(encoding="utf-8") if restore.is_file() else ""
    migrate_text = migrate.read_text(encoding="utf-8") if migrate.is_file() else ""
    controller_text = controller.read_text(encoding="utf-8") if controller.is_file() else ""
    check("archive is constrained to etc tree", 'name.startswith("etc/")' in text and "outside etc/" in text)
    check("archive traversal is rejected", "unsafe archive path" in text and '("", ".", "..")' in text)
    check("archive links are rejected", "archive links are not accepted" in text)
    check("regular files only", "not member.isreg()" in text and ".extractall(" not in text)
    check("authenticated preview and consent", 'ctx.authuser~="root"' in controller_text and 'http.formvalue("confirm")=="1"' in controller_text and 'mode=="preview"' in controller_text)
    check("backup before changes", '"/sbin/sysupgrade","-b"' in text and "r76s-pre-restore-backup" in text)
    check("old opkg database is not copied", "etc/opkg" not in text and "/usr/lib/opkg" not in text)
    check("old kmod/module trees are not copied", "etc/modules" not in text and "/lib/modules" not in text)
    check("password files are not copied", "etc/shadow" not in text and "etc/passwd" not in text and "etc/dropbear/" not in text)
    check("init scripts and rc.d are not copied", "etc/init.d" not in text and "etc/rc.d" not in text)
    check("whole-tree sysupgrade restore is absent", "/sbin/sysupgrade -r" not in controller_text)
    check("new-system derived state is regenerated", "r76s-config-migrate" in text and "r76s-rules-merge" in migrate_text)

    lines = [
        "# Configuration Migration Audit",
        "",
        "- Source scope: V1.4.6 backup -> clean OpenWrt 25.12.6 installation",
        "- Static result: **" + ("PASS" if not errors else "BLOCKED") + "**",
        "- Runtime migration: NOT TESTED",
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
    print(f"CONFIG_MIGRATION_AUDIT={'PASS' if not errors else 'BLOCKED'} checks={len(checks)}")
    for e in errors:
        print(f"BLOCKED: {e}")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
