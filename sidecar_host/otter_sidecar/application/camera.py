"""Receives the tablet's camera and passes it to the virtual camera (media.py has the rules)."""

import time
from collections.abc import Callable

from ..domain.ports import CameraSink, CameraSinkError
from ..i18n import _
from ..protocol.camera import (
    MAX_CAMERA_PACKET,
    CameraControlKind,
    CameraFailure,
    CameraFrame,
    CameraStart,
    CameraStop,
    CameraStopReason,
    camera_control,
)
from ..protocol.packets import PacketType
from .media import StreamReceiver

CONGESTED_KBPS = 1500


class CameraReceiver(StreamReceiver):
    THREAD = "OtterCamera"
    START, STOP = PacketType.CAMERA_START, PacketType.CAMERA_STOP
    READY, FAILED = CameraControlKind.READY, CameraControlKind.FAILED
    UNKNOWN_FAILURE, INVALID_FAILURE = CameraFailure.UNKNOWN, CameraFailure.INVALID
    ERROR_REASON = CameraStopReason.ERROR
    MAX_FRAMES = 8
    IDR_INTERVAL = 0.5  # Between IDR requests, so a slow computer doesn't get only large frames.
    FIRST_PICTURE_TIMEOUT = 8

    def __init__(
        self,
        sink: CameraSink,
        send: Callable[[bytes], None],
        emit: Callable[[dict], None],
        congested: Callable[[], bool] = lambda: False,
    ):
        self.congested = congested
        self._begin()
        super().__init__(sink, send, emit)

    @property
    def max_body(self) -> int:
        return MAX_CAMERA_PACKET - 1

    def _begin(self) -> None:
        self.capped = False
        self.resync = True
        self.dropped = 0
        self.asked_idr = 0.0

    def _make_room(self, body: bytes) -> bool:
        if len(self.queue) >= self.MAX_FRAMES:
            # Later frames build on these, so go on from the next IDR, which may be this one.
            self.dropped += self._discard_media()
            if len(body) < 2 or not body[1] & 1:
                self.dropped += 1
                self.overflowed = True
                return False
        return True

    def _missed(self) -> None:
        self._skip_to_idr()

    def _parse_start(self, body: bytes) -> CameraStart:
        return CameraStart.parse(body)

    def _parse_stop(self, body: bytes) -> CameraStop:
        return CameraStop.parse(body)

    def _control(self, stream_id: int, kind: int, value: int) -> bytes:
        return camera_control(stream_id, kind, value)

    def _media(self, body: bytes) -> None:
        try:
            frame = CameraFrame.parse(body)
        except ValueError as error:
            raise CameraSinkError(CameraFailure.INVALID, self._unreadable) from error
        if self.resync and not frame.idr:
            self.dropped += 1
            self._request_idr()
            return
        nals = (self.stream.sps, self.stream.pps, *frame.nals) if frame.idr else frame.nals
        if self.sink.write(nals):
            self.resync = False
        else:
            self.dropped += 1
            self._skip_to_idr()

    def _check(self) -> None:
        late = CameraSinkError(
            CameraFailure.DECODER, _("No picture arrived from the tablet camera.")
        )
        self._answer_when_ready(self.sink.poll(), self.FIRST_PICTURE_TIMEOUT, late)
        if not self.capped and self.congested():
            # The camera gives way before the shared screen does.
            self.capped = True
            self._tell(CameraControlKind.BITRATE_CAP, CONGESTED_KBPS)

    def _skip_to_idr(self) -> None:
        self.resync = True
        self._request_idr()

    def _request_idr(self) -> None:
        now = time.monotonic()
        if self.stream and now - self.asked_idr >= self.IDR_INTERVAL:
            self.asked_idr = now
            self._tell(CameraControlKind.REQUEST_IDR)

    def _status(self, state: str) -> dict:
        return {
            "state": state,
            "device": self.sink.label,
            "facing": self.stream.facing,
            "width": self.stream.width,
            "height": self.stream.height,
            "fps": self.stream.fps,
            "dropped": self.dropped,
        }

    @property
    def _unreadable(self) -> str:
        return _("Couldn't read the tablet camera's video.")

    @property
    def _broken(self) -> str:
        return _("The virtual camera stopped working.")
