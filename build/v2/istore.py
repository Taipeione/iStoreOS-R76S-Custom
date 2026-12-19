"""Require native APK trust and dependency checks for iStore local uploads."""
from pathlib import Path
import sys

LOCAL_APK = '''    case "$path" in
        /*.apk) ;;
        *) echo "R76S requires a signed local APK" >&2; return 1 ;;
    esac
    $USE_APK && [ -f "$path" ] && [ ! -L "$path" ] || return 1
    apk add --simulate "$path" || return 1
    apk add "$path"
'''


def patch(root):
    target = root / "feeds/store/luci/luci-app-store/root/bin/is-opkg"
    original = target.read_bytes()
    before = b'    if echo "$path" | grep -q \'\\.run$\'; then\n'
    after = b'    local RET=$?\n'
    if (original.count(before) != 1 or original.count(b"--allow-untrusted") != 1 or
            original.count(b'    CMD_INSTALL="apk add --allow-untrusted"') != 1):
        raise ValueError("unexpected iStore upload handler")
    start = original.index(before)
    end = original.index(after, start)
    if b'        $CMD_INSTALL "$path"' not in original[start:end] or end-start > 512:
        raise ValueError("unexpected iStore install block")
    patched = original[:start] + LOCAL_APK.encode() + original[end:]
    patched = patched.replace(b'    CMD_INSTALL="apk add --allow-untrusted"\n', b'')
    patched = patched.replace(b'    CMD_INSTALL="opkg install"\n', b'')
    patched = patched.replace(b'install .run/.ipk/.apk', b'install signed .apk')
    if b'--allow-untrusted' in patched or b'chmod 0755 "$path"' in patched:
        raise ValueError("unexpected iStore upload fallback")
    target.write_bytes(patched)


if __name__ == "__main__":
    patch(Path(sys.argv[1]))
