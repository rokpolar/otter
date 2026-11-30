#!/usr/bin/env bash
set -euo pipefail
export XDG_RUNTIME_DIR
XDG_RUNTIME_DIR="$(mktemp -d)"
chmod 700 "$XDG_RUNTIME_DIR"
export XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=GNOME LIBGL_ALWAYS_SOFTWARE=1
cleanup() {
    kill "${myapp_mutter_pid:-}" "${myapp_wireplumber_pid:-}" "${myapp_pipewire_pid:-}" 2>/dev/null || true
    rm -rf "$XDG_RUNTIME_DIR"
}
trap cleanup EXIT
pipewire > /tmp/myapp-pipewire.log 2>&1 &
myapp_pipewire_pid=$!
wireplumber > /tmp/myapp-wireplumber.log 2>&1 &
myapp_wireplumber_pid=$!
mutter --headless --wayland --no-x11 --virtual-monitor=1280x800 > /tmp/myapp-mutter.log 2>&1 &
myapp_mutter_pid=$!
for myapp_attempt in {1..30}; do
    if gdbus introspect --session --dest org.gnome.Mutter.ScreenCast --object-path /org/gnome/Mutter/ScreenCast >/dev/null 2>&1; then
        break
    fi
    if ! kill -0 "$myapp_mutter_pid" 2>/dev/null; then
        cat /tmp/myapp-mutter.log
        exit 1
    fi
    sleep 1
done
MYAPP_TEST_GNOME=1 PYTHONPATH=sidecar_host /usr/bin/python3 -m unittest discover -s sidecar_host/tests -p test_gnome.py -v || {
    cat /tmp/myapp-mutter.log /tmp/myapp-pipewire.log /tmp/myapp-wireplumber.log
    exit 1
}
