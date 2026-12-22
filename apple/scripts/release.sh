#!/bin/bash
# Builds apple/.build/Otter-<version>.dmg for downloading outside the App Store.
#
# With OTTER_SIGNING_IDENTITY set to a "Developer ID Application" certificate and OTTER_NOTARY_PROFILE set to a
# `xcrun notarytool store-credentials` profile, the DMG is signed, notarized and stapled, so Gatekeeper opens it
# on any Mac. Otter ships without notarization: in a release the app has a lasting self-signed certificate
# (ci-signing.sh), and without any identity it is ad-hoc signed. Users open it once through System Settings >
# Privacy & Security > Open Anyway. OTTER_REQUIRE_NOTARIZATION=1 makes a missing notarization an error.
set -euo pipefail

OTTER_APPLE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
OTTER_BUNDLE="$OTTER_APPLE_DIR/.build/Otter.app"

OTTER_SECURE_TIMESTAMP="$([[ -n "${OTTER_NOTARY_PROFILE:-}" ]] && echo 1 || echo 0)" \
  bash "$OTTER_APPLE_DIR/scripts/bundle.sh"

OTTER_VERSION="$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$OTTER_BUNDLE/Contents/Info.plist")"
OTTER_DMG="$OTTER_APPLE_DIR/.build/Otter-$OTTER_VERSION.dmg"
# The app's own signature says who signed it, so the DMG is signed by the same certificate.
OTTER_AUTHORITY="$(codesign -dvv "$OTTER_BUNDLE" 2>&1 | sed -n 's/^Authority=//p' | head -n 1)"
OTTER_DEVELOPER_ID=0
[[ "$OTTER_AUTHORITY" == "Developer ID Application:"* ]] && OTTER_DEVELOPER_ID=1

OTTER_STAGING="$(mktemp -d "${TMPDIR:-/tmp}/otter-dmg.XXXXXX")"
OTTER_VOLUME=""
otter_clean_up() {
  [[ -z "$OTTER_VOLUME" ]] || hdiutil detach -quiet -force "$OTTER_VOLUME" || true
  rm -rf "$OTTER_STAGING"
}
trap otter_clean_up EXIT
mkdir "$OTTER_STAGING/volume"
ditto "$OTTER_BUNDLE" "$OTTER_STAGING/volume/Otter.app"
ln -s /Applications "$OTTER_STAGING/volume/Applications"

# The install window (picture, icon places, volume icon) is made on a writable image, then compressed.
OTTER_SIZE="$(($(du -sm "$OTTER_STAGING/volume" | cut -f1) + 24))"
hdiutil create -quiet -volname Otter -srcfolder "$OTTER_STAGING/volume" -fs HFS+ -format UDRW \
  -size "${OTTER_SIZE}m" "$OTTER_STAGING/window.dmg"
OTTER_VOLUME="$(hdiutil attach -nobrowse -noautoopen -readwrite -plist "$OTTER_STAGING/window.dmg" | python3 -c '
import plistlib
import sys
entities = plistlib.loads(sys.stdin.buffer.read())["system-entities"]
print(next(entity["mount-point"] for entity in entities if "mount-point" in entity))')"
swift "$OTTER_APPLE_DIR/scripts/dmg-window.swift" "$OTTER_VOLUME" "$OTTER_APPLE_DIR/Resources/Otter.icns"
rm -rf "$OTTER_VOLUME/.fseventsd" "$OTTER_VOLUME/.Trashes"
# Spotlight can hold a new volume for a moment.
for OTTER_TRY in 1 2 3 4 5; do
  if hdiutil detach -quiet "$OTTER_VOLUME"; then OTTER_VOLUME=""; break; fi
  sleep "$OTTER_TRY"
done
if [[ -n "$OTTER_VOLUME" ]]; then
  printf 'DMG 창을 만든 뒤 볼륨을 꺼낼 수 없습니다: %s\n' "$OTTER_VOLUME" >&2
  exit 1
fi
rm -f "$OTTER_DMG"
hdiutil convert -quiet "$OTTER_STAGING/window.dmg" -format UDZO -o "$OTTER_DMG"

if [[ "$OTTER_DEVELOPER_ID" == 1 ]]; then
  codesign --force --sign "$OTTER_AUTHORITY" --timestamp "$OTTER_DMG"
fi

if [[ "$OTTER_DEVELOPER_ID" == 1 && -n "${OTTER_NOTARY_PROFILE:-}" ]]; then
  OTTER_RESULT="$(xcrun notarytool submit "$OTTER_DMG" --keychain-profile "$OTTER_NOTARY_PROFILE" --wait --output-format json)"
  OTTER_STATUS="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1]).get("status", ""))' "$OTTER_RESULT")"
  if [[ "$OTTER_STATUS" != Accepted ]]; then
    OTTER_ID="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1]).get("id", ""))' "$OTTER_RESULT")"
    printf '공증이 거부되었습니다(%s). 원인:\n' "$OTTER_STATUS" >&2
    [[ -n "$OTTER_ID" ]] && xcrun notarytool log "$OTTER_ID" --keychain-profile "$OTTER_NOTARY_PROFILE" >&2
    exit 1
  fi
  xcrun stapler staple -q "$OTTER_DMG"
  spctl --assess --type open --context context:primary-signature --verbose "$OTTER_DMG"
elif [[ "${OTTER_REQUIRE_NOTARIZATION:-0}" == 1 || -n "${OTTER_NOTARY_PROFILE:-}" ]]; then
  printf '%s\n' '배포용 DMG에는 Developer ID 인증서(OTTER_SIGNING_IDENTITY)와 공증 프로필(OTTER_NOTARY_PROFILE)이 필요합니다.' >&2
  exit 1
else
  printf '%s\n' '주의: 공증하지 않은 DMG입니다. 다른 Mac에서는 개인정보 보호 및 보안 › 그래도 열기로 처음 한 번 엽니다.' >&2
fi

hdiutil verify -quiet "$OTTER_DMG"
shasum -a 256 "$OTTER_DMG"
