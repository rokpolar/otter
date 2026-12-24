"""Platform backend factory selecting Windows, GNOME Wayland, or X11 lazily."""

import os
import sys

from ..domain.ports import CameraSink, DisplayBackend, MicSink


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


def create_virtual_monitor():
    """The monitor Otter turns on and off itself, or None where the system makes one."""
    if os.name != "nt":
        return None
    from .virtual_monitor import VIRTUAL_MONITOR

    return VIRTUAL_MONITOR


def create_camera_sink() -> CameraSink | None:
    """The virtual camera for this session, or None where there isn't a usable one."""
    if not sys.platform.startswith("linux"):
        return None
    from .v4l2 import V4l2CameraSink

    return V4l2CameraSink.available()


def create_mic_sink() -> MicSink | None:
    """The virtual microphone for this session, or None where there can't be one."""
    if not sys.platform.startswith("linux"):
        return None
    from .pipewire import PipeWireMicSink

    return PipeWireMicSink.available()


__all__ = [
    "create_camera_sink",
    "create_linux_backend",
    "create_mic_sink",
    "create_platform_backend",
    "create_virtual_monitor",
]
