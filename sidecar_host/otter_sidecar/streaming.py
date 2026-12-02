"""Resources and video packetization for a single USB connection.

The controller owns user cancellation. A running session has its own stop flag
for I/O failures, so cleanup never needs to clear a user's cancellation event.
"""

import sys
import threading
import time

from .i18n import _
from .protocol import (
    CAPS_EXTENDED,
    CAPS_GESTURES,
    CAPS_INPUT,
    GESTURE,
    HELLO,
    HOST_LINUX,
    HOST_WINDOWS,
    TOUCH,
    Gesture,
    Hello,
    Touch,
    caps,
    config,
    frame,
    read_packet,
)


class VideoSender:
    def __init__(self, sock, video, emit, started, first_frame, capabilities=b""):
        self.sock = sock
        # Sent once, together with the first CONFIG, so the tablet learns it before any frame.
        self.capabilities = capabilities
        self.video = video
        self.emit = emit
        self.started = started
        self.first_frame = first_frame
        self.sps = self.pps = self.sent_sets = None
        self.frames_sent = 0
        self.last_report = time.monotonic()

    def send(self, nals):
        for nal in nals:
            kind = nal[0] & 31
            if kind == 7:
                self.sps = nal
            elif kind == 8:
                self.pps = nal

        if not any(nal[0] & 31 in (1, 5) for nal in nals):
            return
        keyframe = any(nal[0] & 31 == 5 for nal in nals)
        parameter_sets = (self.sps, self.pps)
        if self.sps and self.pps and keyframe and parameter_sets != self.sent_sets:
            self.sock.sendall(self.capabilities + config(self.sps, self.pps, self.video))
            self.capabilities = b""
            self.sent_sets = parameter_sets
        if not self.sent_sets:
            return

        now = time.monotonic()
        self.sock.sendall(frame(nals, int((now - self.started) * 1_000_000)))
        self.frames_sent += 1
        self._report(time.monotonic())

    def _report(self, now):
        if self.first_frame.is_set() and now - self.last_report < 2:
            return
        self.first_frame.set()
        video = self.video
        self.emit(
            "streaming",
            _("{width}×{height} · {fps} fps · {bitrate} Mbps").format(
                width=video.width, height=video.height, fps=video.fps, bitrate=video.bitrate
            ),
            width=video.width,
            height=video.height,
            fps=video.fps,
            bitrate=video.bitrate,
            measuredFps=round(self.frames_sent / max(0.001, now - self.last_report)),
            elapsed=round(now - self.started, 3),
        )
        self.last_report = now
        self.frames_sent = 0


class StreamingSession:
    FIRST_FRAME_TIMEOUT = 18

    def __init__(self, options, cancel, emit, connection_factory, backend_factory):
        self.options = options
        self.cancel = cancel
        self.emit = emit
        self.connection_factory = connection_factory
        self.backend_factory = backend_factory
        self.stop = threading.Event()
        self.watch_done = threading.Event()
        self.first_frame = threading.Event()
        self.failure_lock = threading.Lock()
        self.failure = None
        self.ready_time = None
        self.connection = self.capture = None
        self.reader = self.watchdog = None

    def interrupt(self):
        if self.connection:
            self.connection.interrupt()

    def run(self):
        started = time.monotonic()
        try:
            self.connection = self.connection_factory(self.options.serial)
            self.watchdog = threading.Thread(target=self._watch, name="SidecarCancel", daemon=True)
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
                target=self._receive, args=(sock,), name="SidecarInput", daemon=True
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

    def _capabilities(self):
        # Windows and Ubuntu inject pointer input only: no pressure or tilt.
        flags = (CAPS_EXTENDED if self.options.mode == "extend" else 0) | (
            CAPS_INPUT | CAPS_GESTURES if self.options.input_enabled else 0
        )
        return caps(HOST_WINDOWS if sys.platform == "win32" else HOST_LINUX, flags)

    def _handshake(self, sock):
        self.emit("preparing", _("Matching display settings with the tablet…"))
        kind, body = read_packet(sock, self.stop, time.monotonic() + 6)
        if kind != HELLO:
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

    def _cancelled(self):
        return self.cancel.is_set() or self.stop.is_set()

    def _fail(self, error):
        with self.failure_lock:
            if self.failure is None:
                self.failure = error
        self.stop.set()

    def _raise_failure(self):
        with self.failure_lock:
            error = self.failure
        if error is not None:
            raise error

    def _watch(self):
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

    def _receive(self, sock):
        input_active = self.options.input_enabled
        try:
            while not self._cancelled():
                kind, body = read_packet(sock, self.stop)
                if kind not in (TOUCH, GESTURE) or not input_active:
                    continue
                try:
                    if kind == TOUCH:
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

    def _close(self):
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
