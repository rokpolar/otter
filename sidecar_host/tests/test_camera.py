"""The tablet camera on the host: stream rules, isolation from the display, and the virtual camera."""

import os
import struct
import threading
import time
import unittest

import test_session
from otter_sidecar import protocol as p
from otter_sidecar.application.camera import CameraReceiver
from otter_sidecar.application.controller import HostController
from otter_sidecar.backends import v4l2
from otter_sidecar.domain.model import Options, Video
from otter_sidecar.domain.ports import CameraSink, CameraSinkError

SPS, PPS = b"\x67\x42\xc0\x1f", b"\x68\xce\x3c\x80"
IDR, DELTA = b"\x65\x88\x84", b"\x41\x9a"
START, FRAME, STOP = p.CAMERA_PACKETS
CONTROL = p.PacketType.CAMERA_CONTROL
READY, FAILED, REQUEST_IDR, BITRATE_CAP = p.CameraControlKind


def start(stream=1, width=1280, height=720, sps=SPS, pps=PPS):
    head = struct.pack("<HBBBBHH", 1, stream, 0, 0, 30, width, height)
    return head + struct.pack("<H", len(sps)) + sps + struct.pack("<H", len(pps)) + pps


def frame(nal=IDR, stream=1):
    flags = nal[0] & 31 == 5
    return struct.pack("<BBQHI", stream, flags, 0, 1, len(nal)) + nal


class FakeSink(CameraSink):
    label = "Otter Camera"

    def __init__(self):
        self.opened, self.written, self.closes = [], [], 0
        self.accept = self.delivers = True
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

    def write(self, nals):
        self.gate.wait(5)
        if self.accept:
            self.written.append(nals)
        return self.accept

    def poll(self):
        if self.problem and self.is_open:
            raise self.problem
        return self.delivers and bool(self.written)

    def close(self):
        self.closes += 1
        self.is_open = False


def wait(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return False


class CameraReceiverTests(unittest.TestCase):
    def setUp(self):
        self.sink, self.sent, self.events = FakeSink(), [], []
        self.congested = False
        self.camera = CameraReceiver(
            self.sink, self.sent.append, self.events.append, lambda: self.congested
        )
        self.addCleanup(self.camera.close)
        self.addCleanup(self.sink.gate.set)

    def controls(self):
        return [struct.unpack("<BBI", wire[5:]) for wire in self.sent]

    def until(self, predicate):
        self.assertTrue(
            wait(predicate), f"{self.events} {self.controls()} written={self.sink.written}"
        )

    def states(self):
        return [event.get("state") for event in self.events]

    def test_start_picture_stop(self):
        self.assertEqual(self.states(), ["ready"])
        self.camera.submit(START, start(7))
        self.camera.submit(FRAME, frame(IDR, 7))
        self.camera.submit(FRAME, frame(DELTA, 7))
        self.until(lambda: "active" in self.states() and len(self.sink.written) == 2)
        # The parameter sets come from START and go in front of every IDR.
        self.assertEqual(self.sink.written, [(SPS, PPS, IDR), (DELTA,)])
        self.assertEqual(self.controls(), [(7, READY, 0)])
        self.camera.submit(STOP, b"\x07\x03")
        self.until(lambda: self.states()[-1] == "stopped")
        self.assertEqual(self.events[-1]["reason"], p.CameraStopReason.THERMAL)
        self.assertFalse(self.sink.is_open)

    def test_ready_waits_for_a_picture(self):
        self.sink.delivers = False
        self.camera.submit(START, start())
        self.camera.submit(FRAME, frame())
        self.until(lambda: self.sink.written)
        self.assertEqual(self.controls(), [])
        self.sink.delivers = True
        self.until(lambda: self.controls() == [(1, READY, 0)])

    def test_no_picture_ends_the_stream(self):
        self.camera.FIRST_PICTURE_TIMEOUT = 0.05
        self.camera.submit(START, start())
        self.until(lambda: self.states()[-1] == "error")
        self.assertEqual(self.controls(), [(1, FAILED, p.CameraFailure.DECODER)])
        self.assertFalse(self.sink.is_open)

    def test_packets_of_an_earlier_stream_are_ignored(self):
        self.camera.submit(FRAME, frame(IDR, 1))  # Before any START.
        self.camera.submit(START, start(1))
        self.camera.submit(FRAME, frame(IDR, 1))
        self.until(lambda: len(self.sink.written) == 1)
        self.camera.submit(STOP, b"\x01\x00")
        self.camera.submit(START, start(2))
        self.camera.submit(FRAME, frame(IDR, 1))
        self.camera.submit(FRAME, b"\x01")  # Damaged, but not this stream's.
        self.camera.submit(STOP, b"\x01\x00")
        self.camera.submit(FRAME, frame(IDR, 2))
        self.until(lambda: len(self.sink.written) == 2)
        self.assertEqual([opened.stream_id for opened in self.sink.opened][-1], 2)
        self.assertTrue(self.sink.is_open)
        self.assertNotIn("error", self.states())

    def test_bad_packets_end_only_the_camera(self):
        cases = {
            "size": (START, start(1, width=3840)),
            "truncated start": (START, start(1)[:-2]),
            "oversized start": (START, start(1) + bytes(p.MAX_CAMERA_PACKET)),
            "truncated frame": (FRAME, frame()[:-1]),
            "oversized frame": (FRAME, frame(IDR + bytes(p.MAX_CAMERA_PACKET))),
        }
        for name, packet in cases.items():
            with self.subTest(name):
                self.sent.clear()
                self.events.clear()
                self.camera.submit(START, start(1))
                self.until(lambda: self.sink.is_open)
                self.camera.submit(*packet)
                self.until(lambda: "error" in self.states())
                self.assertIn((1, FAILED, p.CameraFailure.INVALID), self.controls())
                self.assertFalse(self.sink.is_open)
                self.assertTrue(self.camera.thread.is_alive())
        # Nothing is left in the way of the next stream.
        self.sink.written.clear()
        self.camera.submit(START, start(9))
        self.camera.submit(FRAME, frame(IDR, 9))
        self.until(lambda: self.states()[-1] == "active")

    def test_a_missing_or_failing_camera_tells_the_tablet(self):
        self.sink.open_problem = CameraSinkError(p.CameraFailure.DEVICE, "in use")
        self.camera.submit(START, start(1))
        self.until(lambda: self.states()[-1] == "error")
        self.assertEqual(self.events[-1]["detail"], "in use")
        self.assertEqual(self.controls(), [(1, FAILED, p.CameraFailure.DEVICE)])
        self.sink.open_problem = None
        self.camera.submit(START, start(2))
        self.until(lambda: self.sink.is_open)
        self.sink.problem = RuntimeError("unexpected")
        self.until(lambda: self.controls()[-1] == (2, FAILED, p.CameraFailure.UNKNOWN))
        self.assertFalse(self.sink.is_open)

    def test_a_slow_decoder_never_blocks_the_reader_and_resumes_at_an_idr(self):
        self.sink.gate.clear()
        self.camera.submit(START, start())
        self.camera.submit(FRAME, frame())
        self.until(lambda: self.sink.is_open)
        began = time.monotonic()
        for _index in range(500):
            self.camera.submit(FRAME, frame(DELTA))
        self.assertLess(time.monotonic() - began, 0.5)
        self.assertLessEqual(len(self.camera.queue), self.camera.MAX_FRAMES)
        self.sink.gate.set()
        self.until(lambda: (1, REQUEST_IDR, 0) in self.controls())
        time.sleep(0.05)
        written = len(self.sink.written)
        self.camera.submit(FRAME, frame(DELTA))
        time.sleep(0.05)
        self.assertEqual(len(self.sink.written), written)
        self.camera.submit(FRAME, frame(IDR))
        self.camera.submit(FRAME, frame(DELTA))
        self.until(lambda: self.sink.written[-2:] == [(SPS, PPS, IDR), (DELTA,)])

    def test_a_full_decoder_asks_for_an_idr_but_not_for_every_frame(self):
        self.sink.accept = False
        self.camera.submit(START, start())
        for _index in range(20):
            self.camera.submit(FRAME, frame(IDR))
            time.sleep(0.005)
        self.until(lambda: self.controls())
        self.assertEqual(self.controls(), [(1, REQUEST_IDR, 0)])

    def test_the_camera_gives_way_when_wifi_is_congested(self):
        self.camera.submit(START, start())
        self.camera.submit(FRAME, frame())
        self.until(lambda: self.controls() == [(1, READY, 0)])
        self.congested = True
        self.until(lambda: len(self.controls()) == 2)
        time.sleep(0.25)
        self.assertEqual(self.controls()[1:], [(1, BITRATE_CAP, 1500)])

    def test_closing_lets_go_within_a_second(self):
        self.camera.submit(START, start())
        self.camera.submit(FRAME, frame())
        self.until(lambda: self.sink.is_open)
        began = time.monotonic()
        self.camera.close()
        self.assertLess(time.monotonic() - began, 1)
        self.assertFalse(self.sink.is_open)
        self.assertFalse(self.camera.thread.is_alive())
        self.assertEqual(self.events[-1], {})
        self.camera.submit(START, start())  # Ignored, without an error.


class CameraSessionTests(unittest.TestCase):
    """Over a real socket, next to the picture and touch."""

    # Reuses the fixture without inheriting its tests.
    wait = test_session.SessionTests.wait
    tearDown = test_session.SessionTests.tearDown

    def setUp(self):
        test_session.SessionTests.setUp(self)
        self.controller.close()
        self.sink = FakeSink()
        self.controller = self.make(lambda: self.sink)

    def make(self, factory):
        return HostController(
            self.events.append,
            self.Connection,
            self.Backend,
            camera_factory=factory,
            mic_factory=lambda: None,
        )

    def flags(self):
        return struct.unpack_from("<I", self.caps[-1], 3)[0]

    def send(self, kind, body):
        self.clients[-1].peer.sendall(p.packet(kind, body))

    def camera_states(self):
        return [e["camera"].get("state") for e in self.events if e["state"] == "camera"]

    def test_camera_runs_beside_touch_and_failures_leave_the_display_alone(self):
        self.controller.start(Options(mode="mirror"))
        self.wait(lambda: self.touches)
        self.assertEqual(self.flags(), p.CAPS_INPUT | p.CAPS_GESTURES | p.CAPS_CAMERA)
        self.assertEqual(self.sink.opened, [])  # Nothing starts until the tablet says so.

        self.sink.gate.clear()  # A decoder that hangs must not hold up touch.
        self.send(START, start())
        self.send(FRAME, frame())
        self.wait(lambda: self.sink.is_open)
        before = len(self.touches)
        self.wait(lambda: len(self.touches) > before + 3)
        self.sink.gate.set()
        self.wait(lambda: CONTROL in self.packets)

        self.send(FRAME, b"\x01\xff")
        self.wait(lambda: "error" in self.camera_states())
        before, pictures = len(self.touches), self.packets.count(p.FRAME)
        self.wait(lambda: len(self.touches) > before + 3)
        self.assertGreater(self.packets.count(p.FRAME), pictures)
        self.assertEqual(len(self.clients), 1)
        self.assertFalse(any(e["state"] == "error" for e in self.events))

        self.send(START, start(2))
        self.send(FRAME, frame(IDR, 2))
        self.wait(lambda: self.camera_states()[-1] == "active")
        began = time.monotonic()
        self.controller.pause()
        self.wait(lambda: not self.sink.is_open)
        self.assertLess(time.monotonic() - began, 1)
        report = self.controller.diagnostics(Options())
        self.assertIn("camera: state=active", report)

    def test_without_a_virtual_camera_nothing_is_offered_and_packets_are_ignored(self):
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
            self.assertEqual(self.camera_states(), [])


class LoopbackDeviceTests(unittest.TestCase):
    CAPTURE, OUTPUT = v4l2.CAP_VIDEO_CAPTURE, v4l2.CAP_VIDEO_OUTPUT

    def find(self, *devices):
        known = {f"/dev/video{index}": device for index, device in enumerate(devices)}

        def query(path):
            driver, label, capabilities = known[path]
            return v4l2.VideoDevice(path, driver, label, capabilities) if driver else None

        found = v4l2.find_device(known, query)
        return found and found.path

    def test_otters_own_device_comes_first_then_an_unused_one(self):
        obs = (v4l2.LOOPBACK_DRIVER, "OBS Virtual Camera", self.OUTPUT)
        otter = (v4l2.LOOPBACK_DRIVER, "Otter Camera", self.OUTPUT)
        self.assertEqual(self.find(obs, otter), "/dev/video1")
        self.assertEqual(self.find(obs), "/dev/video0")
        both = self.OUTPUT | self.CAPTURE
        self.assertEqual(self.find((v4l2.LOOPBACK_DRIVER, "Otter Camera", both)), "/dev/video0")

    def test_devices_in_use_and_real_cameras_are_left_alone(self):
        self.assertIsNone(self.find())
        self.assertIsNone(self.find((v4l2.LOOPBACK_DRIVER, "OBS Virtual Camera", self.CAPTURE)))
        self.assertIsNone(self.find((v4l2.LOOPBACK_DRIVER, "Otter Camera", self.CAPTURE)))
        shared = (v4l2.LOOPBACK_DRIVER, "Dummy", self.CAPTURE | self.OUTPUT)
        self.assertIsNone(self.find(shared))
        self.assertIsNone(self.find(("uvcvideo", "Otter Camera", self.OUTPUT)))
        self.assertIsNone(self.find((None, "", 0)))  # Gone, or not writable.


def gstreamer():
    # Also runs where GStreamer is installed on a Mac: OTTER_TEST_GSTREAMER=1.
    if os.uname().sysname != "Linux" and os.environ.get("OTTER_TEST_GSTREAMER") != "1":
        return None
    return v4l2.load_gstreamer()


@unittest.skipUnless(hasattr(os, "uname") and gstreamer(), "needs GStreamer")
class CameraPipelineTests(unittest.TestCase):
    """Real H.264 through the real decoder, into a file instead of a kernel device."""

    DEVICE = v4l2.VideoDevice("/dev/video9", v4l2.LOOPBACK_DRIVER, "Otter Camera", 2)

    def setUp(self):
        self.Gst = v4l2.load_gstreamer()

    def encode(self, width, height, frames=12):
        from otter_sidecar.backends.gstreamer import GStreamerCapture

        capture = GStreamerCapture(threading.Event())
        try:
            source = f"videotestsrc num-buffers={frames} pattern=ball"
            video = Video(width, height, 30, 3)
            for nals in capture.stream(source, video):
                yield [nal for nal in nals if nal[0] & 31 in (1, 5, 7, 8)]
        except Exception:
            return  # The end of the test pattern.
        finally:
            capture.interrupt()

    def sink(self, output="fakesink name=out sync=false", decoder=None):
        sink = v4l2.V4l2CameraSink(
            self.Gst,
            decoder or v4l2.find_decoder(self.Gst),
            self.DEVICE,
            find=lambda: self.DEVICE,
            output=lambda _path: output,
        )
        self.addCleanup(sink.close)
        return sink

    def feed(self, sink, width, height, announced=None):
        units = iter(self.encode(width, height))
        first = next(units)
        sps = next(nal for nal in first if nal[0] & 31 == 7)
        pps = next(nal for nal in first if nal[0] & 31 == 8)
        sink.open(p.CameraStart(1, 0, 30, *(announced or (width, height)), sps, pps))
        sink.write(tuple(first))
        for unit in units:
            sink.write(tuple(unit))

    def output_caps(self, sink):
        self.assertTrue(wait(sink.poll, 10), "no picture came out of the decoder")
        pad = sink.pipeline.get_by_name("out").get_static_pad("sink")
        return pad.get_current_caps().to_string()

    def test_every_installed_decoder_makes_a_picture_for_the_camera(self):
        for decoder in (*v4l2.DECODERS, "decodebin"):
            if not self.Gst.ElementFactory.find(decoder):
                continue
            with self.subTest(decoder):
                sink = self.sink(decoder=decoder)
                self.feed(sink, 1280, 720)
                caps = self.output_caps(sink)
                self.assertIn("format=(string)YUY2", caps)
                self.assertIn("width=(int)1280, height=(int)720", caps)
                began = time.monotonic()
                sink.close()
                self.assertLess(time.monotonic() - began, 1)

    def test_the_camera_keeps_the_announced_size(self):
        sink = self.sink()
        self.feed(sink, 640, 480, announced=(1280, 720))
        self.assertIn("width=(int)1280, height=(int)720", self.output_caps(sink))

    def test_a_larger_picture_than_allowed_is_refused_before_decoding(self):
        sink = self.sink()
        self.feed(sink, 2560, 1440, announced=(1280, 720))
        with self.assertRaises(CameraSinkError) as error:
            wait(sink.poll, 10)
        self.assertEqual(error.exception.failure, p.CameraFailure.DECODER)

    def test_a_device_that_cannot_be_written_is_a_device_failure(self):
        sink = self.sink(output="filesink location=/nonexistent/otter")
        with self.assertRaises(CameraSinkError) as error:
            self.feed(sink, 320, 240)
            wait(sink.poll, 10)
        self.assertEqual(error.exception.failure, p.CameraFailure.DEVICE)

    def test_a_taken_device_is_reported_when_the_camera_starts(self):
        sink = self.sink()
        sink.find = lambda: None
        with self.assertRaises(CameraSinkError):
            self.feed(sink, 320, 240)


if __name__ == "__main__":
    unittest.main()
