"""Real encoder/decoder check in Ubuntu CI; no desktop or screen permissions."""

import threading
import time
import unittest

from otter_sidecar import protocol
from otter_sidecar.domain.model import Video


class GStreamerTests(unittest.TestCase):
    @unittest.skipUnless(
        __import__("sys").platform.startswith("linux"), "GStreamer integration runs on Ubuntu"
    )
    def test_first_sample_reports_the_size_before_video_scaling(self):
        from otter_sidecar.backends.gstreamer import GStreamerCapture

        capture = GStreamerCapture(threading.Event())
        sizes = []
        try:
            frames = capture.stream(
                "videotestsrc name=capture_source num-buffers=3 ! video/x-raw,width=640,height=400",
                Video(320, 200, 30, 8),
                on_first_sample=sizes.append,
            )
            next(frames)
            next(frames)
            self.assertEqual(sizes, [(640, 400)])
        finally:
            capture.interrupt()

    @unittest.skipUnless(
        __import__("sys").platform.startswith("linux"), "GStreamer integration runs on Ubuntu"
    )
    def test_encoded_frames_follow_their_clock_instead_of_bursting(self):
        from otter_sidecar.backends.gstreamer import GStreamerCapture

        capture = GStreamerCapture(threading.Event())
        arrived = []
        try:
            frames = capture.stream(
                "videotestsrc num-buffers=12 is-live=false pattern=ball",
                Video(320, 200, 30, 8),
            )
            for _ in range(3):
                next(frames)
                arrived.append(time.monotonic())
        finally:
            capture.interrupt()
        # Fast producers must not turn correctly timestamped video into a burst
        # of frames delivered to the tablet as quickly as encoding permits.
        self.assertGreaterEqual(arrived[-1] - arrived[0], 0.05)

    @unittest.skipUnless(
        __import__("sys").platform.startswith("linux"), "GStreamer integration runs on Ubuntu"
    )
    def test_actual_encoded_access_units_config_and_decode(self):
        from otter_sidecar.backends.gstreamer import GStreamerCapture

        video = Video(640, 640, 30, 8)
        capture = GStreamerCapture(threading.Event())
        units = []
        try:
            iterator = capture.stream("videotestsrc num-buffers=6 is-live=true pattern=ball", video)
            for unit in iterator:
                units.append(unit)
                if len(units) == 3:
                    break
        finally:
            capture.interrupt()
        self.assertEqual(len(units), 3)
        sps = next(n for n in units[0] if n[0] & 31 == 7)
        pps = next(n for n in units[0] if n[0] & 31 == 8)
        self.assertEqual(protocol.config(sps, pps, video)[4], protocol.CONFIG)
        self.assertEqual(protocol.frame(units[0], 0)[13], 1)
        Gst = capture.Gst
        pipeline = Gst.parse_launch(
            "appsrc name=input format=time ! h264parse ! avdec_h264 ! appsink name=decoded sync=false"
        )
        try:
            pipeline.set_state(Gst.State.PLAYING)
            source = pipeline.get_by_name("input")
            source.set_property(
                "caps", Gst.Caps.from_string("video/x-h264,stream-format=byte-stream,alignment=au")
            )
            for i, unit in enumerate(units):
                data = b"".join(b"\x00\x00\x00\x01" + nal for nal in unit)
                buffer = Gst.Buffer.new_allocate(None, len(data), None)
                buffer.fill(0, data)
                buffer.pts = i * Gst.SECOND // 30
                source.emit("push-buffer", buffer)
            source.emit("end-of-stream")
            sample = pipeline.get_by_name("decoded").emit("try-pull-sample", 5 * Gst.SECOND)
            self.assertIsNotNone(sample)
            self.assertIn("width=(int)640", sample.get_caps().to_string())
        finally:
            pipeline.set_state(Gst.State.NULL)
