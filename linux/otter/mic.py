"""Whether Ubuntu's virtual microphone can work here, and what the windows say about it. There is
nothing to prepare: PipeWire makes it without an administrator. No GTK, so it runs anywhere."""

from enum import Enum, auto

from otter_sidecar.backends import pipewire
from otter_sidecar.backends.gstreamer import load_gstreamer
from otter_sidecar.i18n import _


class Setup(Enum):
    READY = auto()
    NOT_RUNNING = auto()
    NO_PLUGINS = auto()


def inspect(connect=pipewire.connect_daemon, gstreamer=load_gstreamer) -> Setup:
    daemon = connect()
    if not daemon:
        return Setup.NOT_RUNNING
    daemon.close()
    Gst = gstreamer()
    return Setup.READY if Gst and pipewire.has_plugins(Gst) else Setup.NO_PLUGINS


def setup_note(setup: Setup) -> str:
    return {
        Setup.READY: _(
            "Ready. Turn the microphone on from the tablet, then pick “{device}” in an app. With headphones, it doesn't pick up this PC's sound."
        ),
        Setup.NOT_RUNNING: _(
            "PipeWire isn't running, and the virtual microphone needs it. Start it, then reconnect the tablet."
        ),
        Setup.NO_PLUGINS: _(
            "GStreamer can't make a virtual microphone. Install the packages listed below, then reconnect the tablet."
        ),
    }[setup].format(device=pipewire.DEVICE_LABEL)


def mic_note(mic: dict) -> str:
    """What the main window says about the tablet's microphone while the tablet is connected."""
    state = mic.get("state")
    if state == "active":
        return _("Tablet microphone on: “{device}”").format(device=mic["device"])
    if state == "starting":
        return _("Starting the tablet microphone…")
    if state == "error":
        return _("The tablet microphone stopped. {detail}").format(detail=mic["detail"])
    if state == "stopped" and mic.get("reason") == 2:
        return _("The tablet microphone stopped. Another app on the tablet took it.")
    return _("Tablet microphone off") if state else ""
