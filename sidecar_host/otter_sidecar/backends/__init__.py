"""Platform backend factory selecting Windows, GNOME Wayland, or X11 lazily."""

import os

from ..domain.ports import DisplayBackend


def create_linux_backend(options, video, stop, emit) -> DisplayBackend:
    if os.environ.get("XDG_SESSION_TYPE") == "wayland":
        from .gnome import GnomeBackend

        return GnomeBackend(options, video, stop, emit)
    from .x11 import X11Backend

    return X11Backend(options, video, stop, emit)


def create_platform_backend(options, video, stop, emit) -> DisplayBackend:
    if os.name == "nt":
        from .windows import WindowsBackend

        return WindowsBackend(options, video, stop, emit)
    return create_linux_backend(options, video, stop, emit)


__all__ = [
    "create_linux_backend",
    "create_platform_backend",
]
