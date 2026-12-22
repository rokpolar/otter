"""Receives the tablet's camera on its own thread, so decoding never delays touch or heartbeats.

Nothing here can end the display session: bad packets, decoder errors and a missing virtual camera
only end the camera stream and tell the tablet. Only the tablet starts the camera.
"""

import threading
import time
from collections import deque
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

CONGESTED_KBPS = 1500


class CameraReceiver:
    MAX_FRAMES = 8
    MAX_STOPS = 4
    POLL_SECONDS = 0.1
    IDR_INTERVAL = 0.5  # Between IDR requests, so a slow computer doesn't get only large frames.
    FIRST_PICTURE_TIMEOUT = 8

    def __init__(
        self,
        sink: CameraSink,
        send: Callable[[bytes], None],
        emit: Callable[[dict], None],
        congested: Callable[[], bool] = lambda: False,
    ):
        self.sink = sink
        self.send = send
        self.emit = emit
        self.congested = congested
        self.condition = threading.Condition()
        self.queue: deque[tuple[int, bytes]] = deque()
        self.overflowed = False
        self.closing = False
        # Owned by the worker thread.
        self.stream: CameraStart | None = None
        self.ready = self.capped = False
        self.resync = True
        self.dropped = 0
        self.started = self.asked_idr = 0.0
        self.emit({"state": "ready"})
        self.thread = threading.Thread(target=self._run, name="OtterCamera", daemon=True)
        self.thread.start()

    def submit(self, kind: int, body: bytes) -> None:
        """Called by the thread that reads input. Never blocks and never raises."""
        if len(body) + 1 > MAX_CAMERA_PACKET:
            body = body[:3]  # Enough to name the stream; the worker then rejects it.
        with self.condition:
            if self.closing:
                return
            if kind == PacketType.CAMERA_START:
                self.queue.clear()  # It replaces whatever came before.
                self.overflowed = False
            elif kind == PacketType.CAMERA_STOP:
                self._discard_frames()
                if len(self.queue) >= self.MAX_STOPS:
                    return
            elif len(self.queue) >= self.MAX_FRAMES:
                # Later frames build on these, so go on from the next IDR, which may be this one.
                self._discard_frames()
                if len(body) < 2 or not body[1] & 1:
                    self.dropped += 1
                    self.overflowed = True
                    return
            self.queue.append((kind, body))
            self.condition.notify()

    def close(self) -> None:
        with self.condition:
            self.closing = True
            self.queue.clear()
            self.condition.notify()
        self.thread.join(timeout=2)
        self.emit({})

    def _discard_frames(self) -> None:
        kept = [item for item in self.queue if item[0] != PacketType.CAMERA_FRAME]
        self.dropped += len(self.queue) - len(kept)
        self.queue = deque(kept)

    def _run(self) -> None:
        while True:
            with self.condition:
                if not self.queue and not self.closing:
                    self.condition.wait(self.POLL_SECONDS if self.stream else None)
                if self.closing:
                    break
                item = self.queue.popleft() if self.queue else None
                overflowed, self.overflowed = self.overflowed, False
            try:
                if overflowed:
                    self._skip_to_idr()
                if item:
                    self._handle(*item)
                self._check()
            except CameraSinkError as error:
                self._fail(error.failure, str(error))
            except Exception:
                self._fail(CameraFailure.UNKNOWN, _("The virtual camera stopped working."))
        self._release()

    def _handle(self, kind: int, body: bytes) -> None:
        if kind == PacketType.CAMERA_START:
            self._start(body)
        elif self.stream is None or not body or body[0] != self.stream.stream_id:
            return  # Left over from an earlier stream.
        elif kind == PacketType.CAMERA_STOP:
            self._stop(body)
        else:
            self._frame(body)

    def _start(self, body: bytes) -> None:
        self._release()
        try:
            start = CameraStart.parse(body)
        except ValueError:
            if len(body) > 2:
                self._tell(CameraControlKind.FAILED, CameraFailure.INVALID, body[2])
            self.emit({"state": "error", "detail": self._unreadable()})
            return
        self.stream = start
        self.ready = self.capped = False
        self.resync = True
        self.dropped = 0
        self.started, self.asked_idr = time.monotonic(), 0.0
        self.emit(self._status("starting"))
        self.sink.open(start)

    def _stop(self, body: bytes) -> None:
        try:
            reason = CameraStop.parse(body).reason
        except ValueError:
            reason = CameraStopReason.ERROR
        status = self._status("stopped") | {"reason": int(reason)}
        self._release()
        self.emit(status)

    def _frame(self, body: bytes) -> None:
        try:
            frame = CameraFrame.parse(body)
        except ValueError as error:
            raise CameraSinkError(CameraFailure.INVALID, self._unreadable()) from error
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
        if not self.stream:
            return
        delivered = self.sink.poll()
        if delivered and not self.ready:
            self.ready = True
            self._tell(CameraControlKind.READY)
            self.emit(self._status("active"))
        elif not self.ready and time.monotonic() - self.started > self.FIRST_PICTURE_TIMEOUT:
            raise CameraSinkError(
                CameraFailure.DECODER, _("No picture arrived from the tablet camera.")
            )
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

    def _fail(self, failure: CameraFailure, detail: str) -> None:
        if self.stream:
            self._tell(CameraControlKind.FAILED, failure)
            status = self._status("error") | {"detail": detail, "failure": int(failure)}
            self._release()
            self.emit(status)

    def _release(self) -> None:
        self.stream = None
        try:
            self.sink.close()
        except Exception:
            pass  # The next stream opens the camera afresh.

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

    @staticmethod
    def _unreadable() -> str:
        return _("Couldn't read the tablet camera's video.")

    def _tell(self, kind: int, value: int = 0, stream_id: int | None = None) -> None:
        target = self.stream.stream_id if stream_id is None else stream_id
        self.send(camera_control(target, kind, value))
