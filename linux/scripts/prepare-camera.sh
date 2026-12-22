#!/bin/sh
# Gives Ubuntu a virtual camera for Otter. Installed root-owned as <libexecdir>/otter/prepare-camera
# and run through pkexec, only when the user presses the button in Otter's settings.
#
#   prepare-camera            load v4l2loopback now, unless it is already loaded
#   prepare-camera --persist  the same, and again after every restart
#   prepare-camera --forget   stop doing it after a restart
#
# It never unloads the module, which OBS or another app may be using, and never installs packages or
# touches Secure Boot. Exit codes, read by linux/otter/camera.py (126 and 127 are pkexec's own):
#   0 done, 2 wrong use, 3 this kernel has no v4l2loopback, 4 the kernel refused it
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
umask 022

# Overridden only by the tests, which don't run as root.
root=
if [ "$(id -u)" -ne 0 ]; then
    root="${OTTER_TEST_ROOT:-}"
    if [ -z "$root" ]; then
        echo "prepare-camera has to run as root: use the button in Otter's settings." >&2
        exit 2
    fi
    PATH="$root/bin:$PATH"
fi
load_file="$root/etc/modules-load.d/otter-camera.conf"
options_file="$root/etc/modprobe.d/otter-camera.conf"

[ "$#" -le 1 ] || exit 2
case "${1:-}" in
    '' | --persist) ;;
    --forget)
        rm -f "$load_file" "$options_file"
        exit 0
        ;;
    *) exit 2 ;;
esac

if [ ! -d "$root/sys/module/v4l2loopback" ]; then
    modinfo v4l2loopback >/dev/null 2>&1 || exit 3
    # Chrome lists the camera only with exclusive_caps=1.
    modprobe v4l2loopback exclusive_caps=1 card_label="Otter Camera" || exit 4
    # udev then lets the signed-in user open the device.
    udevadm settle --timeout=5 || true
fi

if [ "${1:-}" = --persist ]; then
    mkdir -p "$root/etc/modules-load.d" "$root/etc/modprobe.d"
    echo 'v4l2loopback' > "$load_file"
    echo 'options v4l2loopback exclusive_caps=1 card_label="Otter Camera"' > "$options_file"
fi
