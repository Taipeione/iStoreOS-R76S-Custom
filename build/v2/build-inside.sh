#!/bin/bash
set -Eeuo pipefail
trap 'rc=$?; echo "BUILD_RESULT=FAIL rc=$rc line=$LINENO" >&2; exit "$rc"' ERR

REPO=/r76s-repo
OPENWRT=/openwrt-source
WORK=/work/r76s-build
LOG_DIR="$WORK/logs"
mkdir -p "$LOG_DIR"
exec > >(tee -a "$LOG_DIR/build.log") 2>&1

BUILD_START=$(date -u +%Y-%m-%dT%H:%M:%SZ)
echo "BUILD_START=$BUILD_START"
test "$(git -C "$OPENWRT" rev-parse HEAD)" = 64900e756efa667774214f9c6b17c113222e01f7
# Only share downloaded sources. Never mix old kernel trees or release data.
export DL_DIR="$WORK/dl"
mkdir -p "$DL_DIR"
BUILD=$(mktemp -d /tmp/r76s-v2.XXXXXXXX)
git clone --no-hardlinks "$OPENWRT" "$BUILD/source"
cd "$BUILD/source"
git checkout --detach 64900e756efa667774214f9c6b17c113222e01f7
python3 "$REPO/build/v2/linux73.py" "$PWD"
cp "$REPO/config/feeds-v2.conf" feeds.conf.default
./scripts/feeds update -a
python3 "$REPO/build/v2/feeds.py" "$PWD"
./scripts/feeds install -a
python3 "$REPO/build/v2/istore.py" "$PWD"
python3 "$REPO/build/v2/management.py" "$PWD"
python3 "$REPO/build/v2/docker.py" "$PWD"
sh -n feeds/packages/utils/dockerd/files/dockerd.init

mkdir -p package/r76s files
cp -a "$REPO/feeds/." package/r76s/
cp -a "$REPO/files/." files/
diff -qr "$REPO/files" files
sh "$REPO/scripts/r76s-stage-smartdns-runtime.sh" package/r76s/luci-app-r76s-updater "$BUILD/smartdns"
sh "$REPO/scripts/r76s-patch-third-party-sources.sh" package/feeds/passwall_packages/dns2socks/Makefile
if test -s "$REPO/config/ota-openwrt-v2.pem"; then
    openssl pkey -pubin -in "$REPO/config/ota-openwrt-v2.pem" -outform DER > "$BUILD/v2.der"
    openssl pkey -pubin -in "$REPO/config/ota-public.pem" -outform DER > "$BUILD/legacy.der"
    if cmp -s "$BUILD/legacy.der" "$BUILD/v2.der"; then exit 1; fi
    cp "$REPO/config/ota-openwrt-v2.pem" package/r76s/luci-app-r76s-updater/files/ota-public.pem
fi
# Local compile-only images have no provisioned administrator. Refuse an empty password.
sed -i 's/^root:[^:]*:/root:!:/' package/base-files/files/etc/shadow
grep -q '^root:!:' package/base-files/files/etc/shadow

APP_DIR="$REPO/config/rules/apps"
APP_MANIFEST="$BUILD/r76s-app-rules.json"
APP_REPORT="$BUILD/R76S-V2.0.0-app-domain-audit.md"
IMPORT_ARGS=(--input-dir "$APP_DIR" --output "$APP_MANIFEST" --report "$APP_REPORT")
python3 "$REPO/scripts/r76s-import-app-rules.py" "${IMPORT_ARGS[@]}"
cp "$APP_MANIFEST" package/r76s/r76s-core/files/usr/share/r76s/r76s-app-rules.json

PW1=$(find -L package -path '*/luci-app-passwall/root/usr/share/passwall/0_default_config' -type f | sort | head -1 || true)
PW2=$(find -L package -path '*/luci-app-passwall2/root/usr/share/passwall2/0_default_config' -type f | sort | head -1 || true)
echo "PW1=$PW1"
echo "PW2=$PW2"
test -n "$PW1" -a -n "$PW2"
python3 "$REPO/scripts/r76s-generate-rules.py" \
    "$REPO/config/rules/r76s-rules.json" "$PW1" "$PW2" "$APP_MANIFEST"
python3 "$REPO/scripts/r76s-v2-rules-audit.py" \
    "$REPO/config/rules/r76s-rules.json" "$APP_MANIFEST" "$PW1" "$PW2"

cp "$REPO/config/R76S-V2.config" .config
printf 'CONFIG_DOWNLOAD_FOLDER="%s"\n' "$DL_DIR" >> .config
make defconfig 2>&1 | tee "$BUILD/defconfig.log"
grep -Fx 'CONFIG_IMAGEOPT=y' .config
grep -Fx 'CONFIG_VERSIONOPT=y' .config
grep -Fx 'CONFIG_VERSION_NUMBER="25.12.6"' .config
grep -Fx 'CONFIG_VERSION_CODE="R76S-V2.0.0"' .config
if grep -F "recursive dependency detected" "$BUILD/defconfig.log"; then exit 1; fi
python3 "$REPO/scripts/r76s_plugin_audit.py" --config .config
make -j"${R76S_JOBS:-$(nproc)}" V=s

python3 "$REPO/scripts/r76s_ppp_audit.py" "$PWD"
RELEASE="$BUILD/release/R76S-V2.0.0"
mkdir -p "$RELEASE"
find bin/targets/rockchip/armv8 -maxdepth 1 -type f \
    \( -name '*nanopi-r76s*' -o -name '*friendlyarm*' \) -exec cp -a {} "$RELEASE/" \;
test -n "$(find "$RELEASE" -type f -name '*.img*' -print -quit)"
cp "$APP_REPORT" "$RELEASE/domain-rule-audit.md"
printf '%s\n' 'R76S-V2.0.0' > "$RELEASE/Version"
python3 "$REPO/scripts/r76s_kernel_audit.py" "$PWD" "$RELEASE" --local-locked
cat > "$RELEASE/BuildInfo.json" <<EOF
{
  "version": "R76S-V2.0.0",
  "openwrt_commit": "64900e756efa667774214f9c6b17c113222e01f7",
  "target": "rockchip/armv8",
  "device": "friendlyarm_nanopi-r76s",
  "kernel_patchver": "7.3",
  "kernel_release": "$(jq -er .kernel_release "$RELEASE/KernelAudit.json")",
  "local_compile_only": true,
  "root_locked": true,
  "build_started_utc": "${BUILD_START:-unknown}",
  "builder_arch": "$(uname -m)",
  "apk": true,
  "physical_test": "NOT TESTED"
}
EOF
cp "$REPO/docs/R76S-V2.0.0-TEST-PLAN.md" "$RELEASE/TestPlan.md"
printf '%s\n' 'BUILD_VALIDATION=COMPILED_ONLY DO_NOT_FLASH ROOT_LOCKED; physical boot and network tests are NOT TESTED' > "$RELEASE/BUILD-VALIDATION.txt"
cp "$LOG_DIR/build.log" "$RELEASE/build.log"
(cd "$RELEASE" && find . -type f -not -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
mkdir -p /artifacts
cp -a "$RELEASE/." /artifacts/
echo "BUILD_RESULT=PASS_COMPILE_ONLY"
