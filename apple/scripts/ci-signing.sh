#!/bin/bash
# Signs CI builds with Otter's lasting release certificate (docs/RELEASE-CHECKLIST.md, macOS 서명 인증서).
#
#   ci-signing.sh import <keychain>    Puts the certificate from OTTER_MACOS_CERTIFICATE_BASE64 (a PKCS#12 file) and
#                                      OTTER_MACOS_CERTIFICATE_PASSWORD in a new keychain and prints its SHA-1 for
#                                      OTTER_SIGNING_IDENTITY. Without both it prints "-" (ad-hoc), or fails if
#                                      OTTER_REQUIRE_SIGNING=true.
#   ci-signing.sh verify <app> <sha1>  Fails unless macOS will know the app by that certificate.
#   ci-signing.sh remove <keychain>    Deletes the keychain, also from the search list.
#
# The certificate is self-signed and stays untrusted: codesign does not need trust, and neither does the app's
# designated requirement, which macOS uses to recognize the app when it keeps a permission.
set -euo pipefail
umask 077

otter_fail() {
  printf '%s\n' "$1" >&2
  exit 1
}

otter_import() {
  local keychain="$1" keychain_password signer line
  local -a keychains=()
  if [[ -z "${OTTER_MACOS_CERTIFICATE_BASE64:-}" && -z "${OTTER_MACOS_CERTIFICATE_PASSWORD:-}" ]]; then
    [[ "${OTTER_REQUIRE_SIGNING:-}" != true ]] ||
      otter_fail '릴리스에는 서명 인증서가 필요합니다. 저장소 Secrets에 OTTER_MACOS_CERTIFICATE_BASE64와 OTTER_MACOS_CERTIFICATE_PASSWORD를 등록하세요(docs/RELEASE-CHECKLIST.md).'
    printf '%s\n' -
    return
  fi
  [[ -n "${OTTER_MACOS_CERTIFICATE_BASE64:-}" && -n "${OTTER_MACOS_CERTIFICATE_PASSWORD:-}" ]] ||
    otter_fail 'OTTER_MACOS_CERTIFICATE_BASE64와 OTTER_MACOS_CERTIFICATE_PASSWORD 중 하나만 있습니다. 둘 다 등록하세요.'

  OTTER_P12_DIR="$(mktemp -d "${TMPDIR:-/tmp}/otter-signing.XXXXXX")"
  trap 'rm -rf "$OTTER_P12_DIR"' EXIT
  printf '%s' "$OTTER_MACOS_CERTIFICATE_BASE64" | base64 -d > "$OTTER_P12_DIR/identity.p12" ||
    otter_fail 'OTTER_MACOS_CERTIFICATE_BASE64가 올바른 base64가 아닙니다.'

  keychain_password="$(/usr/bin/openssl rand -hex 32)"
  security create-keychain -p "$keychain_password" "$keychain"
  security set-keychain-settings "$keychain" # No automatic lock during a long build.
  security unlock-keychain -p "$keychain_password" "$keychain"
  security import "$OTTER_P12_DIR/identity.p12" -k "$keychain" -f pkcs12 \
    -P "$OTTER_MACOS_CERTIFICATE_PASSWORD" -T /usr/bin/codesign >&2
  signer="$(security find-identity -p codesigning "$keychain" | awk '$2 ~ /^[0-9A-F]+$/ && length($2) == 40 {print $2}' | sort -u)"
  [[ "$signer" =~ ^[0-9A-F]{40}$ ]] ||
    otter_fail 'OTTER_MACOS_CERTIFICATE_BASE64에는 개인 키가 있는 코드 서명 인증서가 정확히 하나 있어야 합니다.'

  # Lets codesign use the key without a password dialog, which would hang CI.
  security set-key-partition-list -S apple-tool:,apple: -s -k "$keychain_password" "$keychain" >/dev/null
  # codesign looks for the key in the search list; keep the keychains that are already there.
  while IFS= read -r line; do
    line="${line#*\"}"
    keychains+=("${line%\"*}")
  done < <(security list-keychains -d user)
  security list-keychains -d user -s "$keychain" ${keychains[@]+"${keychains[@]}"}
  printf '%s\n' "$signer"
}

otter_verify() {
  local app="$1" signer actual expected_root expected_leaf
  signer="$(tr '[:upper:]' '[:lower:]' <<<"$2")"
  expected_root="designated => identifier \"com.rokpolar.otter\" and certificate root = H\"$signer\""
  expected_leaf="designated => identifier \"com.rokpolar.otter\" and certificate leaf = H\"$signer\""
  actual="$(codesign -d -r- "$app" 2>/dev/null)"
  [[ "$actual" == "$expected_root" || "$actual" == "$expected_leaf" ]] ||
    otter_fail "$(printf '앱의 서명 요구 사항이 릴리스 인증서와 다릅니다. 업데이트하면 권한이 풀립니다.\n예상: %s\n실제: %s' "$expected_root" "$actual")"
  printf '%s\n' "$actual"
}

case "${1:-}:$#" in
  import:2) otter_import "$2" ;;
  verify:3) otter_verify "$2" "$3" ;;
  remove:2) [[ ! -e "$2" ]] || security delete-keychain "$2" ;;
  *) otter_fail 'ci-signing.sh import <keychain> | verify <app> <sha1> | remove <keychain>' ;;
esac
