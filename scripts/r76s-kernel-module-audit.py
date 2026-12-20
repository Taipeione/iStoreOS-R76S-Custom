#!/usr/bin/env python3
"""Audit expanded OpenWrt kmod recipes against the completed kernel build."""
import argparse
import json
from pathlib import Path
import re
import sys


def normalize(name):
    return name.removesuffix(".ko").replace("-", "_")


def config(path):
    values = {}
    for line in path.read_text().splitlines():
        m = re.fullmatch(r"CONFIG_(\w+)=(.*)", line)
        n = re.fullmatch(r"# CONFIG_(\w+) is not set", line)
        if m:
            values[m[1]] = m[2]
        elif n:
            values[n[1]] = "n"
    return values


def inspect(kernel, selected, inventory):
    cfg = config(kernel/".config")
    packages = set(re.findall(r"^CONFIG_PACKAGE_(kmod-[\w-]+)=y$", selected.read_text(), re.M))
    # Kbuild records .o paths in modules.order on Linux 7.3.
    order = {re.sub(r"[.]o$", ".ko", line) for line in
             (kernel/"modules.order").read_text().splitlines()}
    builtin = set((kernel/"modules.builtin").read_text().splitlines())
    built_names = {normalize(Path(p).name) for p in builtin}
    rows, seen, problems = [], set(), []
    for line in inventory.read_text().splitlines():
        package, symbols, files, autoload = line.split("|", 3)
        if package not in packages or package in seen:
            continue
        seen.add(package)
        settings = {}
        for symbol in symbols.split():
            key = symbol.split("=")[0]
            if key.startswith("CONFIG_"):
                settings[key] = cfg.get(key[7:], "n")
        for raw in files.split() or [""]:
            path = Path(raw) if raw else None
            relative = None
            if path:
                try:
                    relative = path.relative_to(kernel).as_posix()
                except ValueError:
                    pass
            status, reason, deps, abi = "PASS", "", [], ""
            actual = relative
            if path and relative is None:
                status, reason = "PACKAGE_PATH_MISMATCH", "outside kernel build directory"
            elif path and path.is_file():
                blob = path.read_bytes()
                magic = re.search(rb"vermagic=([^\x00]+)", blob)
                dep = re.search(rb"depends=([^\x00]*)", blob)
                abi = magic[1].decode(errors="replace") if magic else ""
                deps = dep[1].decode().split(",") if dep and dep[1] else []
                if blob[:5] != b"\x7fELF\x02" or blob[18:20] != b"\xb7\x00" or not abi.startswith("7.3.9 "):
                    status, reason = "MISSING", "wrong ELF architecture or ABI"
                elif relative not in order and "kernel/"+relative not in order:
                    status, reason = "MISSING", "absent from modules.order"
                elif any(normalize(d) not in built_names and not any(
                        normalize(Path(o).name)==normalize(d) for o in order) for d in deps):
                    status, reason = "DEPENDENCY_MISSING", "dependency absent from module inventory"
            elif path:
                name = normalize(path.name)
                found = [p for p in order if normalize(Path(p).name)==name]
                if name in built_names:
                    status, reason = "BUILTIN", "listed in modules.builtin"
                elif found:
                    status, reason, actual = "MOVED", "recipe path differs from modules.order", sorted(found)[0]
                else:
                    status, reason = "MISSING", "no matching module in kernel build"
            elif any(v == "m" for v in settings.values()):
                status, reason = "KCONFIG_CHANGED", "module selected without a package file"
            row = dict(package=package, config=settings, original=raw, actual=actual, exists=bool(path and path.is_file()),
                       builtin=status=="BUILTIN", dependencies=deps, abi=abi, autoload=autoload,
                       status=status, reason=reason, fix="Review kernel Kconfig and package FILES" if status not in
                       ("PASS","BUILTIN") else "", repaired=status in ("PASS","BUILTIN"))
            rows.append(row)
            if not row["repaired"]:
                problems.append(row)
    required = {"kmod-nf-ipt": ("IP_NF_IPTABLES_LEGACY", "ip_tables"),
                "kmod-nf-ipt6": ("IP6_NF_IPTABLES_LEGACY", "ip6_tables")}
    for package, (symbol, module) in required.items():
        if package not in packages:
            continue
        matches = [r for r in rows if r["package"] == package and
                   normalize(Path(r.get("original") or "").name) == module]
        if cfg.get(symbol) not in ("m", "y") or not matches:
            rows.append(dict(package=package, status="KCONFIG_CHANGED", repaired=False,
                             config={symbol: cfg.get(symbol, "n")}, original=module+".ko",
                             reason="legacy tables required by selected package",
                             fix="Enable legacy xtables and check package mapping"))
    missing = sorted(packages-seen)
    for package in missing:
        if package == "kmod-gpio-button-hotplug":
            module = kernel.parent / "gpio-button-hotplug/gpio-button-hotplug.ko"
            blob = module.read_bytes() if module.is_file() else b""
            valid = blob[:5] == b"\x7fELF\x02" and blob[18:20] == b"\xb7\x00" and b"vermagic=7.3.9 " in blob
            rows.append(dict(package=package, original=str(module), actual=str(module), exists=bool(blob),
                             status="PASS" if valid else "MISSING", repaired=valid,
                             reason="external GPIO module checked separately", config={},
                             builtin=False, dependencies=[], abi="7.3.9" if valid else ""))
            if not valid:
                problems.append(rows[-1])
            continue
        rows.append(dict(package=package, status="MISSING", reason="no expanded kernel recipe",
                         repaired=False, fix="Inspect external kernel package recipe"))
    return dict(kernel="7.3.9", packages=len(packages), rows=rows,
                failures=sum(not r["repaired"] for r in rows))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("kernel", type=Path)
    p.add_argument("config", type=Path)
    p.add_argument("inventory", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    report = inspect(args.kernel.resolve(), args.config, args.inventory)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output/"KernelModuleAudit.json").write_text(json.dumps(report, indent=2)+"\n")
    lines = ["# Kernel module audit", "", "|Package|Config|Requested|Actual|Status|Reason|",
             "|---|---|---|---|---|---|"]
    for r in report["rows"]:
        lines.append("|"+"|".join(str(r.get(k,"")).replace("|","/") for k in
                                 ("package","config","original","actual","status","reason"))+"|")
    (args.output/"KernelModuleAudit.md").write_text("\n".join(lines)+"\n")
    (args.output/"KernelCompatibilityReport.md").write_text(
        "# Linux 7.3.9 compatibility\n\n"+f"Selected packages: {report['packages']}\n\n"+
        f"Unresolved entries: {report['failures']}\n\nSee KernelModuleAudit.json for dependencies and ABI.\n")
    print("KERNEL_MODULE_AUDIT", report["packages"], "failures", report["failures"])
    for row in report["rows"]:
        if not row["repaired"]:
            print(row["package"], row["status"], row.get("original",""), row["reason"])
    return bool(report["failures"])


if __name__ == "__main__":
    sys.exit(main())
