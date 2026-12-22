"""What the tablet's camera and microphone have in common on the computer: one worker thread per
stream, so nothing here delays touch or heartbeats, and no way to end the display session. Bad
packets and a virtual device that fails only end that stream and tell the tablet. Only the tablet
starts one.
"""

import threading
import time
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Callable

from ..domain.ports import SinkError


class StreamReceiver(ABC):
    MAX_STOPS = 4
    POLL_SECONDS = 0.1
    # Set by each kind of stream.
    THREAD: str
    START: int
    STOP: int
    READY: int
    FAILED: int
    UNKNOWN_FAILURE: int
    INVALID_FAILURE: int
    ERROR_REASON: int

    def __init__(self, sink, send: Callable[[bytes], None], emit: Callable[[dict], None]):
        self.sink = sink
        self.send = send
        self.emit = emit
        self.condition = threading.Condition()
        self.queue: deque[tuple[int, bytes]] = deque()
        self.overflowed = False
        self.closing = False
        # Owned by the worker thread.
        self.stream = None
        self.ready = False
        self.started = 0.0
        self.emit({"state": "ready"})
        self.thread = threading.Thread(target=self._run, name=self.THREAD, daemon=True)
        self.thread.start()

    def submit(self, kind: int, body: bytes) -> None:
        """Called by the thread that reads input. Never blocks and never raises."""
        if len(body) > self.max_body:
            body = body[:3]  # Enough to name the stream; the worker then rejects it.
        with self.condition:
            if self.closing:
                return
            if kind == self.START:
                self.queue.clear()  # It replaces whatever came before.
                self.overflowed = False
            elif kind == self.STOP:
                self._discard_media()
                if len(self.queue) >= self.MAX_STOPS:
                    return
            elif not self._make_room(body):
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

    @property
    @abstractmethod
    def max_body(self) -> int:
        """Longer packets are refused."""

    @abstractmethod
    def _make_room(self, body: bytes) -> bool:
        """Keeps the queue short, with the lock held. False: leave this packet out."""

    @abstractmethod
    def _missed(self) -> None:
        """Packets were left out before the next one."""

    @abstractmethod
    def _parse_start(self, body: bytes): ...

    @abstractmethod
    def _parse_stop(self, body: bytes): ...

    @abstractmethod
    def _media(self, body: bytes) -> None:
        """A packet of the current stream."""

    @abstractmethod
    def _check(self) -> None:
        """After every packet, and every POLL_SECONDS while there is a stream."""

    @abstractmethod
    def _control(self, stream_id: int, kind: int, value: int) -> bytes: ...

    @abstractmethod
    def _status(self, state: str) -> dict: ...

    @property
    @abstractmethod
    def _unreadable(self) -> str: ...

    @property
    @abstractmethod
    def _broken(self) -> str: ...

    def _discard_media(self) -> int:
        kept = [item for item in self.queue if item[0] in (self.START, self.STOP)]
        discarded = len(self.queue) - len(kept)
        self.queue = deque(kept)
        return discarded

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
                    self._missed()
                if item:
                    self._handle(*item)
                if self.stream:
                    self._check()
            except SinkError as error:
                self._fail(error.failure, str(error))
            except Exception:
                self._fail(self.UNKNOWN_FAILURE, self._broken)
        self._release()

    def _handle(self, kind: int, body: bytes) -> None:
        if kind == self.START:
            self._start(body)
        elif self.stream is None or not body or body[0] != self.stream.stream_id:
            return  # Left over from an earlier stream.
        elif kind == self.STOP:
            self._stop(body)
        else:
            self._media(body)

    def _start(self, body: bytes) -> None:
        self._release()
        try:
            start = self._parse_start(body)
        except ValueError:
            if len(body) > 2:
                self._tell(self.FAILED, self.INVALID_FAILURE, body[2])
            self.emit({"state": "error", "detail": self._unreadable})
            return
        self.stream = start
        self.ready = False
        self.started = time.monotonic()
        self._begin()
        self.emit(self._status("starting"))
        self.sink.open(start)

    @abstractmethod
    def _begin(self) -> None:
        """Forgets the stream before."""

    def _stop(self, body: bytes) -> None:
        try:
            reason = self._parse_stop(body).reason
        except ValueError:
            reason = self.ERROR_REASON
        status = self._status("stopped") | {"reason": int(reason)}
        self._release()
        self.emit(status)

    def _answer_when_ready(self, delivered: bool, timeout: float, late: SinkError) -> None:
        if self.ready:
            return
        if delivered:
            self.ready = True
            self._tell(self.READY)
            self.emit(self._status("active"))
        elif time.monotonic() - self.started > timeout:
            raise late

    def _fail(self, failure: int, detail: str) -> None:
        if self.stream:
            self._tell(self.FAILED, failure)
            status = self._status("error") | {"detail": detail, "failure": int(failure)}
            self._release()
            self.emit(status)

    def _release(self) -> None:
        self.stream = None
        try:
            self.sink.close()
        except Exception:
            pass  # The next stream opens the device afresh.

    def _tell(self, kind: int, value: int = 0, stream_id: int | None = None) -> None:
        target = self.stream.stream_id if stream_id is None else stream_id
        self.send(self._control(target, kind, value))
