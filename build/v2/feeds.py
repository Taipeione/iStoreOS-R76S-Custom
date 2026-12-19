"""Resolve the two WeeChat providers before OpenWrt regenerates package metadata."""
from pathlib import Path
import sys


def resolve(root):
    app = root / "feeds/luci/applications/luci-app-weechat/Makefile"
    provider = (root / "feeds/packages/net/weechat/Makefile").read_text()
    before = "LUCI_DEPENDS:=+luci-base +weechat +rpcd-mod-ucode"
    text = app.read_text()
    if text.count(before) != 1 or "define Package/weechat-full\n" not in provider:
        raise ValueError("Unexpected WeeChat feed versions")
    app.write_text(text.replace(before,before.replace("+weechat ", "+weechat-full ")))


if __name__ == "__main__":
    resolve(Path(sys.argv[1]))
