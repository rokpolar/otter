import os
import socket
import struct
import threading
import time
import unittest
from subprocess import CalledProcessError, CompletedProcess
from unittest.mock import patch

from otter_sidecar.application.controller import HostController
from otter_sidecar.backends import x11
from otter_sidecar.domain.errors import SetupRequired
from otter_sidecar.domain.model import Options, Video
from otter_sidecar.domain.ports import DisplayBackend, TransportConnection
from otter_sidecar.i18n import _
from otter_sidecar.protocol import CAPS, CONFIG, FRAME, GESTURE, HELLO, TOUCH, packet, read_packet


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.events, self.operations, self.packets, self.touches = [], [], [], []
        self.gestures, self.caps = [], []
        self.clients = []
        self.tablet = (1280, 800)
        owner = self

        class Connection(TransportConnection):
            def __init__(self, serial):
                self.sock, self.peer = socket.socketpair()
                self.sock.settimeout(0.05)
                self.peer.settimeout(0.05)
                self.done = threading.Event()
                self.index = len(owner.clients)
                owner.clients.append(self)

            def verify(self):
                pass

            def connect(self, stop, emit):
                self.peer.sendall(
                    packet(HELLO, struct.pack("<HIIIHH", 1, *owner.tablet, 160, 30, 8))
                )

                def tablet():
                    try:
                        while not self.done.is_set():
                            kind, body = read_packet(self.peer, self.done)
                            owner.packets.append(kind)
                            if kind == CAPS:
                                owner.caps.append(body)
                            if kind == FRAME:
                                # Optional packet from a newer tablet build: must be ignored.
                                self.peer.sendall(packet(0x7F, b"\x01\x02"))
                                self.peer.sendall(
                                    packet(TOUCH, struct.pack("<BBHHH", 0, 0, 65535, 32768, 65535))
                                )
                                self.peer.sendall(
                                    packet(GESTURE, struct.pack("<BBHHhh", 0, 1, 10, 20, -3, 4))
                                )
                    except (ConnectionError, InterruptedError, OSError):
                        pass

                self.thread = threading.Thread(target=tablet, daemon=True)
                self.thread.start()
                return self.sock

            def interrupt(self):
                try:
                    self.sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

            def close(self):
                self.done.set()
                self.interrupt()
                self.sock.close()
                self.peer.close()
                if hasattr(self, "thread"):
                    self.thread.join(timeout=1)
                owner.operations.append("connection-close")

        class Backend(DisplayBackend):
            def __init__(self, options, video, stop, emit):
                self.stop, self.video = stop, video

            def prepare(self):
                owner.operations.append("prepare")
                return self.video

            def frames(self):
                yield [b"\x09\xf0", b"\x67\x64\x28", b"\x68\xee", b"\x65\x88\x84"]
                while not self.stop.wait(0.02):
                    yield [b"\x09\xf0", b"\x41\x9a"]

            def touch(self, touch):
                owner.touches.append(touch)

            def gesture(self, gesture):
                owner.gestures.append(gesture)

            def cancel_input(self):
                owner.operations.append("input-cancel")

            def interrupt(self):
                pass

            def close(self):
                self.cancel_input()
                owner.operations.append("capture-close")

        self.Connection, self.Backend = Connection, Backend
        # Whatever this computer happens to have must not change what the tests see.
        self.controller = HostController(
            self.events.append,
            Connection,
            Backend,
            camera_factory=lambda: None,
            mic_factory=lambda: None,
        )

    def tearDown(self):
        self.controller.close()
        self.assertFalse(self.controller.thread.is_alive())

    def wait(self, predicate, timeout=3):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.01)
        self.fail(f"Timed out; events={self.events}; operations={self.operations}")

    def test_real_socket_protocol_stream_touch_and_pause_cleanup(self):
        self.controller.start(Options(mode="mirror"))
        self.wait(lambda: self.touches and FRAME in self.packets)
        self.assertEqual(self.packets[:2], [CAPS, CONFIG])
        self.assertLess(self.packets.index(CONFIG), self.packets.index(FRAME))
        self.assertTrue(any(e["state"] == "streaming" for e in self.events))
        self.assertEqual(self.touches[0].x, 65535)
        self.wait(lambda: self.gestures)
        self.assertEqual((self.gestures[0].dx, self.gestures[0].dy), (-3, 4))
        # mirror mode with input: input and gestures, not extended (flags at byte 3)
        self.assertEqual(struct.unpack_from("<I", self.caps[0], 3)[0], 2 | 16)
        self.assertFalse(any(e["state"] == "error" for e in self.events))
        self.controller.pause()
        self.wait(lambda: "connection-close" in self.operations)
        self.assertIn("input-cancel", self.operations)
        self.assertEqual(self.events[-1]["state"], "paused")

    def test_streaming_events_say_when_the_setting_reduces_the_picture(self):
        def streaming():
            return [e for e in self.events if e["state"] == "streaming" and "width" in e]

        self.tablet = (3200, 2000)
        self.controller.start(Options(resolution="fit2560"))
        self.wait(streaming)
        self.assertEqual((streaming()[0]["width"], streaming()[0]["height"]), (2560, 1600))
        self.assertIn("2560×1600", streaming()[0]["resolutionNote"])
        self.events.clear()
        self.controller.start(Options(resolution="followTablet"))
        self.wait(streaming)
        self.assertEqual(streaming()[-1]["width"], 3200)
        self.assertNotIn("resolutionNote", streaming()[-1])

    def test_restart_waits_for_previous_capture_cleanup(self):
        self.controller.start(Options(mode="mirror"))
        self.wait(lambda: "prepare" in self.operations)
        self.controller.start(Options(mode="extend", position="left"))
        self.wait(lambda: self.operations.count("prepare") >= 2)
        first_close = self.operations.index("capture-close")
        second_prepare = self.operations.index("prepare", 1)
        self.assertLess(first_close, second_prepare)
        generation = self.controller.generation
        self.wait(
            lambda: any(
                e["generation"] == generation and e["state"] == "streaming" for e in self.events
            )
        )

    def test_setup_failure_does_not_retry_or_start_capture(self):
        self.controller.close()

        class Missing(self.Backend):
            def prepare(self):
                raise SetupRequired("signed virtual driver required")

        self.controller = HostController(self.events.append, self.Connection, Missing)
        self.controller.start(Options())
        self.wait(lambda: any(e["state"] == "error" for e in self.events))
        count = len(self.clients)
        time.sleep(0.15)
        self.assertEqual(len(self.clients), count)
        self.assertFalse(self.controller.enabled)
        self.assertIn("connection-close", self.operations)

    def test_x11_missing_mode_disables_controller(self):
        self.controller.close()
        options = Options(mode="extend", resolution="1600x1000")
        message = _(
            "The X11 output {output} has no {mode} mode. Add the mode as described in the Ubuntu setup guide, or choose another resolution."
        ).format(output="Virtual-2", mode="1600x1000")
        mode_attempts = []

        def xrandr(args):
            if args == ["xrandr", "--query"]:
                return CompletedProcess(
                    args, 0, "Virtual-1 connected primary 1920x1080+0+0\nVirtual-2 disconnected\n"
                )
            mode_attempts.append(args)
            raise CalledProcessError(1, args)

        with (
            patch.dict(os.environ, {"DISPLAY": ":0"}),
            patch.object(x11, "executable", return_value="xrandr"),
            patch.object(x11, "GStreamerCapture") as capture,
            patch.object(x11, "run_command", side_effect=xrandr),
        ):
            backend = x11.X11Backend(options, Video(1600, 1000, 30, 8), threading.Event(), None)
            with self.assertRaises(SetupRequired) as error:
                backend.prepare()
            self.assertEqual(str(error.exception), message)
            self.assertIsInstance(error.exception.__cause__, CalledProcessError)
            mode_attempts.clear()

            self.controller = HostController(self.events.append, self.Connection, x11.X11Backend)
            self.controller.start(options)
            self.wait(lambda: any(e["state"] == "error" for e in self.events))
            self.assertFalse(self.controller.enabled)
            self.assertEqual(
                mode_attempts,
                ["xrandr --output Virtual-2 --mode 1600x1000 --right-of Virtual-1".split()],
            )
            self.assertEqual(len(self.clients), 1)
            self.assertIn("connection-close", self.operations)
            self.assertNotIn(CONFIG, self.packets)
            capture.return_value.stream.assert_not_called()

    def test_foreign_receiver_gets_no_screen_or_input(self):
        self.controller.close()

        class Impostor(self.Connection):
            def verify(self):
                raise RuntimeError("another app accepted the connection")

        self.controller = HostController(self.events.append, Impostor, self.Backend)
        self.controller.start(Options())
        self.wait(lambda: any(e["state"] == "error" for e in self.events))
        self.wait(lambda: "connection-close" in self.operations)
        self.assertNotIn("prepare", self.operations)
        self.assertNotIn(CAPS, self.packets)
        self.assertNotIn(CONFIG, self.packets)


if __name__ == "__main__":
    unittest.main()
