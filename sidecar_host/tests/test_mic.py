"""The tablet microphone on the host: stream rules and isolation from the display and the camera.
test_playout.py has the jitter buffer, test_pipewire.py the real virtual microphone."""

import os
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import test_camera
import test_session
from otter_sidecar import protocol as p
from otter_sidecar.application.controller import HostController
from otter_sidecar.application.mic import MicReceiver
from otter_sidecar.backends import create_mic_sink, pipewire
from otter_sidecar.domain.model import Options
from otter_sidecar.domain.ports import MicSink, MicSinkError
from otter_sidecar.i18n import detect_language, set_language
from test_camera import wait

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "linux"))

from otter import mic
from otter.mic import Setup

START, DATA, STOP = p.MIC_PACKETS
CONTROL = p.PacketType.MIC_CONTROL
READY, FAILED = p.MicControlKind
SOUND = bytes(range(80))


def start(stream=1, codec=0, channels=1, rate=8000, samples=40):
    return struct.pack("<HBBBIH", 1, stream, codec, channels, rate, samples)


def data(stream=1, flags=0, sound=SOUND):
    return struct.pack("<BBQ", stream, flags, 0) + sound


class FakeSink(MicSink):
    label = "Otter Microphone"

    def __init__(self):
        self.opened, self.written = [], []
        self.delivers = True
        self.is_open = False
        self.problem: Exception | None = None
        self.open_problem: Exception | None = None
        self.gate = threading.Event()
        self.gate.set()

    def open(self, start):
        self.opened.append(start)
        if self.open_problem:
            raise self.open_problem
        self.is_open = True

    def write(self, pcm, gap):
        self.gate.wait(5)
        self.written.append((pcm, gap))

    def poll(self):
        if self.problem and self.is_open:
            raise self.problem
        return self.delivers and bool(self.written)

    def close(self):
        self.is_open = False


class MicReceiverTests(unittest.TestCase):
    def setUp(self):
        self.sink, self.sent, self.events = FakeSink(), [], []
        self.mic = MicReceiver(self.sink, self.sent.append, self.events.append)
        self.addCleanup(self.mic.close)
        self.addCleanup(self.sink.gate.set)

    def controls(self):
        return [struct.unpack("<BBI", wire[5:]) for wire in self.sent]

    def states(self):
        return [event.get("state") for event in self.events]

    def until(self, predicate):
        self.assertTrue(
            wait(predicate), f"{self.events} {self.controls()} written={len(self.sink.written)}"
        )

    def test_start_sound_stop(self):
        self.assertEqual(self.states(), ["ready"])
        self.mic.submit(START, start(7))
        self.mic.submit(DATA, data(7))
        self.mic.submit(DATA, data(7, flags=1))
        self.until(lambda: "active" in self.states() and len(self.sink.written) == 2)
        self.assertEqual(self.sink.opened, [p.MicStart(7, 1, 8000, 40)])
        self.assertEqual(self.sink.written, [(SOUND, False), (SOUND, True)])
        self.assertEqual(self.controls(), [(7, READY, 0)])
        self.mic.submit(STOP, b"\x07\x02")
        self.until(lambda: self.states()[-1] == "stopped")
        self.assertEqual(self.events[-1]["reason"], p.MicStopReason.PREEMPTED)
        self.assertEqual(self.events[-1]["gaps"], 1)
        self.assertFalse(self.sink.is_open)

    def test_events_say_nothing_about_the_sound(self):
        self.mic.submit(START, start())
        self.mic.submit(DATA, data())
        self.until(lambda: "active" in self.states())
        self.mic.submit(STOP, b"\x01\x00")
        self.until(lambda: self.states()[-1] == "stopped")
        allowed = {"state", "device", "sampleRate", "channels", "gaps", "reason"}
        self.assertEqual(set().union(*self.events) - allowed, set())

    def test_no_sound_ends_the_stream(self):
        self.mic.FIRST_SOUND_TIMEOUT = 0.05
        self.mic.submit(START, start())
        self.until(lambda: self.states()[-1] == "error")
        self.assertEqual(self.controls(), [(1, FAILED, p.MicFailure.UNKNOWN)])
        self.assertFalse(self.sink.is_open)

    def test_packets_of_an_earlier_stream_are_ignored(self):
        self.mic.submit(DATA, data(1))  # Before any START.
        self.mic.submit(START, start(1))
        self.mic.submit(DATA, data(1))
        self.until(lambda: len(self.sink.written) == 1)
        self.mic.submit(STOP, b"\x01\x00")
        self.mic.submit(START, start(2))
        self.mic.submit(DATA, data(1))
        self.mic.submit(DATA, b"\x01")  # Damaged, but not this stream's.
        self.mic.submit(STOP, b"\x01\x00")
        self.mic.submit(DATA, data(2))
        self.until(lambda: len(self.sink.written) == 2)
        self.assertEqual(self.sink.opened[-1].stream_id, 2)
        self.assertTrue(self.sink.is_open)
        self.assertNotIn("error", self.states())

    def test_bad_packets_end_only_the_microphone(self):
        cases = {
            "opus": (START, start(codec=1)),
            "sample rate": (START, start(rate=96000)),
            "channels": (START, start(channels=3)),
            "truncated start": (START, start()[:-1]),
            "short sound": (DATA, data(sound=SOUND[:-2])),
            "long sound": (DATA, data(sound=SOUND + b"\0\0")),
            "oversized sound": (DATA, data(sound=bytes(p.MAX_MIC_PAYLOAD + 1))),
        }
        for name, packet in cases.items():
            with self.subTest(name):
                self.sent.clear()
                self.events.clear()
                self.mic.submit(START, start())
                self.until(lambda: self.sink.is_open)
                self.mic.submit(*packet)
                self.until(lambda: "error" in self.states())
                self.assertIn((1, FAILED, p.MicFailure.INVALID), self.controls())
                self.assertFalse(self.sink.is_open)
                self.assertTrue(self.mic.thread.is_alive())
        # Nothing is left in the way of the next stream.
        self.sink.written.clear()
        self.mic.submit(START, start(9))
        self.mic.submit(DATA, data(9))
        self.until(lambda: self.states()[-1] == "active")

    def test_a_missing_or_failing_microphone_tells_the_tablet(self):
        self.sink.open_problem = MicSinkError(p.MicFailure.DEVICE, "not running")
        self.mic.submit(START, start(1))
        self.until(lambda: self.states()[-1] == "error")
        self.assertEqual(self.events[-1]["detail"], "not running")
        self.assertEqual(self.controls(), [(1, FAILED, p.MicFailure.DEVICE)])
        self.sink.open_problem = None
        self.mic.submit(START, start(2))
        self.until(lambda: self.sink.is_open)
        self.sink.problem = RuntimeError("unexpected")
        self.until(lambda: self.controls()[-1] == (2, FAILED, p.MicFailure.UNKNOWN))
        self.assertFalse(self.sink.is_open)

    def test_a_slow_output_never_blocks_the_reader_and_keeps_the_newest_sound(self):
        self.sink.gate.clear()
        self.mic.submit(START, start())
        self.mic.submit(DATA, data())
        self.until(lambda: self.sink.is_open)
        time.sleep(0.05)  # The first packet is being written.
        began = time.monotonic()
        for index in range(500):
            self.mic.submit(DATA, data(sound=struct.pack("<40h", *[index] * 40)))
        self.assertLess(time.monotonic() - began, 0.5)
        self.assertLessEqual(len(self.mic.queue), self.mic.MAX_PACKETS)
        self.sink.gate.set()
        self.until(lambda: len(self.sink.written) == 11)
        numbers = [struct.unpack_from("<h", pcm)[0] for pcm, _gap in self.sink.written[1:]]
        self.assertEqual(numbers, list(range(490, 500)))
        self.assertEqual([gap for _pcm, gap in self.sink.written[1:]], [True] + [False] * 9)

    def test_a_start_that_waits_is_not_lost_to_the_sound_behind_it(self):
        self.sink.gate.clear()
        self.mic.submit(START, start(1))
        self.mic.submit(DATA, data(1))
        self.until(lambda: self.sink.is_open)
        time.sleep(0.05)
        self.mic.submit(START, start(2))
        for _index in range(50):
            self.mic.submit(DATA, data(2))
        self.sink.gate.set()
        self.until(lambda: self.sink.opened[-1].stream_id == 2 and len(self.sink.written) > 5)

    def test_closing_lets_go_within_a_second(self):
        self.mic.submit(START, start())
        self.mic.submit(DATA, data())
        self.until(lambda: self.sink.is_open)
        began = time.monotonic()
        self.mic.close()
        self.assertLess(time.monotonic() - began, 1)
        self.assertFalse(self.sink.is_open)
        self.assertFalse(self.mic.thread.is_alive())
        self.assertEqual(self.events[-1], {})
        self.mic.submit(START, start())  # Ignored, without an error.


class MicSessionTests(unittest.TestCase):
    """Over a real socket, next to the picture, touch and the camera."""

    # Reuses the fixture without inheriting its tests.
    wait = test_session.SessionTests.wait
    tearDown = test_session.SessionTests.tearDown
    flags = test_camera.CameraSessionTests.flags
    send = test_camera.CameraSessionTests.send

    def setUp(self):
        test_session.SessionTests.setUp(self)
        self.controller.close()
        self.sink, self.camera = FakeSink(), test_camera.FakeSink()
        self.controller = self.make(lambda: self.sink, lambda: self.camera)

    def make(self, mic, camera=lambda: None):
        return HostController(
            self.events.append,
            self.Connection,
            self.Backend,
            camera_factory=camera,
            mic_factory=mic,
        )

    def states(self, kind="mic"):
        return [e[kind].get("state") for e in self.events if e["state"] == kind]

    def test_it_runs_beside_touch_and_the_camera_and_its_failures_stay_its_own(self):
        self.controller.start(Options(mode="mirror"))
        self.wait(lambda: self.touches)
        self.assertEqual(self.flags(), p.CAPS_INPUT | p.CAPS_GESTURES | p.CAPS_CAMERA | p.CAPS_MIC)
        self.assertEqual(self.sink.opened, [])  # Nothing starts until the tablet says so.
        self.send(p.PacketType.CAMERA_START, test_camera.start())
        self.send(p.PacketType.CAMERA_FRAME, test_camera.frame())
        self.wait(lambda: self.states("camera")[-1] == "active")

        self.sink.gate.clear()  # An output that hangs must not hold up touch or the camera.
        self.send(START, start())
        self.send(DATA, data())
        self.wait(lambda: self.sink.is_open)
        before, pictures = len(self.touches), len(self.camera.written)
        self.send(p.PacketType.CAMERA_FRAME, test_camera.frame())
        self.wait(lambda: len(self.touches) > before + 3)
        self.wait(lambda: len(self.camera.written) > pictures)
        self.sink.gate.set()
        self.wait(lambda: CONTROL in self.packets)

        self.send(DATA, b"\x01\xff")
        self.wait(lambda: "error" in self.states())
        before, pictures = len(self.touches), self.packets.count(p.FRAME)
        self.wait(lambda: len(self.touches) > before + 3)
        self.assertGreater(self.packets.count(p.FRAME), pictures)
        self.assertEqual(self.states("camera")[-1], "active")
        self.assertTrue(self.camera.is_open)
        self.assertEqual(len(self.clients), 1)
        self.assertFalse(any(e["state"] == "error" for e in self.events))

        self.send(START, start(2))
        self.send(DATA, data(2))
        self.wait(lambda: self.states()[-1] == "active")
        began = time.monotonic()
        self.controller.pause()
        self.wait(lambda: not self.sink.is_open and not self.camera.is_open)
        self.assertLess(time.monotonic() - began, 1)
        self.assertIn("mic: state=active", self.controller.diagnostics(Options()))

    def test_without_a_virtual_microphone_it_is_not_offered_and_packets_are_ignored(self):
        def broken():
            raise RuntimeError("probe failed")

        for factory in (lambda: None, broken):
            self.controller.close()
            self.controller = self.make(factory)
            self.caps.clear()
            self.touches.clear()
            self.controller.start(Options(mode="mirror"))
            self.wait(lambda: self.touches)
            self.assertEqual(self.flags(), p.CAPS_INPUT | p.CAPS_GESTURES)
            self.send(START, start())
            before = len(self.touches)
            self.wait(lambda: len(self.touches) > before + 3)
            self.assertEqual(self.states(), [])


class AvailabilityTests(unittest.TestCase):
    def test_only_linux_has_a_virtual_microphone(self):
        for platform in ("win32", "darwin"):
            with (
                patch("sys.platform", platform),
                patch.object(pipewire.PipeWireMicSink, "available") as available,
            ):
                self.assertIsNone(create_mic_sink())
                available.assert_not_called()

    def test_without_pipewire_it_is_not_available(self):
        self.assertIsNone(pipewire.connect_daemon({}))
        self.assertIsNone(pipewire.connect_daemon({"XDG_RUNTIME_DIR": "/nonexistent"}))
        with patch.object(pipewire, "connect_daemon", return_value=None):
            self.assertIsNone(pipewire.PipeWireMicSink.available())

    @unittest.skipUnless(hasattr(socket, "AF_UNIX") and os.name != "nt", "Unix sockets")
    def test_the_end_of_pipewire_is_noticed(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as folder:
            server = socket.socket(socket.AF_UNIX)
            self.addCleanup(server.close)
            server.bind(str(Path(folder) / "pipewire-0"))
            server.listen()
            for environ in (
                {"XDG_RUNTIME_DIR": folder},
                {"XDG_RUNTIME_DIR": "/nonexistent", "PIPEWIRE_RUNTIME_DIR": folder},
                {"PIPEWIRE_REMOTE": str(Path(folder) / "pipewire-0")},
            ):
                connection = pipewire.connect_daemon(environ)
                self.addCleanup(connection.close)
                peer, _address = server.accept()
                self.assertFalse(pipewire.daemon_ended(connection))
                peer.close()
                self.assertTrue(pipewire.daemon_ended(connection))


class NoteTests(unittest.TestCase):
    """What the Ubuntu app says. It never needs an administrator, so it only explains."""

    def setUp(self):
        self.addCleanup(set_language, detect_language())

    def test_the_state_comes_from_pipewire_and_gstreamer(self):
        self.assertEqual(mic.inspect(lambda: None, Mock()), Setup.NOT_RUNNING)
        daemon = Mock()
        self.assertEqual(mic.inspect(lambda: daemon, lambda: None), Setup.NO_PLUGINS)
        daemon.close.assert_called_once()
        for usable, state in ((True, Setup.READY), (False, Setup.NO_PLUGINS)):
            with patch.object(pipewire, "has_plugins", return_value=usable):
                self.assertEqual(mic.inspect(lambda: daemon, Mock()), state)

    def test_notes_exist_for_every_state(self):
        for language in ("en", "ko"):
            set_language(language)
            notes = [mic.setup_note(state) for state in Setup]
            notes += [
                mic.mic_note({"state": state, "reason": reason, "device": "x", "detail": "why"})
                for state in ("ready", "starting", "active", "stopped", "error")
                for reason in (0, 1, 2, 4)
            ]
            self.assertTrue(all(notes))
            self.assertFalse(any("·" in note or "{" in note for note in notes))
        self.assertEqual(mic.mic_note({}), "")


if __name__ == "__main__":
    unittest.main()
