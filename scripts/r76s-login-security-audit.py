#!/usr/bin/env python3
"""Static login-security gate; never prints or derives a password."""
from __future__ import annotations

import argparse
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, default=Path("."))
    ap.add_argument("--output", type=Path)
    args = ap.parse_args()
    root = args.repo.resolve()
    errors: list[str] = []
    checks: list[tuple[str, bool]] = []

    def check(name: str, ok: bool) -> None:
        checks.append((name, ok))
        if not ok:
            errors.append(name)

    auth = root / "files/etc/uci-defaults/99-r76s-root-auth"
    policy = root / "files/etc/init.d/r76s-root-password"
    wrapper = root / "files/etc/rc.d/S99r76s-root-password"
    workflow = root / ".github/workflows/r76s-v2.0.0.yml"
    auth_text = auth.read_text(encoding="utf-8") if auth.is_file() else ""
    policy_text = policy.read_text(encoding="utf-8") if policy.is_file() else ""
    workflow_text = workflow.read_text(encoding="utf-8") if workflow.is_file() else ""

    check("Dropbear password authentication is enabled", "PasswordAuth='1'" in auth_text)
    check("Dropbear root password authentication is enabled", "RootPasswordAuth='1'" in auth_text)
    check("root policy exists and is executable in source", policy.is_file() and bool(policy.stat().st_mode & 0o111))
    check("root policy never embeds a plaintext setter", "passwd root" not in policy_text and "password\npassword" not in policy_text)
    check("root policy never generates a random undisclosed password", "/dev/urandom" not in policy_text)
    check("boot wrapper points to the policy", wrapper.is_file() and "/etc/init.d/r76s-root-password" in wrapper.read_text())
    check("private build hash injection is declared", "R76S_ROOT_PASSWORD_HASH" in workflow_text)
    check("BuildInfo does not receive a password variable", "PASSWORD" not in workflow_text.split("BuildInfo.json", 1)[-1])

    ui = root / "feeds/luci-app-r76s-status/files"
    home = (ui / "controller/r76s_status.lua").read_text()
    view = (ui / "view/r76s_status/home.htm").read_text()
    audit = (root / "scripts/r76s_kernel_audit.py").read_text()
    check("home uses the authenticated native password page",
          'context.authuser ~= "root"' in home and 'field("/rom/etc/shadow")' in home and
          'setup=setup_state()' in home and "build_url('admin','system','admin','password')" in view and
          'type="password"' not in view and "/etc/shadow" not in view)
    check("provisioning value excluded from child process environment",
          0 <= workflow_text.find("export -n R76S_ROOT_PASSWORD_HASH") <
          workflow_text.find('BUILD_LOG="$RUNNER_TEMP/cloud-build.log"'))
    check("both extracted images checked before release",
          "--provisioned-stdin" in workflow_text and "login=check_login(root,expected)" in audit and
          "evidence[kind].get('login') != 'provisioned'" in workflow_text and
          "--local-locked" in (root/"build/v2/build-inside.sh").read_text())
    lines = [
        "# Login Security Audit",
        "",
        "- Account: `root`",
        "- Password storage: private build-time crypt hash only; plaintext is not committed or logged",
        "- First login: administrator must change the initial password immediately",
        "- Static result: **" + ("PASS" if not errors else "BLOCKED") + "**",
        "- Final image evidence is recorded per filesystem in KernelAudit.json after the build.",
        "- Hardware login and SSH tests remain NOT TESTED.",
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
    print(f"LOGIN_SECURITY_AUDIT={'PASS' if not errors else 'BLOCKED'} checks={len(checks)}")
    for e in errors:
        print(f"BLOCKED: {e}")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
