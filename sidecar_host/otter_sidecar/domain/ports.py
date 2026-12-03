"""Ports (interfaces) implemented by USB transports and OS display/input backends."""

import socket
import threading
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator

from ..protocol.packets import Gesture, Touch
from .model import Video

EmitCallback = Callable[..., None]


class TransportConnection(ABC):
    """Lifecycle contract for connecting to the Android receiver over USB."""

    @abstractmethod
    def connect(self, stop: threading.Event, emit: EmitCallback) -> socket.socket:
        """Blocks until a verified receiver connection is open or `stop` is set."""

    @abstractmethod
    def verify(self) -> None:
        """Confirms the live session socket is owned by the trusted Otter receiver."""

    @abstractmethod
    def interrupt(self) -> None:
        """Unblocks any pending socket I/O without tearing down external resources yet."""

    @abstractmethod
    def close(self) -> None:
        """Closes sockets and cleans up port forwards."""


class DisplayBackend(ABC):
    """Strategy contract for OS display arrangement, H.264 screen capture, and pointer input."""

    @abstractmethod
    def prepare(self) -> Video:
        """Arranges the virtual or mirrored display and returns the negotiated Video dimensions."""

    @abstractmethod
    def frames(self) -> Iterator[list[bytes]]:
        """Yields H.264 access units (each a list of raw NAL byte strings) until stopped."""

    @abstractmethod
    def touch(self, touch: Touch) -> None:
        """Injects a pointer motion/button event from a tablet TOUCH packet."""

    @abstractmethod
    def gesture(self, gesture: Gesture) -> None:
        """Injects a scroll or secondary-click event from a tablet GESTURE packet."""

    @abstractmethod
    def cancel_input(self) -> None:
        """Releases any held pointer button when input or the session ends."""

    @abstractmethod
    def interrupt(self) -> None:
        """Signals the active capture pipeline/process to stop immediately."""

    @abstractmethod
    def close(self) -> None:
        """Stops capture, cancels held input, and restores temporary display layouts."""
