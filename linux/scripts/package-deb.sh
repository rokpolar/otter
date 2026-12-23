#!/bin/bash
set -euo pipefail
# The launcher keeps the python3 Meson finds: Ubuntu's own, never an active virtualenv's.
export PATH="/usr/bin:/bin:$PATH"
linux_dir="$(cd "$(dirname "$0")/.." && pwd)"
output="${1:-$linux_dir/build}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
meson setup "$work/build" "$linux_dir" --prefix=/usr -Dpython.bytecompile=-1 -Dpython.purelibdir=lib/python3/dist-packages
meson compile -C "$work/build"
meson install -C "$work/build" --destdir "$work/package"
depends="$(python3 -c 'import runpy, sys; print(", ".join(runpy.run_path(sys.argv[1])["RUNTIME_PACKAGES"]))' "$linux_dir/otter/packages.py")"
version="$(meson introspect "$work/build" --projectinfo | python3 -c 'import json, sys; print(json.load(sys.stdin)["version"])')"
mkdir -p "$work/package/DEBIAN" "$output"
cat > "$work/package/DEBIAN/control" <<EOF
Package: otter
Version: $version
Architecture: all
Maintainer: Otter maintainers <rokpolar@users.noreply.github.com>
Depends: $depends
Description: Otter USB and Wi-Fi display host for Android tablets
EOF
install -m 755 "$linux_dir/debian/postrm" "$work/package/DEBIAN/postrm"
dpkg-deb --root-owner-group --build "$work/package" "$output/otter_${version}_all.deb"
