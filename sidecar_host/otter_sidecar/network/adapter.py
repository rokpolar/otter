"""Socket-compatible stream over one event-loop thread, for TLS (or plain TCP) Wi-Fi links.

`StreamingSession` and `read_packet` use a socket's blocking `recv`/`sendall` with a timeout.
On a USB loopback socket that is fine; on Wi-Fi a blocking `sendall` can hang for minutes
when the radio stalls, and a non-blocking TLS socket raises `SSLWantReadError` and
`SSLWantWriteError` where plain sockets would not. `SocketStream` keeps the socket API the
session already uses and moves the real I/O to one selector thread:

* reads fill a bounded inbox; when it is full the loop stops reading, so TCP pushes back;
* `send`/`sendall` copy into a bounded queue and wait while it is full. If queued bytes make
  no progress for `write_timeout` seconds the stream fails with `WriteStalled`;
* the TLS handshake, partial writes and both SSL "want" cases are handled in the loop;
* `shutdown()`/`close()` wake every waiter at once and stop the thread; `close()` joins it.

Errors other than an idle `recv` timeout are `ConnectionError`s, so `read_exact`, which keeps
polling through `socket.timeout`, never spins on a failed stream.
"""

import collections
import selectors
import socket
import ssl
import threading
import time

from ..i18n import _

SEND_LIMIT = 4 * 1024 * 1024
RECEIVE_LIMIT = 1024 * 1024
WRITE_TIMEOUT = 2.0
CHUNK = 64 * 1024


class StreamClosed(ConnectionError):
    """The stream was shut down locally or by the peer, or its loop failed."""


class WriteStalled(StreamClosed):
    """Queued bytes made no progress within the write deadline."""


class SocketStream:
    """`recv`/`sendall`/`settimeout`/`shutdown`/`close` over a non-blocking socket."""

    def __init__(
        self,
        sock: socket.socket,
        *,
        send_limit: int = SEND_LIMIT,
        receive_limit: int = RECEIVE_LIMIT,
        write_timeout: float = WRITE_TIMEOUT,
        name: str = "OtterStreamIO",
    ):
        if send_limit <= 0 or receive_limit <= 0 or write_timeout <= 0:
            raise ValueError("limits and the write timeout must be positive")
        sock.setblocking(False)
        self._sock = sock
        self._tls = isinstance(sock, ssl.SSLSocket)
        self.send_limit, self.receive_limit = send_limit, receive_limit
        self.write_timeout = write_timeout
        self._timeout: float | None = None
        self._cond = threading.Condition()
        # Guarded by _cond.
        self._inbox = bytearray()
        self._outbox: collections.deque[bytes] = collections.deque()
        self._out_offset = 0
        self._queued = 0
        self._last_progress = time.monotonic()
        self._eof = False
        self._closing = False
        self._error: BaseException | None = None
        self._handshaken = not self._tls
        # Loop-thread state: which readiness each pending operation waits for.
        self._handshake_wants = selectors.EVENT_READ | selectors.EVENT_WRITE
        self._read_wants = selectors.EVENT_READ
        self._write_wants = selectors.EVENT_WRITE
        self._wake_r, self._wake_w = socket.socketpair()
        try:
            self._wake_r.setblocking(False)
            self._wake_w.setblocking(False)
            self._thread = threading.Thread(target=self._run, name=name, daemon=True)
            self._thread.start()
        except BaseException:
            # The loop never ran, so its cleanup won't; `sock` stays the caller's to close.
            self._wake_r.close()
            self._wake_w.close()
            raise

    # Consumer side (any thread) ---------------------------------------------------------

    @property
    def thread(self) -> threading.Thread:
        return self._thread

    @property
    def queued(self) -> int:
        with self._cond:
            return self._queued

    def local_address(self):
        return self._sock.getsockname()[0].split("%")[0]

    def settimeout(self, value: float | None) -> None:
        self._timeout = value

    def gettimeout(self) -> float | None:
        return self._timeout

    def wait_ready(self, timeout: float) -> None:
        """Blocks until the TLS handshake finished (at once for plain sockets)."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while not self._handshaken:
                self._raise_if_done()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise socket.timeout(_("The tablet took too long to respond."))
                self._cond.wait(remaining)

    def recv(self, size: int) -> bytes:
        """Up to `size` bytes; b"" at the peer's end; `socket.timeout` when idle past the timeout."""
        if size <= 0:
            return b""
        deadline = None if self._timeout is None else time.monotonic() + self._timeout
        with self._cond:
            while not self._inbox:
                if self._eof:
                    return b""
                self._raise_if_done()
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    raise socket.timeout("timed out")
                self._cond.wait(remaining)
            was_full = len(self._inbox) >= self.receive_limit
            data = bytes(self._inbox[:size])
            del self._inbox[:size]
        if was_full:
            self._wake()  # the loop stopped reading at the limit; let it read again
        return data

    def send(self, data) -> int:
        """Queues a prefix of `data`, waiting while the queue is full; returns its length."""
        view = memoryview(data).cast("B")
        if not view:
            return 0
        with self._cond:
            while True:
                self._raise_if_done()
                space = self.send_limit - self._queued
                if space > 0:
                    break
                # The loop fails the stream once the queue stalls past the write deadline.
                self._cond.wait(0.1)
            chunk = bytes(view[:space])
            if not self._queued:
                self._last_progress = time.monotonic()
            self._outbox.append(chunk)
            self._queued += len(chunk)
        self._wake()
        return len(chunk)

    def sendall(self, data) -> None:
        view = memoryview(data).cast("B")
        while view:
            view = view[self.send(view) :]

    def drain(self):
        """Wait for the event-loop writer, including the tail of the last packet."""
        with self._cond:
            while self._queued:
                self._raise_if_done()
                self._cond.wait()
            self._raise_if_done()

    @property
    def pending_input(self):
        with self._cond:
            return bool(self._inbox)

    def shutdown(self, how: int = socket.SHUT_RDWR) -> None:
        """Stops the stream and wakes every waiter; the loop thread exits right after."""
        with self._cond:
            self._closing = True
            self._cond.notify_all()
        self._wake()

    def close(self, timeout: float = 2.0) -> None:
        self.shutdown()
        if threading.current_thread() is not self._thread:
            self._thread.join(timeout)

    def fileno(self) -> int:
        return -1  # not selectable: callers must use recv timeouts, as read_exact does

    def _raise_if_done(self) -> None:
        # The loop's failure wins over the `_closing` flag it sets on the way out.
        if self._error is not None:
            if isinstance(self._error, StreamClosed):
                raise self._error
            raise StreamClosed(_("The tablet connection closed.")) from self._error
        if self._closing:
            raise StreamClosed(_("The tablet connection closed."))

    def _wake(self) -> None:
        try:
            self._wake_w.send(b"\0")
        except (BlockingIOError, OSError):
            pass  # already pending, or the loop has gone

    # Loop thread --------------------------------------------------------------------------

    def _run(self) -> None:
        selector = selectors.DefaultSelector()
        selector.register(self._wake_r, selectors.EVENT_READ)
        registered = 0
        try:
            while True:
                with self._cond:
                    if self._closing or self._error is not None:
                        return
                    interest = self._interest()
                    stall_left = self._stall_left()
                if stall_left is not None and stall_left <= 0:
                    raise WriteStalled(_("The tablet took too long to respond."))
                if interest != registered:
                    if registered and interest:
                        selector.modify(self._sock, interest)
                    elif interest:
                        selector.register(self._sock, interest)
                    else:
                        selector.unregister(self._sock)
                    registered = interest
                timeout = 0.5 if stall_left is None else min(0.5, max(stall_left, 0.001))
                selector.select(timeout)
                self._drain_wake()
                if not self._handshaken:
                    self._handshake_step()
                    continue
                self._read_step()
                self._write_step()
        except BaseException as error:  # noqa: BLE001 - surfaced to the consumer
            with self._cond:
                if self._error is None and not self._closing:
                    self._error = error
        finally:
            with self._cond:
                self._closing = True
                notify = self._tls and self._handshaken and not self._error and not self._queued
                self._cond.notify_all()
            selector.close()
            if notify:
                # One try at the TLS close_notify; never waits for the peer's.
                try:
                    self._sock.unwrap()
                except (OSError, ValueError):
                    pass
            for resource in (self._sock, self._wake_r, self._wake_w):
                try:
                    resource.close()
                except OSError:
                    pass

    def _interest(self) -> int:
        if not self._handshaken:
            return self._handshake_wants
        interest = 0
        if not self._eof and len(self._inbox) < self.receive_limit:
            interest |= self._read_wants
        if self._queued:
            interest |= self._write_wants
        return interest

    def _stall_left(self) -> float | None:
        if not self._queued:
            return None
        return self.write_timeout - (time.monotonic() - self._last_progress)

    def _drain_wake(self) -> None:
        try:
            while self._wake_r.recv(4096):
                pass
        except (BlockingIOError, InterruptedError):
            pass

    def _handshake_step(self) -> None:
        try:
            self._sock.do_handshake()
        except ssl.SSLWantReadError:
            self._handshake_wants = selectors.EVENT_READ
            return
        except ssl.SSLWantWriteError:
            self._handshake_wants = selectors.EVENT_WRITE
            return
        with self._cond:
            self._handshaken = True
            self._cond.notify_all()

    def _read_step(self) -> None:
        """Reads until the socket would block, the peer ends, or the inbox is full.

        Tried on every loop turn rather than only on readiness: TLS can hold decrypted bytes
        (`pending()`) that the selector never reports.
        """
        while True:
            with self._cond:
                if self._eof or len(self._inbox) >= self.receive_limit:
                    return
                room = self.receive_limit - len(self._inbox)
            try:
                data = self._sock.recv(min(CHUNK, room))
            except ssl.SSLWantReadError:
                self._read_wants = selectors.EVENT_READ
                return
            except ssl.SSLWantWriteError:
                self._read_wants = selectors.EVENT_WRITE
                return
            except (BlockingIOError, InterruptedError):
                return
            self._read_wants = selectors.EVENT_READ
            with self._cond:
                if data:
                    self._inbox += data
                else:
                    self._eof = True
                self._cond.notify_all()
            if not data:
                return

    def _write_step(self) -> None:
        while True:
            with self._cond:
                if not self._outbox:
                    return
                view = memoryview(self._outbox[0])[self._out_offset :]
            try:
                sent = self._sock.send(view)
            except ssl.SSLWantWriteError:
                self._write_wants = selectors.EVENT_WRITE
                return
            except ssl.SSLWantReadError:
                self._write_wants = selectors.EVENT_READ
                return
            except (BlockingIOError, InterruptedError):
                return
            self._write_wants = selectors.EVENT_WRITE
            if sent <= 0:
                return
            with self._cond:
                self._out_offset += sent
                self._queued -= sent
                self._last_progress = time.monotonic()
                if self._out_offset >= len(self._outbox[0]):
                    self._outbox.popleft()
                    self._out_offset = 0
                self._cond.notify_all()
