#!/bin/bash
set -euo pipefail

OTTER_PACKAGE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
OTTER_BUILD_DIR="$OTTER_PACKAGE_DIR/.build/mac-app"
OTTER_BUNDLE="$OTTER_PACKAGE_DIR/.build/Otter.app"
OTTER_SIGNER="$(bash "$OTTER_PACKAGE_DIR/scripts/signing-identity.sh")"
if [[ "$OTTER_SIGNER" == "-" ]]; then
  printf '%s\n' '주의: 임시 서명으로 빌드합니다. 빌드할 때마다 화면 기록과 손쉬운 사용 권한이 풀립니다. apple/scripts/setup-local-signing.sh를 한 번 실행하면 유지됩니다.' >&2
else
  # Fail before replacing the app if the configured identity is unavailable.
  # An untrusted certificate is fine (CI does not trust the release one): codesign and the permissions do not need trust.
  if ! security find-identity -p codesigning | python3 -c '
import re
import sys
signer = sys.argv[1]
identities = re.findall(r"^\s*\d+\)\s+([0-9A-Fa-f]{40})\s+\"(.*)\"(?: \(CSSMERR_TP_NOT_TRUSTED\))?$", sys.stdin.read(), re.M)
valid = any(name == signer or (len(signer) == 40 and sha.lower() == signer.lower())
            for sha, name in identities)
sys.exit(0 if valid else 1)
' "$OTTER_SIGNER"; then
    printf '코드 서명 인증서를 찾을 수 없습니다: %s\n' "$OTTER_SIGNER" >&2
    exit 1
  fi
fi
mkdir -p "$OTTER_BUILD_DIR" "$OTTER_PACKAGE_DIR/Resources"
export CLANG_MODULE_CACHE_PATH="$OTTER_BUILD_DIR/ModuleCache"
export SWIFTPM_MODULECACHE_OVERRIDE="$OTTER_BUILD_DIR/SwiftModuleCache"

otter_swift_build() {
  swift build \
    --package-path "$OTTER_PACKAGE_DIR" \
    --scratch-path "$OTTER_BUILD_DIR" \
    --cache-path "$OTTER_BUILD_DIR/cache" \
    --config-path "$OTTER_BUILD_DIR/config" \
    --security-path "$OTTER_BUILD_DIR/security" \
    --disable-sandbox \
    --disable-build-manifest-caching \
    --configuration release \
    "$@"
}
otter_swift_build
OTTER_BIN_DIR="$(otter_swift_build --show-bin-path)"

mkdir -p "$OTTER_BUNDLE/Contents/MacOS" "$OTTER_BUNDLE/Contents/Resources"
cp "$OTTER_BIN_DIR/Otter" "$OTTER_BUNDLE/Contents/MacOS/Otter"
cp "$OTTER_PACKAGE_DIR/Resources/Otter.icns" "$OTTER_BUNDLE/Contents/Resources/Otter.icns"
cp "$OTTER_PACKAGE_DIR/Resources/PrivacyInfo.xcprivacy" "$OTTER_BUNDLE/Contents/Resources/"
# One folder per language (Localizable.strings, InfoPlist.strings); macOS picks the app language from them.
rm -rf "$OTTER_BUNDLE/Contents/Resources/"*.lproj
cp -R "$OTTER_PACKAGE_DIR/Resources/"*.lproj "$OTTER_BUNDLE/Contents/Resources/"
python3 - "$OTTER_BUNDLE" <<'PY'
import plistlib
import sys
from pathlib import Path

bundle = Path(sys.argv[1])
info = {
    "CFBundleIdentifier": "com.rokpolar.otter",
    "CFBundleDevelopmentRegion": "en",
    "CFBundleName": "Otter",
    "CFBundleDisplayName": "Otter",
    "CFBundleExecutable": "Otter",
    "CFBundlePackageType": "APPL",
    "CFBundleVersion": "5",
    "CFBundleShortVersionString": "1.3.0",
    "CFBundleIconFile": "Otter.icns",
    "LSMinimumSystemVersion": "14.0",
    "LSApplicationCategoryType": "public.app-category.productivity",
    "NSHighResolutionCapable": True,
    "NSPrincipalClass": "NSApplication",
    # Localized in Resources/<lang>.lproj/InfoPlist.strings.
    "NSScreenCaptureUsageDescription": "Otter shares your screen to use the tablet as a second display.",
    "NSLocalNetworkUsageDescription": "Otter listens on your local network and lets tablets find this Mac, so a paired Android tablet can connect over Wi-Fi.",
    # Bonjour service the Mac advertises for tablets (docs/WIFI-PROTOCOL.md).
    "NSBonjourServices": ["_otter._tcp"],
    "CFBundleURLTypes": [{
        "CFBundleURLName": "com.rokpolar.otter",
        "CFBundleURLSchemes": ["otter"],
        "CFBundleTypeRole": "Editor",
    }],
}
with (bundle / "Contents/Info.plist").open("wb") as handle:
    plistlib.dump(info, handle, sort_keys=False)
(bundle / "Contents/PkgInfo").write_bytes(b"APPL????")
PY
# Hardened runtime on every build, so local builds behave like the notarized one (notarization requires it).
# A secure timestamp is needed for notarization; release.sh asks for it, local builds skip the network call.
if [[ "${OTTER_SECURE_TIMESTAMP:-0}" == 1 ]]; then
  OTTER_TIMESTAMP=--timestamp
else
  OTTER_TIMESTAMP=--timestamp=none
fi
codesign --force --sign "$OTTER_SIGNER" --options runtime "$OTTER_TIMESTAMP" "$OTTER_BUNDLE"
codesign --verify --strict "$OTTER_BUNDLE"
printf 'Built %s\n' "$OTTER_BUNDLE"
