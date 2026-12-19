"""Adapt the locked dockerd recipe without changing the administrator's boot intent."""
import hashlib
from pathlib import Path
import sys


CHECK = r'''
extra_command "r76scheck" "Inspect Docker backing storage without starting the daemon"

r76scheck() {
    local root driver alt
    config_load dockerd || return 1
    config_get root globals data_root "/opt/docker/"
    config_get driver globals storage_driver ""
    config_get alt globals alt_config_file ""
    /usr/libexec/r76s/r76s-docker-storage "$root" "$driver" "$alt"
}

r76s_guard() {
    local result
    result="$("$@" 2>&1)" && return 0
    logger -t dockerd-init -p daemon.err "R76S storage check failed: $result"
    printf '%s\n' "$result" >&2
    exit 1
}

# rc.common sources this file before dispatch. Fail before restart stops the
# current daemon or boot changes the network. Always allow stop and disable.
case "$action" in
    boot|start|restart|reload|trace) r76s_guard r76scheck ;;
esac
'''


def patch(root):
    pkg = root / "feeds/packages/utils/dockerd"
    init = pkg / "files/dockerd.init"
    make = pkg / "Makefile"
    for path, digest in (
        (init, "36573a8260be9392a9adc1e19a5874480a133681bcfcf08b41a214d2ffbad49b"),
        (make, "44aea8585e78623c5904e408c7281eb37d048f55c5eb2a4e4b5b294fd46c39e7"),
    ):
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("unexpected dockerd source " + str(path))
    # Pass dockerd to OpenWrt's existing disabled-services parameter in
    # both the common and per-device rootfs preparation paths.
    for path in (root / "package/Makefile", root / "include/image.mk"):
        text = path.read_text()
        calls = [line for line in text.splitlines() if "$(call prepare_rootfs," in line]
        if len(calls) != 1 or not calls[0].endswith(",$(TOPDIR)/files)"):
            raise ValueError("prepare_rootfs changed")
        path.write_text(text.replace(calls[0], calls[0][:-1] + ",dockerd)"))
    # Installing an APK must not unconditionally opt the user into Docker.
    recipe = make.read_text()
    a = recipe.index("define Package/dockerd/postinst\n")
    b = recipe.index("endef\n", a)
    make.write_text(recipe[:a] + recipe[b+6:])
    text = init.read_text().replace("START=99\n", "START=99\n" + CHECK)
    text = text.replace("\n\tprocess_config\n", '''
    process_config
    [ -n "$DOCKERD_CONF" ] || exit 1
    r76s_guard /usr/libexec/r76s/r76s-docker-storage "" "" "$DOCKERD_CONF"
''')
    # First manual start also needs the bridge now that boot is opt-in.
    text = text.replace("boot() {\n\tuciadd\n", "boot() {\n")
    text = text.replace("\tprocd_open_instance\n", "\tuciadd\n\tprocd_open_instance\n")
    if text.count('r76s_guard /usr/libexec/r76s/r76s-docker-storage') != 2:
        raise ValueError("dockerd start/reload hooks missing")
    init.write_text(text)


if __name__ == "__main__":
    patch(Path(sys.argv[1]))
