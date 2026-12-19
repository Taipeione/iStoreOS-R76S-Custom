#!/usr/bin/env python3
"""Static OTA gate for same-layout V2.x upgrades and V1.4.6 blocking."""
from __future__ import annotations

import argparse
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, default=Path("."))
    ap.add_argument("--output", type=Path)
    args = ap.parse_args()
    root = args.repo.resolve()
    ota = root / "feeds/r76s-core/files/usr/libexec/r76s/r76s-ota"
    guide = root / "docs/R76S-V2.0.0-OTA-GUIDE.md"
    compat = root / "docs/R76S-V2.0.0-OTA-COMPATIBILITY.md"
    restore = root / "feeds/r76s-core/files/usr/libexec/r76s/r76s-config-restore-selective"
    errors: list[str] = []
    checks: list[tuple[str, bool]] = []

    def check(name: str, ok: bool) -> None:
        checks.append((name, ok))
        if not ok:
            errors.append(name)

    text = ota.read_text(encoding="utf-8") if ota.is_file() else ""
    guide_text = guide.read_text(encoding="utf-8") if guide.is_file() else ""
    compat_text = compat.read_text(encoding="utf-8") if compat.is_file() else ""
    restore_text = restore.read_text(encoding="utf-8") if restore.is_file() else ""
    check("V2 project and channel isolation", "R76S-stable" not in text and "R76S-openwrt-v2-stable" in text and "m.project_id=='taipeione.r76s.openwrt.v2'" in text)
    check("OTA backend exists", ota.is_file())
    check("signed metadata verification is required", "openssl pkeyutl -verify" in text)
    check("SHA256 verification is required", "sha256sum" in text and "m.sha256" in text)
    check("R76S device check is required", "friendlyarm,nanopi-r76s" in text)
    check("sysupgrade compatibility test is required", "/sbin/sysupgrade -T" in text)
    disk = (root/"feeds/luci-app-r76s-updater/files/gpt.py").read_text()
    controller = (root/"feeds/luci-app-r76s-updater/files/controller/r76s_updater.lua").read_text()
    worker = (ota.parent / "r76s-ota-check").read_text()
    check("automatic refresh only requests V2 metadata", "r76s-ota auto-check" in worker and
          all(word not in worker for word in ("r76s-ota download", "r76s-ota install", "sysupgrade")) and
          "r76s-time-synced" in worker and "r76s.main.auto_check" in worker)
    check("V2 signed cache is independent of legacy OTA",
          "ota.latest" not in text+controller and "/tmp/r76s-ota/latest.json" in controller and
          0 <= text.find("local m=manifest(slot)") < text.find("fs.rename(index..'.tmp',index)"))
    check("actual eMMC and image layout compared before sysupgrade test",
          0 <= text.find("gpt.py ota") < text.find("/sbin/sysupgrade -T") and
          all(token in disk for token in ("check_ota_image(file)", "mbr_v2(device.read(512))",
              "check_boot_identity(disk.name", "export_bootdevice", "export_partdevice rootpart 2")))
    check("startup media never inferred from MMC numbering", "/tmp/.bootdisk" not in text+controller
          and "/proc/self/mountinfo" in controller and "/device/type" in controller)
    check("launch and flash both block conflicting transactions",
          "state.phase=='launching' or state.phase=='flashing'" in text)
    result = (ota.parent / "r76s-ota-result").read_text()
    check("postboot version, disk and service checks precede completion",
          0 <= result.find("boot==source") < result.find('version~=get("target_version")') <
          result.find('kernel~=get("target_kernel")') < result.find('call("gpt.py postboot")') <
          result.find('call("r76s-service-manager restore custom")') < result.find('call("r76s-healthcheck")') <
          result.find('set("pending","0")') and 'sys.argv[1:]==["postboot"]' in disk)
    check("backup includes the committed restore transaction",
          "/etc/config/r76s_ota_state" in (root/"files/lib/upgrade/keep.d/r76s-ota").read_text()
          and "etc/config/r76s_ota_state 2>/dev/null')==snapshot" in text)
    check("signed local staging shares the online image gates",
          'post("api_upload")' in controller and "r76s-ota import " in controller and
          "local m=refresh(assert(arg[2]" in text and
          0 <= text.find("local m=manifest(slot)") < text.find("if candidate then verify_candidate(m,candidate)") <
          text.find("fs.rename(candidate,image)") and "verify_candidate(m,image)" in text)
    check("install confirmation binds version and digest under the OTA lock",
          "arg[2]==m.sha256 and arg[3]==m.version" in text and
          "digest~=latest.sha256 or version~=latest.revision" in controller)
    check("OTA image is restricted to R76S sysupgrade", "sysupgrade%.img%.gz" in text and "-TF-squashfs" not in text)
    check("V1.4.6 direct OTA is explicitly blocked", "V1.4.6" in compat_text and "direct" in compat_text and "not" in compat_text.lower())
    check("same-layout V2 OTA route is documented", "same verified eMMC partition layout" in compat_text)
    check("selective restore is available", restore.is_file() and "allowlist" in restore_text.lower())
    check("force bypass is absent", "FORCE" not in text.upper() and "--force" not in text)
    check("hardware status is not overstated", "NOT TESTED" in compat_text and "NOT TESTED" in guide_text)
    lines = [
        "# OTA Compatibility Audit",
        "",
        "- Static result: **" + ("PASS" if not errors else "BLOCKED") + "**",
        "- V1.4.6 -> V2.0.0 direct OTA: **BLOCKED**",
        "- V2.x same-layout OTA: static gates present; runtime/hardware **NOT TESTED**",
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
    print(f"OTA_COMPATIBILITY_AUDIT={'PASS' if not errors else 'BLOCKED'} checks={len(checks)}")
    for e in errors:
        print(f"BLOCKED: {e}")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
