#!/bin/bash
# Prints the code-signing identity for a local build, or "-" (ad-hoc) if this Mac has none.
#
# macOS ties screen recording, accessibility and local network permission to the app's signature. An ad-hoc
# signature changes with every build, so macOS then ignores a permission that System Settings still shows as on.
# A certificate keeps the app the same app from build to build.
set -euo pipefail

OTTER_SIGNING_FILE="$(cd "$(dirname "$0")/.." && pwd)/.signing-identity"
if [[ -n "${OTTER_SIGNING_IDENTITY:-}" ]]; then
  printf '%s\n' "$OTTER_SIGNING_IDENTITY"
  exit
elif [[ -s "$OTTER_SIGNING_FILE" ]]; then
  cat "$OTTER_SIGNING_FILE"
  exit
fi
# The file is not in git, so a new checkout or worktree has none. The certificate may date from when Otter was MyApp.
OTTER_IDENTITIES="$(security find-identity -v -p codesigning)"
for OTTER_CERT_NAME in "Otter Local Development" "MyApp Local Development"; do
  OTTER_SIGNER="$(awk -v name="\"$OTTER_CERT_NAME\"" 'index($0, name) {print $2}' <<<"$OTTER_IDENTITIES")"
  if [[ "$OTTER_SIGNER" == *$'\n'* ]]; then
    printf '%s\n' '동일 이름의 인증서가 여러 개입니다. OTTER_SIGNING_IDENTITY에 SHA-1을 지정하세요.' >&2
    exit 1
  elif [[ -n "$OTTER_SIGNER" ]]; then
    printf '%s\n' "$OTTER_SIGNER"
    exit
  fi
done
printf '%s\n' -
