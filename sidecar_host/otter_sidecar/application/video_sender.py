import socket
import threading
import time

from ..domain.model import Video
from ..domain.ports import EmitCallback
from ..i18n import _
from ..protocol.packets import FramePacket, config


class VideoSender:
    def __init__(
        self,
        sock: socket.socket,
        video: Video,
        emit: EmitCallback,
        started: float,
        first_frame: threading.Event,
        capabilities: bytes = b"",
    ):
        self.sock = sock
        self.capabilities = capabilities
        self.video = video
        self.emit = emit
        self.started = started
        self.first_frame = first_frame
        self.sps: bytes | None = None
        self.pps: bytes | None = None
        self.sent_sets: tuple[bytes, bytes] | None = None
        self.frames_sent = 0
        self.last_report = time.perf_counter()

    def send(self, nals: list[bytes]) -> None:
        pts = max(0, int((time.perf_counter() - self.started) * 1_000_000))
        frame = FramePacket(nals, pts)
        self.sps = frame.sps or self.sps
        self.pps = frame.pps or self.pps
        if not frame.has_picture:
            return
        if frame.is_keyframe and self.sps and self.pps:
            self._send_config(self.sps, self.pps)
        if self.sent_sets is None:
            return

        self.sock.sendall(frame.to_wire())
        self.frames_sent += 1
        self._report(time.perf_counter())

    def _send_config(self, sps: bytes, pps: bytes) -> None:
        if self.sent_sets == (sps, pps):
            return
        self.sock.sendall(self.capabilities + config(sps, pps, self.video))
        self.capabilities = b""
        self.sent_sets = (sps, pps)

    def _report(self, now: float) -> None:
        if self.first_frame.is_set() and now - self.last_report < 2:
            return
        self.first_frame.set()
        video = self.video
        self.emit(
            "streaming",
            _("{width}×{height}, {fps} fps, {bitrate} Mbps").format(
                width=video.width, height=video.height, fps=video.fps, bitrate=video.bitrate
            ),
            width=video.width,
            height=video.height,
            fps=video.fps,
            bitrate=video.bitrate,
            measuredFps=round(self.frames_sent / max(0.001, now - self.last_report)),
            elapsed=round(max(0, now - self.started), 3),
        )
        self.last_report = now
        self.frames_sent = 0
