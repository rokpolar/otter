#!/bin/bash
# Live UI editing without Xcode: rebuild and relaunch Otter whenever a source or strings file is saved.
# Uses a debug build in its own bundle (.build/dev), so the release bundle is left alone. Ctrl-C to stop.
set -uo pipefail

dir="$(cd "$(dirname "$0")/.." && pwd)"
app="$dir/.build/dev/Otter.app"
bin="$app/Contents/MacOS/Otter"
stamp="$dir/.build/dev/stamp"

# The first run borrows the bundle layout (Info.plist, icon) from bundle.sh.
if [[ ! -d "$app" ]]; then
  "$dir/scripts/bundle.sh" || exit 1
  mkdir -p "$dir/.build/dev"
  cp -R "$dir/.build/Otter.app" "$app"
fi

dev_build() {
  swift build --package-path "$dir" --scratch-path "$dir/.build/mac-dev" "$@"
}

stop_app() {
  pkill -f "^$bin" 2>/dev/null
  while pgrep -f "^$bin" >/dev/null; do sleep 0.1; done
}

reload() {
  touch "$stamp"
  if ! dev_build; then
    echo "== Build failed; the previous app stays open =="
    return
  fi
  stop_app
  cp "$(dev_build --show-bin-path)/Otter" "$bin"
  rm -rf "$app/Contents/Resources/"*.lproj
  cp -R "$dir/Resources/"*.lproj "$app/Contents/Resources/"
  codesign --force --sign "$("$BASH" "$dir/scripts/signing-identity.sh")" "$app" && open "$app"
  echo "== Reloaded $(date +%H:%M:%S) =="
}

trap 'stop_app; exit 0' INT TERM

reload
while sleep 1; do
  changed="$(find "$dir/Packages/SidecarHost/Sources" "$dir/App" "$dir/Resources" \
    -type f \( -name '*.swift' -o -name '*.strings' \) -newer "$stamp" -print -quit)"
  [[ -n "$changed" ]] && reload
done
