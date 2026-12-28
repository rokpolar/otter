"""Ports (interfaces) implemented by USB transports and OS display/input backends."""

import socket
import threading
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator

from ..protocol.camera import CameraStart
from ..protocol.mic import MicStart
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

    @property
    def supports_pen(self) -> bool:
        """Whether pen pressure and tilt reach apps. Known once `prepare` returns."""
        return False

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


class SinkError(RuntimeError):
    """A virtual camera or microphone can't go on. Ends its stream, never the display session."""

    def __init__(self, failure: int, detail: str):
        super().__init__(detail)
        self.failure = failure


class CameraSinkError(SinkError):
    """`failure` is a CameraFailure."""


class MicSinkError(SinkError):
    """`failure` is a MicFailure."""


class CameraSink(ABC):
    """A virtual camera that apps on this computer can pick. Used by one worker thread."""

    @property
    @abstractmethod
    def label(self) -> str:
        """The name apps show for the camera."""

    @abstractmethod
    def open(self, start: CameraStart) -> None:
        """Takes the camera and gets ready to decode, or raises CameraSinkError."""

    @abstractmethod
    def write(self, nals: tuple[bytes, ...]) -> bool:
        """Queues one access unit without blocking. False: not taken, go on from the next IDR."""

    @abstractmethod
    def poll(self) -> bool:
        """Whether a picture has reached the camera. Raises CameraSinkError once decoding or the
        device failed."""

    @abstractmethod
    def close(self) -> None:
        """Lets go of the camera at once. Safe to repeat."""


class MicSink(ABC):
    """A virtual microphone that apps on this computer can pick. Used by one worker thread."""

    @property
    @abstractmethod
    def label(self) -> str:
        """The name apps show for the microphone."""

    @abstractmethod
    def open(self, start: MicStart) -> None:
        """Makes the microphone appear, or raises MicSinkError."""

    @abstractmethod
    def write(self, pcm: bytes, gap: bool) -> None:
        """Queues one packet of sound without blocking. `gap`: some is missing before it."""

    @abstractmethod
    def poll(self) -> bool:
        """Whether sound has reached the microphone. Raises MicSinkError once it failed. Called
        every 10 ms, so that apps get silence when the tablet sends nothing."""

    @abstractmethod
    def close(self) -> None:
        """Makes the microphone disappear at once. Safe to repeat."""
