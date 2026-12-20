"""Resources, input dispatch, and video packetization for a single USB connection.

The controller owns user cancellation. A running session has its own stop flag
for I/O failures, so cleanup never needs to clear a user's cancellation event.
"""

import sys
import threading
import time

from ..i18n import _
from ..protocol.packets import (
    CapsFlag,
    Gesture,
    Hello,
    HostOs,
    PacketType,
    Touch,
    caps,
    read_packet,
)
from .video_sender import VideoSender


class StreamingSession:
    """Coordinates transport handshake, backend capture, and bidirectional input for one connection."""

    FIRST_FRAME_TIMEOUT = 18

    def __init__(self, options, cancel: threading.Event, emit, connection_factory, backend_factory):
        self.options = options
        self.cancel = cancel
        self.emit = emit
        self.connection_factory = connection_factory
        self.backend_factory = backend_factory
        self.stop = threading.Event()
        self.watch_done = threading.Event()
        self.first_frame = threading.Event()
        self.failure_lock = threading.Lock()
        self.failure: Exception | None = None
        self.ready_time: float | None = None
        self.connection = None
        self.capture = None
        self.reader: threading.Thread | None = None
        self.watchdog: threading.Thread | None = None

    def interrupt(self) -> None:
        if self.connection:
            self.connection.interrupt()

    def run(self) -> None:
        started = time.monotonic()
        try:
            self.connection = self.connection_factory(self.options.serial)
            self.watchdog = threading.Thread(target=self._watch, name="OtterCancel", daemon=True)
            self.watchdog.start()
            sock = self.connection.connect(self.stop, self.emit)
            if self._cancelled():
                return
            video = self._handshake(sock)
            self.capture = self.backend_factory(self.options, video, self.stop, self.emit)
            video = self.capture.prepare()
            if self._cancelled():
                return
            self.ready_time = time.monotonic()
            self.emit("preparing", _("Preparing screen capture and video…"))
            self.reader = threading.Thread(
                target=self._receive_input, args=(sock,), name="OtterInput", daemon=True
            )
            self.reader.start()
            sender = VideoSender(
                sock, video, self.emit, started, self.first_frame, self._capabilities()
            )
            for nals in self.capture.frames():
                if self._cancelled():
                    break
                sender.send(nals)
            self._raise_failure()
        except Exception:
            self._raise_failure()
            raise
        finally:
            self._close()

    def _capabilities(self) -> bytes:
        # Windows and Ubuntu inject pointer input only: no pressure or tilt.
        flags = CapsFlag.EXTENDED if self.options.mode == "extend" else CapsFlag.NONE
        if self.options.input_enabled:
            flags |= CapsFlag.INPUT | CapsFlag.GESTURES
        host_os = HostOs.WINDOWS if sys.platform == "win32" else HostOs.LINUX
        return caps(host_os, flags)

    def _handshake(self, sock):
        self.emit("preparing", _("Matching display settings with the tablet…"))
        kind, body = read_packet(sock, self.stop, time.monotonic() + 6)
        if kind != PacketType.HELLO:
            raise ValueError(_("Didn't receive the tablet's connection settings."))
        video = self.options.resolve(Hello.parse(body))
        self.connection.verify()
        detail = (
            _("Preparing the extended display…")
            if self.options.mode == "extend"
            else _("Preparing the computer screen…")
        )
        self.emit("preparing", detail)
        return video

    def _cancelled(self) -> bool:
        return self.cancel.is_set() or self.stop.is_set()

    def _fail(self, error: Exception) -> None:
        with self.failure_lock:
            if self.failure is None:
                self.failure = error
        self.stop.set()

    def _raise_failure(self) -> None:
        with self.failure_lock:
            error = self.failure
        if error is not None:
            raise error

    def _watch(self) -> None:
        while not self.watch_done.wait(0.1):
            if self.ready_time and not self.first_frame.is_set():
                if time.monotonic() - self.ready_time > self.FIRST_FRAME_TIMEOUT:
                    self._fail(
                        TimeoutError(
                            _("Timed out preparing the first frame. Check the capture settings.")
                        )
                    )
            if self._cancelled():
                self.stop.set()
                self.interrupt()
                if self.capture:
                    try:
                        self.capture.interrupt()
                    except Exception:
                        pass
                return

    def _receive_input(self, sock) -> None:
        input_active = self.options.input_enabled
        try:
            while not self._cancelled():
                kind, body = read_packet(sock, self.stop)
                if kind not in (PacketType.TOUCH, PacketType.GESTURE) or not input_active:
                    continue
                try:
                    if kind == PacketType.TOUCH:
                        self.capture.touch(Touch.parse(body))
                    else:
                        self.capture.gesture(Gesture.parse(body))
                except Exception as error:
                    input_active = False
                    self.capture.cancel_input()
                    self.emit(
                        "streaming" if self.first_frame.is_set() else "preparing",
                        _("Touch input stopped. Video sharing continues. {detail}").format(
                            detail=error
                        ),
                    )
        except Exception as error:
            if not self._cancelled():
                self._fail(error)

    def _close(self) -> None:
        self.stop.set()
        self.interrupt()
        if self.reader:
            self.reader.join(timeout=2)
        self.watch_done.set()
        if self.watchdog:
            self.watchdog.join(timeout=3)
        try:
            if self.capture:
                self.capture.close()
        finally:
            if self.connection:
                self.connection.close()
