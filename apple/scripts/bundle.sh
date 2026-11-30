#!/bin/bash
set -euo pipefail

MYAPP_PACKAGE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
MYAPP_BUILD_DIR="$MYAPP_PACKAGE_DIR/.build/mac-app"
MYAPP_BUNDLE="$MYAPP_PACKAGE_DIR/.build/Otter.app"
MYAPP_SIGNING_FILE="$MYAPP_PACKAGE_DIR/.signing-identity"
MYAPP_SIGNER="${MYAPP_SIGNING_IDENTITY:-}"
if [[ -z "$MYAPP_SIGNER" && -f "$MYAPP_SIGNING_FILE" ]]; then
  MYAPP_SIGNER="$(cat "$MYAPP_SIGNING_FILE")"
fi
MYAPP_SIGNER="${MYAPP_SIGNER:--}"
if [[ "$MYAPP_SIGNER" == "-" ]]; then
  printf '%s\n' '주의: 임시 서명으로 빌드합니다. 코드가 바뀌면 화면 기록 권한을 다시 허용해야 할 수 있습니다.' >&2
else
  # Fail before replacing the app if the configured identity is unavailable.
  if ! security find-identity -v -p codesigning | python3 -c '
import re
import sys
signer = sys.argv[1]
identities = re.findall(r"^\s*\d+\)\s+([0-9A-Fa-f]{40})\s+\"(.*)\"", sys.stdin.read(), re.M)
valid = any(name == signer or (len(signer) == 40 and sha.lower() == signer.lower())
            for sha, name in identities)
sys.exit(0 if valid else 1)
' "$MYAPP_SIGNER"; then
    printf '코드 서명 인증서를 찾을 수 없습니다: %s\n' "$MYAPP_SIGNER" >&2
    exit 1
  fi
fi
mkdir -p "$MYAPP_BUILD_DIR" "$MYAPP_PACKAGE_DIR/Resources"
export CLANG_MODULE_CACHE_PATH="$MYAPP_BUILD_DIR/ModuleCache"
export SWIFTPM_MODULECACHE_OVERRIDE="$MYAPP_BUILD_DIR/SwiftModuleCache"

myapp_swift_build() {
  swift build \
    --package-path "$MYAPP_PACKAGE_DIR" \
    --scratch-path "$MYAPP_BUILD_DIR" \
    --cache-path "$MYAPP_BUILD_DIR/cache" \
    --config-path "$MYAPP_BUILD_DIR/config" \
    --security-path "$MYAPP_BUILD_DIR/security" \
    --disable-sandbox \
    --disable-build-manifest-caching \
    --configuration release \
    "$@"
}
myapp_swift_build
MYAPP_BIN_DIR="$(myapp_swift_build --show-bin-path)"

mkdir -p "$MYAPP_BUNDLE/Contents/MacOS" "$MYAPP_BUNDLE/Contents/Resources"
cp "$MYAPP_BIN_DIR/Otter" "$MYAPP_BUNDLE/Contents/MacOS/Otter"
cp "$MYAPP_PACKAGE_DIR/Resources/MyApp.icns" "$MYAPP_BUNDLE/Contents/Resources/MyApp.icns"
cp "$MYAPP_PACKAGE_DIR/Resources/PrivacyInfo.xcprivacy" "$MYAPP_BUNDLE/Contents/Resources/"
python3 - "$MYAPP_BUNDLE" <<'PY'
import plistlib
import sys
from pathlib import Path

bundle = Path(sys.argv[1])
info = {
    "CFBundleIdentifier": "com.rokpolar.myapp",
    "CFBundleName": "Otter",
    "CFBundleDisplayName": "Otter",
    "CFBundleExecutable": "Otter",
    "CFBundlePackageType": "APPL",
    "CFBundleVersion": "2",
    "CFBundleShortVersionString": "1.1.0",
    "CFBundleIconFile": "MyApp.icns",
    "LSMinimumSystemVersion": "14.0",
    "LSApplicationCategoryType": "public.app-category.productivity",
    "NSHighResolutionCapable": True,
    "NSPrincipalClass": "NSApplication",
    "NSScreenCaptureUsageDescription": "태블릿을 보조 디스플레이로 쓰기 위해 화면을 공유합니다.",
    "CFBundleURLTypes": [{
        "CFBundleURLName": "com.rokpolar.myapp",
        "CFBundleURLSchemes": ["myapp"],
        "CFBundleTypeRole": "Editor",
    }],
}
with (bundle / "Contents/Info.plist").open("wb") as handle:
    plistlib.dump(info, handle, sort_keys=False)
(bundle / "Contents/PkgInfo").write_bytes(b"APPL????")
PY
codesign --force --sign "$MYAPP_SIGNER" --timestamp=none "$MYAPP_BUNDLE"
codesign --verify --strict "$MYAPP_BUNDLE"
printf 'Built %s\n' "$MYAPP_BUNDLE"
