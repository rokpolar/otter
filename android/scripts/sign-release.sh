#!/bin/bash
set -euo pipefail

if [[ $# != 4 ]]; then
    printf 'Usage: %s INPUT.apk OUTPUT.apk KEYSTORE KEY_ALIAS\n' "$0" >&2
    exit 2
fi
input="$1"
output="$2"
keystore="$3"
alias="$4"
case "$input:$output" in
    *.apk:*.apk) ;;
    *)
        printf 'Input and output must both be APK files.\n' >&2
        exit 2
        ;;
esac
if [[ ! -f "$input" || ! -f "$keystore" || -e "$output" || -L "$output" ]]; then
    printf 'Input or keystore missing, or output already exists.\n' >&2
    exit 2
fi

sdk="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
if [[ -z "$sdk" && "$(uname -s)" == "Darwin" ]]; then
    sdk="$HOME/Library/Android/sdk"
fi
apksigner="${OTTER_APKSIGNER:-$sdk/build-tools/35.0.0/apksigner}"
zipalign="$(dirname "$apksigner")/zipalign"

# The signing tool prompts for passwords. Keep them out of shell history and CI logs.
tmp="$(mktemp -d "$(dirname "$output")/.otter-sign.XXXXXX")"
trap 'rm -rf "$tmp"' EXIT
"$zipalign" -c -P 16 4 "$input"
"$apksigner" sign --ks "$keystore" --ks-key-alias "$alias" --out "$tmp/signed.apk" "$input"
"$apksigner" verify --print-certs "$tmp/signed.apk"
"$zipalign" -c -P 16 4 "$tmp/signed.apk"

# Publish only after validation. The link fails if output was created concurrently.
ln "$tmp/signed.apk" "$output"
printf 'Signed and verified %s\n' "$output"
