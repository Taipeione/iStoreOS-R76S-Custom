"""Require real ATM development files and PPPoE output before the full build."""
from pathlib import Path
import sys


def audit(root):
    selected = set((root / ".config").read_text().splitlines())
    for package in ("ppp", "ppp-mod-pppoe", "kmod-pppoe"):
        if f"CONFIG_PACKAGE_{package}=y" not in selected:
            raise ValueError("missing PPP selection " + package)
    target, = (root / "staging_dir").glob("target-aarch64*")
    for name in ("atm.h", "atmsap.h", "atmd.h"):
        if not (target / "usr/include" / name).stat().st_size:
            raise ValueError("empty ATM header " + name)
    ppp, = (root / "build_dir").glob("target-aarch64*/linux-rockchip_armv8/ppp-default/ppp-2.5.2/ipkg-install/usr")
    for binary in (target / "usr/lib/libatm.so", ppp / "sbin/pppd", ppp / "lib/pppd/2.5.2/pppoe.so"):
        with binary.open("rb") as stream:
            head = stream.read(20)
        if head[:6] != b"\x7fELF\x02\x01" or head[18:20] != b"\xb7\x00":
            raise ValueError("not an ARM64 ELF " + binary.name)


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
    print("LIBATM_PPP_PPPOE=PASS arch=aarch64")
