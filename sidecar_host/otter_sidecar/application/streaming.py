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
from ..protocol.camera import CAMERA_PACKETS
from ..protocol.mic import MIC_PACKETS
from ..protocol.packets import (
    CapsFlag,
    Gesture,
    Hello,
    HostOs,
    PacketType,
    Touch,
    caps,
    packet,
    read_packet,
)
from ..transport.adb import AdbConnection
from ..transport.wifi import wifi_unavailable
from .camera import CameraReceiver
from .mic import MicReceiver
from .video_sender import VideoSender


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
        camera_factory=lambda: None,
        camera_event=lambda status: None,
        mic_factory=lambda: None,
        mic_event=lambda status: None,
    ):
        self.wifi = wifi
        self.camera_factory = camera_factory
        self.camera_event = camera_event
        self.camera: CameraReceiver | None = None
        self.mic_factory = mic_factory
        self.mic_event = mic_event
        self.mic: MicReceiver | None = None
        self.writer = None
        self.usb_pairing = False
        self.input_ready = False
        self.resolution_note = ""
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
        self.previous_serial = ""
        self.connection = None
        self.capture = None
        self.reader: threading.Thread | None = None
        self.watchdog: threading.Thread | None = None

    def interrupt(self) -> None:
        if self.connection:
            self.connection.interrupt()

    def run(self) -> None:
        started = time.perf_counter()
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
                self.health = Health(getattr(self.connection, "features", 0), time.perf_counter())
                self.writer = WifiWriter(self.output, self.health, self.stop, self._fail)
                self._start_reader(sock)
            self.capture = self.backend_factory(self.options, video, self.stop, self.emit)
            video = self.capture.prepare()
            if self._cancelled():
                return
            self._open_camera()
            self._open_mic()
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
        if self.resolution_note:
            values["resolutionNote"] = self.resolution_note
        self.emit(state, detail, **values)

    def _open_camera(self) -> None:
        """Before CAPS, which says once per session whether the tablet may offer its camera."""
        try:
            sink = self.camera_factory()
        except Exception:
            return  # Sharing the screen doesn't depend on the camera.
        if sink:
            self.camera = CameraReceiver(
                sink, self._send_media_control, self.camera_event, self._congested
            )

    def _open_mic(self) -> None:
        """As with the camera, and independent of it."""
        try:
            sink = self.mic_factory()
        except Exception:
            return
        if sink:
            self.mic = MicReceiver(sink, self._send_media_control, self.mic_event)

    def _send_media_control(self, data: bytes) -> None:
        if self._cancelled():
            return
        if self.writer:
            # Leave room for heartbeats: a full control queue ends the session.
            if len(self.writer.controls) < 8:
                self.writer.control(data)
            return
        try:
            self.output.sendall(data)
        except OSError as error:
            # Not that stream's problem: a half-written packet leaves the connection unusable.
            self._fail(error)

    def _congested(self) -> bool:
        return bool(self.writer) and self.health.snapshot()["congested"]

    def _start_reader(self, sock):
        self.reader = threading.Thread(
            target=self._receive_input, args=(sock,), name="OtterInput", daemon=True
        )
        self.reader.start()

    def provision(self, body):
        if self.usb_pairing and not self._cancelled():
            try:
                self.output.sendall(packet(c.WIFI_PROVISION, body))
            except OSError as error:
                self._fail(error)
                raise

    def _create_connection(self):
        """USB factories keep their 1.2.0 signature (the serial); Wi-Fi gets its own config."""
        transport = self.options.transport
        if transport.is_wifi:
            return self.wifi_connection_factory(transport)
        connection = self.connection_factory(self.options.serial)
        if isinstance(connection, AdbConnection) and not self.options.serial:
            connection.serial = self.previous_serial
        return connection

    def _capabilities(self) -> bytes:
        flags = CapsFlag.EXTENDED if self.options.mode == "extend" else CapsFlag.NONE
        if self.options.input_enabled:
            flags |= CapsFlag.INPUT | CapsFlag.GESTURES
            # Only Windows can have a pen device. Elsewhere the pen is a plain pointer.
            if getattr(self.capture, "supports_pen", False):
                flags |= CapsFlag.PRESSURE | CapsFlag.TILT
        if self.usb_pairing:
            flags |= CapsFlag.WIFI_PAIRING
        if self.camera:
            flags |= CapsFlag.CAMERA
        if self.mic:
            flags |= CapsFlag.MIC
        host_os = HostOs.WINDOWS if sys.platform == "win32" else HostOs.LINUX
        return caps(host_os, flags)

    def _handshake(self, sock):
        self.emit("preparing", _("Matching display settings with the tablet…"))
        kind, body = read_packet(sock, self.stop, time.monotonic() + 6)
        if kind != PacketType.HELLO:
            raise ValueError(_("Didn't receive the tablet's connection settings."))
        hello = Hello.parse(body)
        video = self.options.resolve(hello)
        self.resolution_note = self.options.resolution_note(hello)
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
                    self.writer.control(self.health.tick(time.perf_counter()))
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
        warnings = 0
        input_active = self.options.input_enabled
        try:
            while not self._cancelled():
                kind, body = read_packet(sock, self.stop)
                if self._cancelled():
                    return
                if self.writer and kind in (c.PING, c.PONG, c.RECV_REPORT):
                    self.writer.control(self.health.receive(kind, body, time.perf_counter()))
                if self.usb_pairing and kind in (c.WIFI_OFFER, c.WIFI_PROVISION_RESULT):
                    control = c.parse_control(kind, body)
                    if control and kind == c.WIFI_OFFER:
                        self.wifi.offer(self, control["label"])
                    elif control:
                        self.wifi.result(self, control)
                if kind in CAMERA_PACKETS:
                    if self.camera:
                        self.camera.submit(kind, body)
                    continue
                if kind in MIC_PACKETS:
                    if self.mic:
                        self.mic.submit(kind, body)
                    continue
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
                    self.capture.cancel_input()
                    if isinstance(error, OSError):
                        if warnings < 3:
                            self.emit(
                                "streaming" if self.first_frame.is_set() else "preparing",
                                str(error),
                            )
                            warnings += 1
                        continue
                    input_active = False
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
        # First, so nothing below keeps the virtual devices open.
        for receiver in (self.mic, self.camera):
            if receiver:
                receiver.close()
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
