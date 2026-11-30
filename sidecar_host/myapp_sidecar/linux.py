"""Select the Linux backend without importing desktop dependencies on other OSes."""

import os


def backend(options, video, stop, emit):
    if os.environ.get("XDG_SESSION_TYPE") == "wayland":
        from .gnome import Gnome

        return Gnome(options, video, stop, emit)
    from .x11 import X11

    return X11(options, video, stop, emit)
