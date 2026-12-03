"""Core domain models, ports, and errors for the Otter sidecar host."""

from .errors import SetupRequired
from .model import RESOLUTIONS, TITLES, Options, Rect, Video, adjacent
from .ports import DisplayBackend, TransportConnection

__all__ = [
    "DisplayBackend",
    "Options",
    "RESOLUTIONS",
    "Rect",
    "SetupRequired",
    "TITLES",
    "TransportConnection",
    "Video",
    "adjacent",
]
