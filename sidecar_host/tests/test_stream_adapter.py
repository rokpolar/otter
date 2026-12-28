import os
import socket
import struct
import tempfile
import threading
import time
import unittest
from unittest import mock

from otter_sidecar.application.controller import HostController
from otter_sidecar.domain.model import Options
from otter_sidecar.domain.ports import DisplayBackend, TransportConnection
from otter_sidecar.network.adapter import SocketStream, StreamClosed, WriteStalled
from otter_sidecar.protocol import CAPS, CONFIG, FRAME, HELLO, TOUCH, packet, read_packet
from test_wifi_tls_spike import OPENSSL, client_context, make_identity, server_context


def drain(sock: socket.socket, count: int, delay: float = 0.0) -> bytes:
    data = bytearray()
    sock.settimeout(5)
    while len(data) < count:
        part = sock.recv(min(65536, count - len(data)))
        if not part:
            break
        data += part
        if delay:
            time.sleep(delay)
    return bytes(data)


class SocketStreamTests(unittest.TestCase):
    def setUp(self):
        self.streams: list[SocketStream] = []

    def tearDown(self):
        for stream in self.streams:
            stream.close()
            self.assertFalse(stream.thread.is_alive(), "I/O thread left running")

    def pair(self, **limits) -> tuple[SocketStream, socket.socket]:
        ours, peer = socket.socketpair()
        self.addCleanup(peer.close)
        stream = SocketStream(ours, **limits)
        self.streams.append(stream)
        return stream, peer

    def test_thread_start_failure_closes_the_wake_pair(self):
        ours, peer = socket.socketpair()
        wake_pair = socket.socketpair()
        for sock in (ours, peer, *wake_pair):
            self.addCleanup(sock.close)
        failure = RuntimeError("can't start new thread")
        with (
            mock.patch("otter_sidecar.network.adapter.socket.socketpair", return_value=wake_pair),
            mock.patch.object(threading.Thread, "start", side_effect=failure),
            self.assertRaises(RuntimeError) as raised,
        ):
            SocketStream(ours)
        self.assertIs(raised.exception, failure)
        self.assertEqual([sock.fileno() for sock in wake_pair], [-1, -1])
        self.assertNotEqual(ours.fileno(), -1, "the caller's socket is not ours to close")

    def test_partial_reads_and_packets(self):
        stream, peer = self.pair()
        stream.settimeout(0.05)
        wire = packet(TOUCH, b"\x01\x02\x03") + b"tail"

        def trickle():
            for index in range(len(wire)):
                peer.sendall(wire[index : index + 1])
                time.sleep(0.002)

        threading.Thread(target=trickle, daemon=True).start()
        kind, body = read_packet(stream, threading.Event(), time.monotonic() + 5)
        self.assertEqual((kind, body), (TOUCH, b"\x01\x02\x03"))
        tail = b""
        while len(tail) < 4:
            try:
                part = stream.recv(2)
            except socket.timeout:
                continue
            self.assertLessEqual(len(part), 2)
            tail += part
        self.assertEqual(tail, b"tail")

    def test_idle_recv_times_out_like_a_socket_then_reads_end(self):
        stream, peer = self.pair()
        stream.settimeout(0.05)
        self.assertRaises(socket.timeout, stream.recv, 4)
        peer.sendall(b"ab")
        peer.close()
        received = b""
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                part = stream.recv(4)
            except socket.timeout:
                continue
            if not part:
                break
            received += part
        self.assertEqual(received, b"ab")
        self.assertRaises(ConnectionError, read_packet, stream, threading.Event())

    def test_partial_writes_deliver_every_byte_in_order(self):
        stream, peer = self.pair(send_limit=256 * 1024)
        peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        payload = os.urandom(3 * 1024 * 1024)
        received = []
        reader = threading.Thread(
            target=lambda: received.append(drain(peer, len(payload), delay=0.0005)), daemon=True
        )
        reader.start()
        stream.sendall(payload)
        reader.join(10)
        self.assertEqual(received[0], payload)
        self.assertEqual(stream.queued, 0)

    def test_send_queue_is_bounded_and_a_stalled_peer_fails_the_write(self):
        limit = 64 * 1024
        stream, _peer = self.pair(send_limit=limit, write_timeout=0.3)
        outcome, peak = [], [0]

        def writer():
            try:
                stream.sendall(b"\0" * (16 * 1024 * 1024))
                outcome.append("finished")
            except WriteStalled as error:
                outcome.append(error)

        thread = threading.Thread(target=writer, daemon=True)
        started = time.monotonic()
        thread.start()
        while thread.is_alive() and time.monotonic() - started < 5:
            peak[0] = max(peak[0], stream.queued)
            time.sleep(0.005)
        thread.join(1)
        self.assertFalse(thread.is_alive(), "writer hung")
        self.assertIsInstance(outcome[0], WriteStalled)
        self.assertLessEqual(peak[0], limit)
        self.assertLess(time.monotonic() - started, 4)
        # The failure also ends reads instead of letting read_exact poll forever.
        stream.settimeout(0.05)
        self.assertRaises(WriteStalled, stream.recv, 1)

    def test_receive_inbox_is_bounded_and_resumes(self):
        limit = 32 * 1024
        stream, peer = self.pair(receive_limit=limit)
        payload = os.urandom(512 * 1024)
        threading.Thread(target=peer.sendall, args=(payload,), daemon=True).start()
        time.sleep(0.2)
        with stream._cond:
            self.assertLessEqual(len(stream._inbox), limit)
        stream.settimeout(1)
        received = bytearray()
        while len(received) < len(payload):
            received += stream.recv(65536)
        self.assertEqual(bytes(received), payload)

    def test_close_cancels_blocked_reads_and_writes_promptly(self):
        stream, _peer = self.pair(send_limit=1024, write_timeout=60)
        errors = []

        def blocked(call):
            try:
                call()
            except StreamClosed as error:
                errors.append(error)

        threads = [
            threading.Thread(target=blocked, args=(lambda: stream.recv(10),), daemon=True),
            threading.Thread(
                target=blocked, args=(lambda: stream.sendall(b"x" * 10_000_000),), daemon=True
            ),
        ]
        for thread in threads:
            thread.start()
        time.sleep(0.2)
        closed_at = time.monotonic()
        stream.close()
        for thread in threads:
            thread.join(2)
            self.assertFalse(thread.is_alive(), "blocked call hung after close")
        self.assertLess(time.monotonic() - closed_at, 1.5)
        self.assertEqual(len(errors), 2)
        self.assertFalse(stream.thread.is_alive())
        self.assertRaises(StreamClosed, stream.sendall, b"late")


@unittest.skipUnless(OPENSSL, "openssl is needed to make a test identity")
class TlsLoopbackTests(unittest.TestCase):
    def test_tls_round_trip_through_both_adapters(self):
        with tempfile.TemporaryDirectory() as directory:
            cert, key, _pin = make_identity(directory)
            listener = socket.create_server(("127.0.0.1", 0))
            self.addCleanup(listener.close)
            port = listener.getsockname()[1]
            raw_client = socket.create_connection(("127.0.0.1", port), timeout=5)
            raw_server, _address = listener.accept()
            server = SocketStream(
                server_context(cert, key).wrap_socket(
                    raw_server, server_side=True, do_handshake_on_connect=False
                ),
                send_limit=128 * 1024,
            )
            client = SocketStream(
                client_context().wrap_socket(raw_client, do_handshake_on_connect=False),
                send_limit=128 * 1024,
            )
            try:
                client.wait_ready(5)
                server.wait_ready(5)
                for stream in (client, server):
                    stream.settimeout(0.05)
                big = os.urandom(3 * 1024 * 1024 + 17)
                writer = threading.Thread(
                    target=server.sendall, args=(packet(FRAME, big) + packet(CAPS, b"c"),)
                )
                writer.start()
                stop = threading.Event()
                self.assertEqual(read_packet(client, stop, time.monotonic() + 10), (FRAME, big))
                self.assertEqual(read_packet(client, stop, time.monotonic() + 5), (CAPS, b"c"))
                writer.join(5)
                client.sendall(packet(TOUCH, b"\x07"))
                self.assertEqual(read_packet(server, stop, time.monotonic() + 5), (TOUCH, b"\x07"))
            finally:
                client.close()
                server.close()
            self.assertFalse(client.thread.is_alive() or server.thread.is_alive())

    def test_close_sends_close_notify(self):
        with tempfile.TemporaryDirectory() as directory:
            cert, key, _pin = make_identity(directory)
            ours, theirs = socket.socketpair()
            stream = SocketStream(
                server_context(cert, key).wrap_socket(
                    ours, server_side=True, do_handshake_on_connect=False
                )
            )
            theirs.settimeout(5)
            # Without close_notify this client raises SSLEOFError instead of reading the end.
            client = client_context().wrap_socket(theirs, suppress_ragged_eofs=False)
            self.addCleanup(client.close)
            stream.wait_ready(5)
            stream.sendall(b"bye")
            stream.drain()
            stream.close()
            self.assertFalse(stream.thread.is_alive())
            self.assertEqual(client.recv(16), b"bye")
            self.assertEqual(client.recv(16), b"")

    def test_handshake_with_a_silent_peer_times_out_and_closes(self):
        with tempfile.TemporaryDirectory() as directory:
            cert, key, _pin = make_identity(directory)
            ours, _silent = socket.socketpair()
            self.addCleanup(_silent.close)
            stream = SocketStream(
                server_context(cert, key).wrap_socket(
                    ours, server_side=True, do_handshake_on_connect=False
                )
            )
            self.assertRaises(socket.timeout, stream.wait_ready, 0.2)
            stream.close()
            self.assertFalse(stream.thread.is_alive())


class SessionCompatibilityTests(unittest.TestCase):
    """The unchanged StreamingSession runs over a SocketStream as it does over a USB socket."""

    def test_streaming_session_runs_over_the_adapter(self):
        packets, streams = [], []

        class Connection(TransportConnection):
            def __init__(self, serial):
                ours, self.peer = socket.socketpair()
                self.stream = SocketStream(ours)
                self.stream.settimeout(0.05)
                streams.append(self.stream)
                self.done = threading.Event()

            def connect(self, stop, emit):
                hello = struct.pack("<HIIIHH", 1, 1280, 800, 160, 30, 8)
                self.peer.sendall(packet(HELLO, hello))
                self.peer.settimeout(0.05)

                def tablet():
                    try:
                        while not self.done.is_set():
                            packets.append(read_packet(self.peer, self.done)[0])
                    except (ConnectionError, InterruptedError, OSError):
                        pass

                self.thread = threading.Thread(target=tablet, daemon=True)
                self.thread.start()
                return self.stream

            def verify(self):
                pass

            def interrupt(self):
                self.stream.shutdown()

            def close(self):
                self.done.set()
                self.stream.close()
                self.peer.close()
                self.thread.join(1)

        class Backend(DisplayBackend):
            def __init__(self, options, video, stop, emit):
                self.stop, self.video = stop, video

            def prepare(self):
                return self.video

            def frames(self):
                yield [b"\x09\xf0", b"\x67\x64\x28", b"\x68\xee", b"\x65\x88\x84"]
                while not self.stop.wait(0.02):
                    yield [b"\x09\xf0", b"\x41\x9a"]

            def touch(self, touch):
                pass

            def gesture(self, gesture):
                pass

            def cancel_input(self):
                pass

            def interrupt(self):
                pass

            def close(self):
                pass

        events = []
        controller = HostController(events.append, Connection, Backend)
        try:
            controller.start(Options(mode="mirror"))
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and packets.count(FRAME) < 3:
                time.sleep(0.01)
            self.assertEqual(packets[:2], [CAPS, CONFIG])
            self.assertGreaterEqual(packets.count(FRAME), 3)
        finally:
            controller.close()
        self.assertFalse(controller.thread.is_alive())
        self.assertTrue(streams and not any(s.thread.is_alive() for s in streams))


if __name__ == "__main__":
    unittest.main()
