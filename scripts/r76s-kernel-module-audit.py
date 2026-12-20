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


def inspect(kernel, selected, inventory, defer_external=False):
    cfg = config(kernel/".config")
    packages = set(re.findall(r"^CONFIG_PACKAGE_(kmod-[\w-]+)=y$", selected.read_text(), re.M))
    # Kbuild records .o paths in modules.order on Linux 7.3.
    order = {re.sub(r"[.]o$", ".ko", line) for line in
             (kernel/"modules.order").read_text().splitlines()}
    builtin = set((kernel/"modules.builtin").read_text().splitlines())
    built_names = {normalize(Path(p).name) for p in builtin}
    lines = []
    for line in inventory.read_text().splitlines():
        fields = line.split("|", 4)
        if len(fields) == 4:
            fields.append("")
        if len(fields) != 5:
            raise ValueError("invalid inventory record: "+line)
        lines.append(fields)

    external_roots = set()
    for _, _, files, _, _ in lines:
        for raw in files.split():
            match = re.match(r"(.*/backports-[^/]+)/", raw)
            if match:
                external_roots.add(Path(match[1]))
    external_names = set()
    if not defer_external:
        for root in external_roots:
            external_names.update(normalize(p.name) for p in root.rglob("*.ko"))
    rows, seen, problems = [], set(), []
    package_dependencies = {}
    for package, symbols, files, autoload, depends in lines:
        if package not in packages or package in seen:
            continue
        seen.add(package)
        # OpenWrt accepts both plain and '+' dependencies, and conditional forms.
        enabled = set(re.findall(r"^CONFIG_([\w-]+)=[ym]$", selected.read_text(), re.M))
        direct = set(re.findall(r"(?:^|\s)\+?(kmod-[\w-]+)(?=\s|$)", depends))
        for condition, dep in re.findall(r"(?:^|\s)\+(\([^)]*\)|[\w-]+):(kmod-[\w-]+)(?=\s|$)", depends):
            alternatives = condition.strip("()").split("||")
            if any(c in enabled or c == "IPV6" for c in alternatives):
                direct.add(dep)
        package_dependencies[package] = direct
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
            external = bool(path and any(path.is_relative_to(root) for root in external_roots))
            if external:
                actual = raw
            if external and defer_external:
                status, reason = "DEFERRED", "backports module checked after wireless compilation"
            elif path and relative is None and not external:
                status, reason = "PACKAGE_PATH_MISMATCH", "outside kernel build directory"
            elif path and path.is_file():
                blob = path.read_bytes()
                magic = re.search(rb"vermagic=([^\x00]+)", blob)
                dep = re.search(rb"depends=([^\x00]*)", blob)
                abi = magic[1].decode(errors="replace") if magic else ""
                deps = dep[1].decode().split(",") if dep and dep[1] else []
                if blob[:5] != b"\x7fELF\x02" or blob[18:20] != b"\xb7\x00" or not abi.startswith("7.3.9 "):
                    status, reason = "MISSING", "wrong ELF architecture or ABI"
                elif not external and relative not in order and "kernel/"+relative not in order:
                    status, reason = "MISSING", "absent from modules.order"
                elif any(normalize(d) not in built_names and normalize(d) not in external_names and not any(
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
            elif package in {"kmod-lib-crc32c", "kmod-nf-log6"}:
                owner = {"kmod-lib-crc32c": "kmod-crypto-crc32c", "kmod-nf-log6": "kmod-nf-log"}[package]
                if cfg.get({"kmod-lib-crc32c": "CRC32", "kmod-nf-log6": "NF_LOG_SYSLOG"}[package]) not in ("m", "y"):
                    status, reason = "KCONFIG_CHANGED", "shared implementation is disabled"
                else:
                    status, reason = "SHARED", "implementation provided by "+owner
            elif any(v == "m" for v in settings.values()):
                status, reason = "KCONFIG_CHANGED", "module selected without a package file"
            row = dict(package=package, config=settings, original=raw, actual=actual, exists=bool(path and path.is_file()),
                       builtin=status=="BUILTIN", dependencies=deps, abi=abi, autoload=autoload,
                       status=status, reason=reason, fix="Review kernel Kconfig and package FILES" if status not in
                       ("PASS","BUILTIN") else "", repaired=status in ("PASS","BUILTIN","SHARED","DEFERRED"))
            rows.append(row)
            if not row["repaired"]:
                problems.append(row)
    for package, owner in (("kmod-lib-crc32c", "kmod-crypto-crc32c"), ("kmod-nf-log6", "kmod-nf-log")):
        if package in packages and not any(r["package"] == owner and r["status"] in ("PASS", "BUILTIN") for r in rows):
            rows.append(dict(package=package, status="DEPENDENCY_MISSING", repaired=False,
                             reason="shared implementation package missing: "+owner))
    # A module can exist in the build and still fail APK dependency checks.
    owners = {}
    for row in rows:
        if row["status"] in ("PASS", "DEFERRED"):
            name = normalize(Path(row.get("original") or "").name)
            owners.setdefault(name, set()).add(row["package"])
    def reachable(package):
        visited, pending = set(), [package]
        while pending:
            current = pending.pop()
            if current in visited:
                continue
            visited.add(current)
            pending.extend(package_dependencies.get(current, set()) - visited)
        return visited
    for row in rows:
        if row["status"] != "PASS":
            continue
        available = reachable(row["package"])
        missing = [dep for dep in row.get("dependencies", [])
                   if normalize(dep) not in built_names and
                   not (owners.get(normalize(dep), set()) & available)]
        if missing:
            row.update(status="DEPENDENCY_MISSING", repaired=False,
                       reason="no package dependency for "+", ".join(missing),
                       fix="Add dependency on the package providing the module")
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
    p.add_argument("--defer-external", action="store_true")
    args = p.parse_args()
    report = inspect(args.kernel.resolve(), args.config, args.inventory, args.defer_external)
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
