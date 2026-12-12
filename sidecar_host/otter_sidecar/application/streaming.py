"""Resources, input dispatch, and video packetization for a single tablet connection.

The controller owns user cancellation. A running session has its own stop flag
for I/O failures, so cleanup never needs to clear a user's cancellation event.
"""

import sys
import threading
import time

from ..i18n import _
from ..network import contract as c
from ..network.stream import Health, SerializedOutput, WifiWriter
from ..protocol.packets import (
    CapsFlag,
    Gesture,
    Hello,
    HostOs,
    PacketType,
    Touch,
    caps,
    config,
    frame,
    packet,
    read_packet,
)
from ..transport.adb import AdbConnection
from ..transport.wifi import wifi_unavailable

NAL_TYPE_NON_IDR = 1
NAL_TYPE_IDR = 5
NAL_TYPE_SPS = 7
NAL_TYPE_PPS = 8


class VideoSender:
    """Tracks H.264 parameter sets and emits CAPS, CONFIG, and FRAME packets with throughput stats."""

    def __init__(
        self,
        sock,
        video,
        emit,
        started: float,
        first_frame: threading.Event,
        capabilities: bytes = b"",
    ):
        self.sock = sock
        # Sent once, together with the first CONFIG, so the tablet learns it before any frame.
        self.capabilities = capabilities
        self.video = video
        self.emit = emit
        self.started = started
        self.first_frame = first_frame
        self.sps: bytes | None = None
        self.pps: bytes | None = None
        self.sent_sets: tuple[bytes, bytes] | None = None
        self.frames_sent = 0
        self.last_report = time.monotonic()

    def send(self, nals: list[bytes]) -> None:
        for nal in nals:
            kind = nal[0] & 31
            if kind == NAL_TYPE_SPS:
                self.sps = nal
            elif kind == NAL_TYPE_PPS:
                self.pps = nal

        if not any((nal[0] & 31) in (NAL_TYPE_NON_IDR, NAL_TYPE_IDR) for nal in nals):
            return
        is_keyframe = any((nal[0] & 31) == NAL_TYPE_IDR for nal in nals)
        if self.sps and self.pps and is_keyframe and (self.sps, self.pps) != self.sent_sets:
            parameter_sets = (self.sps, self.pps)
            self.sock.sendall(self.capabilities + config(self.sps, self.pps, self.video))
            self.capabilities = b""
            self.sent_sets = parameter_sets
        if not self.sent_sets:
            return

        now = time.monotonic()
        self.sock.sendall(frame(nals, int((now - self.started) * 1_000_000)))
        self.frames_sent += 1
        self._report(time.monotonic())

    def _report(self, now: float) -> None:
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
    """Coordinates transport handshake, backend capture, and bidirectional input for one connection."""

    FIRST_FRAME_TIMEOUT = 18

    def __init__(
        self,
        options,
        cancel: threading.Event,
        emit,
        connection_factory,
        backend_factory,
        wifi_connection_factory=wifi_unavailable,
        wifi=None,
    ):
        self.wifi = wifi
        self.writer = None
        self.usb_pairing = False
        self.input_ready = False
        self.options = options
        self.cancel = cancel
        self.emit = emit
        self.connection_factory = connection_factory
        self.wifi_connection_factory = wifi_connection_factory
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
            self.connection = self._create_connection()
            self.watchdog = threading.Thread(target=self._watch, name="OtterCancel", daemon=True)
            self.watchdog.start()
            sock = self.connection.connect(self.stop, self.emit)
            if self._cancelled():
                return
            video = self._handshake(sock)
            self.output = SerializedOutput(sock)
            self.usb_pairing = bool(
                self.wifi
                and isinstance(self.connection, AdbConnection)
                and not self.options.transport.is_wifi
            )
            if self.options.transport.is_wifi:
                self.health = Health(getattr(self.connection, "features", 0), time.monotonic())
                self.writer = WifiWriter(self.output, self.health, self.stop, self._fail)
                self._start_reader(sock)
            self.capture = self.backend_factory(self.options, video, self.stop, self.emit)
            video = self.capture.prepare()
            if self._cancelled():
                return
            self.ready_time = time.monotonic()
            self.emit("preparing", _("Preparing screen capture and video…"))
            self.input_ready = True
            if not self.reader:
                self._start_reader(sock)
            sender = VideoSender(
                self.output,
                video,
                self._video_event,
                started,
                self.first_frame,
                self._capabilities(),
            )
            for nals in self.capture.frames():
                if self._cancelled():
                    break
                if self.writer:
                    self.writer.submit(
                        sender,
                        nals,
                        getattr(getattr(self.capture, "gst", None), "force_keyframe", None),
                    )
                else:
                    sender.send(nals)
            self._raise_failure()
        except Exception:
            self._raise_failure()
            raise
        finally:
            self._close()

    def _video_event(self, state, detail, **values):
        if self.writer:
            values.update(self.health.snapshot())
        self.emit(state, detail, **values)

    def _start_reader(self, sock):
        self.reader = threading.Thread(
            target=self._receive_input, args=(sock,), name="OtterInput", daemon=True
        )
        self.reader.start()

    def provision(self, body):
        if self.usb_pairing and not self._cancelled():
            self.output.sendall(packet(c.WIFI_PROVISION, body))

    def _create_connection(self):
        """USB factories keep their 1.2.0 signature (the serial); Wi-Fi gets its own config."""
        transport = self.options.transport
        if transport.is_wifi:
            return self.wifi_connection_factory(transport)
        return self.connection_factory(self.options.serial)

    def _capabilities(self) -> bytes:
        # Windows and Ubuntu inject pointer input only: no pressure or tilt.
        flags = CapsFlag.EXTENDED if self.options.mode == "extend" else CapsFlag.NONE
        if self.options.input_enabled:
            flags |= CapsFlag.INPUT | CapsFlag.GESTURES
        if self.usb_pairing:
            flags |= CapsFlag.WIFI_PAIRING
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
            if self.writer:
                try:
                    self.writer.control(self.health.tick(time.monotonic()))
                except (TimeoutError, ConnectionError):
                    self._fail(ConnectionError(_("Wi-Fi stopped responding. Reconnecting…")))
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
                if self._cancelled():
                    return
                if self.writer and kind in (c.PING, c.PONG, c.RECV_REPORT):
                    self.writer.control(self.health.receive(kind, body, time.monotonic()))
                if self.usb_pairing and kind in (c.WIFI_OFFER, c.WIFI_PROVISION_RESULT):
                    control = c.parse_control(kind, body)
                    if control and kind == c.WIFI_OFFER:
                        self.wifi.offer(self, control["label"])
                    elif control:
                        self.wifi.result(self, control)
                if (
                    not self.input_ready
                    or kind not in (PacketType.TOUCH, PacketType.GESTURE)
                    or not input_active
                ):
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
        if self.writer:
            self.writer.close()
        if self.reader:
            self.reader.join(timeout=2)
        if self.usb_pairing:
            self.wifi.end_usb(self)
        self.watch_done.set()
        if self.watchdog:
            self.watchdog.join(timeout=3)
        try:
            if self.capture:
                self.capture.close()
        finally:
            if self.connection:
                self.connection.close()
