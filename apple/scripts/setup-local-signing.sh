#!/bin/bash
# Run explicitly: creates a private key and code-signing trust in the default user Keychain.
set -euo pipefail
umask 077

OTTER_APPLE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
OTTER_CERT_NAME="Otter Local Development"
OTTER_KEYCHAIN="$(security default-keychain -d user | sed 's/^[[:space:]]*"//;s/"[[:space:]]*$//')"
OTTER_SIGNER="$(security find-identity -v -p codesigning | awk '/"Otter Local Development"/ {print $2}')"
if [[ -n "$OTTER_SIGNER" ]]; then
  if [[ "$OTTER_SIGNER" == *$'\n'* ]]; then
    printf '%s\n' '동일 이름의 인증서가 여러 개입니다. OTTER_SIGNING_IDENTITY에 SHA-1을 지정하세요.' >&2
    exit 1
  fi
else
  if security find-certificate -c "$OTTER_CERT_NAME" "$OTTER_KEYCHAIN" >/dev/null 2>&1; then
    printf '%s\n' '기존 인증서가 있으나 유효한 서명 키가 없습니다. 키체인에서 상태를 확인하세요.' >&2
    exit 1
  fi
  OTTER_OPENSSL="${OTTER_OPENSSL:-openssl}"
  if ! "$OTTER_OPENSSL" version | awk '$1 == "OpenSSL" && $2 + 0 >= 3 {ok=1} END {exit !ok}'; then
    printf '%s\n' 'OpenSSL 3 이상이 필요합니다. OTTER_OPENSSL에 실행 파일 경로를 지정하세요.' >&2
    exit 1
  fi
  OTTER_CERT_TMP="$(mktemp -d "${TMPDIR:-/tmp}/otter-signing.XXXXXX")"
  trap 'rm -rf "$OTTER_CERT_TMP"' EXIT
  "$OTTER_OPENSSL" rand -hex 32 > "$OTTER_CERT_TMP/password"
  "$OTTER_OPENSSL" req -new -x509 -newkey rsa:3072 -nodes -sha256 -days 1825 \
    -subj "/CN=$OTTER_CERT_NAME/" \
    -addext 'basicConstraints=critical,CA:FALSE' \
    -addext 'keyUsage=critical,digitalSignature' \
    -addext 'extendedKeyUsage=critical,codeSigning' \
    -keyout "$OTTER_CERT_TMP/key.pem" -out "$OTTER_CERT_TMP/cert.pem"
  # Legacy PKCS#12 encryption is compatible with macOS security import.
  "$OTTER_OPENSSL" pkcs12 -export -legacy -inkey "$OTTER_CERT_TMP/key.pem" \
    -in "$OTTER_CERT_TMP/cert.pem" -name "$OTTER_CERT_NAME" \
    -passout "file:$OTTER_CERT_TMP/password" -out "$OTTER_CERT_TMP/identity.p12"
  security import "$OTTER_CERT_TMP/identity.p12" -k "$OTTER_KEYCHAIN" \
    -P "$(cat "$OTTER_CERT_TMP/password")" -T /usr/bin/codesign
  # Trust this certificate for code signing only, not TLS or other purposes.
  security add-trusted-cert -r trustRoot -p codeSign -k "$OTTER_KEYCHAIN" "$OTTER_CERT_TMP/cert.pem"
  OTTER_SIGNER="$(security find-identity -v -p codesigning | awk '/"Otter Local Development"/ {print $2}')"
  if [[ -z "$OTTER_SIGNER" || "$OTTER_SIGNER" == *$'\n'* ]]; then
    printf '%s\n' '인증서 등록 후 유효한 서명 키를 확인할 수 없습니다.' >&2
    exit 1
  fi
fi
printf '%s\n' "$OTTER_SIGNER" > "$OTTER_APPLE_DIR/.signing-identity"
printf 'Otter 코드 서명 설정 완료: %s\n' "$OTTER_SIGNER"
