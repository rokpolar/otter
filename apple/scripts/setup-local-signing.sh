#!/bin/bash
# Run explicitly: creates a private key and code-signing trust in the default user Keychain.
set -euo pipefail
umask 077

MYAPP_APPLE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
MYAPP_CERT_NAME="MyApp Local Development"
MYAPP_KEYCHAIN="$(security default-keychain -d user | sed 's/^[[:space:]]*"//;s/"[[:space:]]*$//')"
MYAPP_SIGNER="$(security find-identity -v -p codesigning | awk '/"MyApp Local Development"/ {print $2}')"
if [[ -n "$MYAPP_SIGNER" ]]; then
  if [[ "$MYAPP_SIGNER" == *$'\n'* ]]; then
    printf '%s\n' '동일 이름의 인증서가 여러 개입니다. MYAPP_SIGNING_IDENTITY에 SHA-1을 지정하세요.' >&2
    exit 1
  fi
else
  if security find-certificate -c "$MYAPP_CERT_NAME" "$MYAPP_KEYCHAIN" >/dev/null 2>&1; then
    printf '%s\n' '기존 인증서가 있으나 유효한 서명 키가 없습니다. 키체인에서 상태를 확인하세요.' >&2
    exit 1
  fi
  MYAPP_OPENSSL="${MYAPP_OPENSSL:-openssl}"
  if ! "$MYAPP_OPENSSL" version | awk '$1 == "OpenSSL" && $2 + 0 >= 3 {ok=1} END {exit !ok}'; then
    printf '%s\n' 'OpenSSL 3 이상이 필요합니다. MYAPP_OPENSSL에 실행 파일 경로를 지정하세요.' >&2
    exit 1
  fi
  MYAPP_CERT_TMP="$(mktemp -d "${TMPDIR:-/tmp}/myapp-signing.XXXXXX")"
  trap 'rm -rf "$MYAPP_CERT_TMP"' EXIT
  "$MYAPP_OPENSSL" rand -hex 32 > "$MYAPP_CERT_TMP/password"
  "$MYAPP_OPENSSL" req -new -x509 -newkey rsa:3072 -nodes -sha256 -days 1825 \
    -subj "/CN=$MYAPP_CERT_NAME/" \
    -addext 'basicConstraints=critical,CA:FALSE' \
    -addext 'keyUsage=critical,digitalSignature' \
    -addext 'extendedKeyUsage=critical,codeSigning' \
    -keyout "$MYAPP_CERT_TMP/key.pem" -out "$MYAPP_CERT_TMP/cert.pem"
  # Legacy PKCS#12 encryption is compatible with macOS security import.
  "$MYAPP_OPENSSL" pkcs12 -export -legacy -inkey "$MYAPP_CERT_TMP/key.pem" \
    -in "$MYAPP_CERT_TMP/cert.pem" -name "$MYAPP_CERT_NAME" \
    -passout "file:$MYAPP_CERT_TMP/password" -out "$MYAPP_CERT_TMP/identity.p12"
  security import "$MYAPP_CERT_TMP/identity.p12" -k "$MYAPP_KEYCHAIN" \
    -P "$(cat "$MYAPP_CERT_TMP/password")" -T /usr/bin/codesign
  # Trust this certificate for code signing only, not TLS or other purposes.
  security add-trusted-cert -r trustRoot -p codeSign -k "$MYAPP_KEYCHAIN" "$MYAPP_CERT_TMP/cert.pem"
  MYAPP_SIGNER="$(security find-identity -v -p codesigning | awk '/"MyApp Local Development"/ {print $2}')"
  if [[ -z "$MYAPP_SIGNER" || "$MYAPP_SIGNER" == *$'\n'* ]]; then
    printf '%s\n' '인증서 등록 후 유효한 서명 키를 확인할 수 없습니다.' >&2
    exit 1
  fi
fi
printf '%s\n' "$MYAPP_SIGNER" > "$MYAPP_APPLE_DIR/.signing-identity"
printf 'MyApp 코드 서명 설정 완료: %s\n' "$MYAPP_SIGNER"
