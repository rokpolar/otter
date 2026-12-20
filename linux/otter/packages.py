"""Ubuntu packages the app needs at runtime: the .deb's Depends and the in-app install hint."""

RUNTIME_PACKAGES = (
    "python3",
    "iproute2",
    "openssl",
    "gir1.2-secret-1",
    "python3-qrcode",
    "python3-zeroconf",
    "python3-gi",
    "python3-gi-cairo",
    "gir1.2-gtk-4.0",
    "gir1.2-adw-1",
    "adb",
    "gir1.2-gstreamer-1.0",
    "gir1.2-gst-plugins-base-1.0",
    "gstreamer1.0-pipewire",
    "gstreamer1.0-plugins-base",
    "gstreamer1.0-plugins-good",
    "gstreamer1.0-plugins-bad",
    "gstreamer1.0-plugins-ugly",
    "gstreamer1.0-x",
    "libxtst6",
    "x11-xserver-utils",
)

INSTALL_COMMAND = "sudo apt install " + " ".join(RUNTIME_PACKAGES)
