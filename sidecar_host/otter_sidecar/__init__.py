"""USB Android display host shared by the Windows and Ubuntu shells.

macOS keeps its native ScreenCaptureKit/VideoToolbox host. All hosts speak the
same version 1 protocol to the Android receiver.
"""

from .application.controller import HostController
from .domain.errors import SetupRequired
from .domain.model import Options, Rect, Video

__all__ = [
    "HostController",
    "Options",
    "Rect",
    "SetupRequired",
    "Video",
]
