"""Getting Ubuntu's virtual camera ready. The administrator prompt appears only when the user asks for
it in Settings; everything else here just looks. No GTK, so it runs anywhere."""

import os
import stat
import subprocess
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path

from otter_sidecar.backends import v4l2
from otter_sidecar.i18n import _

# Fixed places, so nobody can point the administrator prompt at another program.
HELPERS = ("/usr/libexec/otter/prepare-camera", "/usr/local/libexec/otter/prepare-camera")
PERSISTED = Path("/etc/modules-load.d/otter-camera.conf")
MODULE = Path("/sys/module/v4l2loopback")
TIMEOUT = 120  # Long enough to type a password.


class Setup(Enum):
    READY = auto()
    NEEDED = auto()
    BUSY = auto()
    NO_PLUGINS = auto()


@dataclass(frozen=True)
class CameraSetup:
    state: Setup
    device: str = ""
    persisted: bool = False


def inspect(find=v4l2.find_device, gstreamer=v4l2.load_gstreamer) -> CameraSetup:
    persisted = PERSISTED.exists()
    device = find()
    if not device:
        return CameraSetup(Setup.BUSY if MODULE.exists() else Setup.NEEDED, persisted=persisted)
    Gst = gstreamer()
    usable = Gst and all(map(Gst.ElementFactory.find, v4l2.ELEMENTS)) and v4l2.find_decoder(Gst)
    return CameraSetup(Setup.READY if usable else Setup.NO_PLUGINS, device.label, persisted)


def helper(candidates=HELPERS, owner: int = 0) -> str | None:
    """The installed helper, if only root can change it."""
    for path in candidates:
        try:
            info = os.stat(path)
        except OSError:
            continue
        if info.st_uid == owner and not info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            return path
    return None


def run_helper(*arguments: str, find=helper, run=subprocess.run) -> str:
    """Asks for an administrator and runs the helper. Returns what went wrong, or ""."""
    path = find()
    if not path:
        return _("Install Otter from the .deb to prepare the camera here.")
    try:
        code = run(
            ["pkexec", path, *arguments],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=TIMEOUT,
        ).returncode
    except FileNotFoundError:
        return _("Install the pkexec package, then try again.")
    except (OSError, subprocess.TimeoutExpired):
        return _("Couldn't prepare the camera. Try again.")
    if code == 0:
        return ""
    if code in (126, 127):
        return _("The administrator password wasn't confirmed.")
    if code == 3:
        return _(
            "This kernel has no v4l2loopback module. Install the linux-modules-v4l2loopback-generic package for your kernel and restart. See the Ubuntu setup guide."
        )
    if code == 4:
        return _(
            "Ubuntu refused the v4l2loopback module. Use the signed module from Ubuntu instead of a DKMS build. See the Ubuntu setup guide."
        )
    return _("Couldn't prepare the camera. Try again.")


def setup_note(setup: CameraSetup) -> str:
    return {
        Setup.READY: _(
            "Ready. Turn the camera on from the tablet, then pick “{device}” in an app."
        ),
        Setup.NEEDED: _(
            "Adds a virtual camera to this PC. Ubuntu asks for an administrator password."
        ),
        Setup.BUSY: _(
            "Another app is using the virtual camera or set it up for itself. Close that app, then try again."
        ),
        Setup.NO_PLUGINS: _("GStreamer has no H.264 decoder. Install the packages listed below."),
    }[setup.state].format(device=setup.device)


def camera_note(camera: dict) -> str:
    """What the main window says about the tablet's camera while the tablet is connected."""
    state = camera.get("state")
    if state == "active":
        return _("Tablet camera on: “{device}”, {width}×{height}, {fps} fps").format(**camera)
    if state == "starting":
        return _("Starting the tablet camera…")
    if state == "error":
        return _("The tablet camera stopped. {detail}").format(detail=camera["detail"])
    if state == "stopped" and camera.get("reason") == 2:
        return _("The tablet camera stopped. Another app on the tablet took it.")
    if state == "stopped" and camera.get("reason") == 3:
        return _("The tablet camera stopped because the tablet is hot.")
    return _("Tablet camera off") if state else ""
