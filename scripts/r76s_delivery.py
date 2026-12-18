"""Review pinned Run 38 without accepting a candidate as a release."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

VERSION = "R76S-V2.0.0"
ZIP = VERSION + "-RKDEV.zip"
IMAGE = "openwrt-rockchip-armv8-friendlyarm_nanopi-r76s-squashfs-sysupgrade.img.gz"
BOUND = {
    "source_commit": "df621dc4ce38cb36276ed16d8f5644938daf84a3",
    "candidate_commit": "df621dc4ce38cb36276ed16d8f5644938daf84a3",
    "firmware_sha256": "ba50c89e6049517dca1e8eed8c910a0880a729ee97d034d4e631a70a2372683f",
    "installer_sha256": "266801862c9183b0152a332ec46e43642ac051b93edd17e858ff450e5eb56fae",
    "version": VERSION,
    "non_production": True,
}
JOBS = {"Source Validation", "OpenWrt 25.12.6 Build", "Scheduled Reboot Audit",
        "Firmware Audit", "Rule Audit", "Configuration Migration Audit", "Recovery Audit",
        "OTA Compatibility Audit", "Login Security Audit", "V1.4.6 Feature Preservation Audit",
        "eMMC Install Package Audit", "TF Boot Test Artifact"}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(path):
    with path.open("rb") as stream:
        h = hashlib.sha256()
        for block in iter(lambda: stream.read(1048576), b""):
            h.update(block)
        return h.hexdigest()


def jobs(data):
    for name in JOBS:
        require([j["conclusion"] for j in data["jobs"] if j["name"] == name] == ["success"], name)
    require(data["headSha"] == BOUND["source_commit"], "source commit")


def bind(data):
    for key, value in BOUND.items():
        require(data.get(key) == value and type(data[key]) is type(value), key)
    require(data.get("hardware_boot_tested") is True, "hardware not accepted")


def verify(root):
    files = {p.name for p in root.iterdir()}
    seen = {"SHA256SUMS"}
    for line in (root / "SHA256SUMS").read_text().splitlines():
        h, n = line.split("  ", 1)
        require(n in files and n not in seen and not (root/n).is_symlink(), n)
        require(digest(root/n) == h, n)
        seen.add(n)
    require(files == seen, "incomplete checksums")
    for name in [IMAGE, ZIP, "BuildInfo.json", "Version", "TestPlan.md", "EMMC-INSTALL-AUDIT.md",
                 "firmware-audit.md", "rule-audit.md", "scheduled-reboot-tests.txt",
                 "OTA-COMPATIBILITY-AUDIT.md", "CONFIGURATION-MIGRATION-AUDIT.md",
                 "RECOVERY-AUDIT.md", "LOGIN-SECURITY-AUDIT.md", "V1.4.6-FEATURE-PRESERVATION.md"]:
        require((root/name).stat().st_size, name)
    require(digest(root/IMAGE) == BOUND["firmware_sha256"], "firmware")
    require(json.loads((root/"BuildInfo.json").read_text())["source_commit"] == BOUND["source_commit"], "commit")


def review(root, evidence, out):
    verify(root)
    require(digest(root/ZIP) == BOUND["installer_sha256"], "installer")
    proof = evidence/"HardwareEvidence.json"
    subprocess.run(["openssl", "dgst", "-sha256", "-verify", os.environ["REVIEW_KEY"],
                    "-signature", str(evidence/"HardwareEvidence.sig"), str(proof)], check=True)
    data = json.loads(proof.read_text())
    bind(data)
    import runpy
    gate = runpy.run_path(str(Path(__file__).with_name("r76s-release-gate.py")))
    gate["verify_hardware_evidence"](proof, evidence)
    require(len({v["sha256"] for v in data["tests"].values()}) == len(data["tests"]), "reused records")
    out.mkdir()
    for name in [IMAGE, "Version", "TestPlan.md", "firmware-audit.md", "rule-audit.md",
                 "domain-rule-audit.md", "scheduled-reboot-tests.txt", "V1.4.6-FEATURE-PRESERVATION.md"]:
        shutil.copy2(root/name, out)
    for p in root.glob("*-AUDIT.md"):
        if p.name != "EMMC-INSTALL-AUDIT.md":
            shutil.copy2(p, out)
    info = json.loads((root/"BuildInfo.json").read_text())
    boot = "PASS" if data["hardware_boot_tested"] else "NOT TESTED"
    report = f"# {VERSION}\nHARDWARE BOOT TESTED: {boot}\nRELEASE_ELIGIBLE: YES\nEvidence SHA256 {digest(proof)}\n"
    report += "".join(f"- {n} {v['status']} {v['sha256']}\n" for n,v in data["tests"].items())
    (out/"EMMC-INSTALL-AUDIT.md").write_text(report)
    (out/"ReleaseReport.md").write_text(report)
    # Keep all original static records separate. Only signed, reviewed guides replace candidate instructions.
    for name in ("Windows.md", "Recovery.md", "OTA.md"):
        require(digest(evidence/name) == data["guides"][name] and (evidence/name).stat().st_size, name)
        shutil.copy2(evidence/name, out)
    with zipfile.ZipFile(root/ZIP) as src, zipfile.ZipFile(out/ZIP,"w",zipfile.ZIP_DEFLATED) as dst:
        manifest = json.loads(src.read("manifest.json"))
        meta = json.loads(src.read("BuildInfo.json"))
        manifest.pop("blocking_conditions")
        manifest["files"] = {}
        hashes = {}
        def put(name, content):
            entry = zipfile.ZipInfo(name)
            entry.compress_type = zipfile.ZIP_DEFLATED
            dst.writestr(entry, content)
            hashes[name] = hashlib.sha256(content).hexdigest()
            manifest["files"][name] = {"bytes":len(content), "sha256":hashes[name]}
        manifest["partitions"]["rootfs"]["source"] = BOUND["firmware_sha256"]
        for name in src.namelist():
            if name not in ("manifest.json","BuildInfo.json","SHA256SUMS") and not name.endswith(".md"):
                put(name, src.read(name))
        for name in ("Windows.md","Recovery.md"):
            put(name,(out/name).read_bytes())
        for obj in (meta,manifest):
            obj.update(status="VERIFIED", hardware_boot_tested=boot, tested_zip_sha256=BOUND["installer_sha256"])
        meta["artifact_kind"] = VERSION + "-RKDEV"
        put("BuildInfo.json",json.dumps(meta).encode())
        put("manifest.json",json.dumps(manifest).encode())
        dst.writestr(zipfile.ZipInfo("SHA256SUMS"),"".join(f"{h}  {n}\n" for n,h in hashes.items()))
    with zipfile.ZipFile(root/ZIP) as src, zipfile.ZipFile(out/ZIP) as dst:
        for n in src.namelist():
            if not n.endswith((".md",".json")) and n != "SHA256SUMS":
                require(src.read(n) == dst.read(n), n)
    info.update(artifact_status="VERIFIED",hardware_boot_tested=boot,release_eligible=True,
                tested_zip_sha256=BOUND["installer_sha256"], installer_sha256=digest(out/ZIP))
    (out/"BuildInfo.json").write_text(json.dumps(info,indent=2))
    sums = "".join(f"{digest(p)}  {p.name}\n" for p in sorted(out.iterdir()))
    (out/"SHA256SUMS").write_text(sums)
    verify(out)
    subprocess.run([sys.executable,"scripts/r76s-release-gate.py","--release",out,
                    "--hardware-evidence",proof,"--candidate",out/ZIP,
                    "--emmc-audit",out/"EMMC-INSTALL-AUDIT.md"],check=True)


if __name__ == "__main__":
    jobs(json.loads(Path("jobs.json").read_text()))
    root = Path("input")
    verify(root)
    require(digest(root/ZIP) == BOUND["installer_sha256"], "installer mismatch")
    if sys.argv[1] == "review":
        review(root,Path("proof"),Path("verified"))
    elif sys.argv[1] == "dry":
        require(not (root/"HardwareEvidence.json").exists(), "unexpected evidence")
        print("DRY RUN ONLY",BOUND,"NOT TESTED")
    else:
        raise SystemExit(2)
