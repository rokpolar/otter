#!/bin/bash
set -euo pipefail
linux_dir="$(cd "$(dirname "$0")/.." && pwd)"
output="${1:-$linux_dir/build}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
meson setup "$work/build" "$linux_dir" --prefix=/usr -Dpython.bytecompile=-1
meson compile -C "$work/build"
meson install -C "$work/build" --destdir "$work/package"
version="$(meson introspect "$work/build" --projectinfo | python3 -c 'import json, sys; print(json.load(sys.stdin)["version"])')"
mkdir -p "$work/package/DEBIAN" "$output"
cat > "$work/package/DEBIAN/control" <<EOF
Package: myapp
Version: $version
Architecture: all
Maintainer: MyApp maintainers <rokpolar@users.noreply.github.com>
Depends: python3, python3-gi, python3-gi-cairo, gir1.2-gtk-4.0, gir1.2-adw-1, adb, gir1.2-gstreamer-1.0, gir1.2-gst-plugins-base-1.0, gstreamer1.0-pipewire, gstreamer1.0-plugins-base, gstreamer1.0-plugins-good, gstreamer1.0-plugins-bad, gstreamer1.0-plugins-ugly, gstreamer1.0-x, libxtst6, x11-xserver-utils
Description: Otter USB display host for Android tablets
EOF
dpkg-deb --root-owner-group --build "$work/package" "$output/myapp_${version}_all.deb"
