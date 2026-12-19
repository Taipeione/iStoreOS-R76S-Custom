"""Stage only the three pinned LuCI/QuickStart sources missing from the feeds."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


def stage(root):
    lock = Path(__file__).resolve().parents[2] / "config/r76s-v2-sources.lock.json"
    pins = json.loads(lock.read_text())["management_sources"]
    if set(pins) != {"quickstart", "luci-app-quickstart", "luci-theme-argon"}:
        raise ValueError("invalid management source inventory")
    target = root / "package/r76s-management"
    target.mkdir()
    for name, (repo, sha, subdir) in pins.items():
        if not re.fullmatch("[a-f0-9]{40}", sha) or not re.fullmatch(r"[\w-]+/[\w-]+", repo):
            raise ValueError("invalid source lock")
        with tempfile.TemporaryDirectory() as work:
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=work, text=True).strip()
            git("init", "-q")
            git("remote", "add", "origin", f"https://github.com/{repo}.git")
            if subdir != ".":
                git("sparse-checkout", "set", "--cone", subdir)
            git("fetch", "--depth=1", "--filter=blob:none", "origin", sha)
            git("checkout", "--detach", "FETCH_HEAD")
            if git("rev-parse", "HEAD") != sha:
                raise ValueError("source mismatch " + name)
            src = Path(work) / subdir
            if not (src / "Makefile").is_file():
                raise ValueError("missing Makefile for " + name)
            shutil.copytree(src, target / name, symlinks=True, ignore=shutil.ignore_patterns(".git"))
            print("MANAGEMENT_SOURCE", name, sha, flush=True)
    (root / "r76s-management.json").write_text(json.dumps(pins, sort_keys=True) + "\n")


if __name__ == "__main__":
    stage(Path(sys.argv[1]))
