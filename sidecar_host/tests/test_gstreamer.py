"""Real encoder/decoder check in Ubuntu CI; no desktop or screen permissions."""

import threading
import unittest

from otter_sidecar import protocol
from otter_sidecar.model import Options, Video


class GStreamerTests(unittest.TestCase):
    @unittest.skipUnless(
        __import__("sys").platform.startswith("linux"), "GStreamer integration runs on Ubuntu"
    )
    def test_actual_encoded_access_units_config_and_decode(self):
        from otter_sidecar.capture import Capture

        class Pattern(Capture):
            def cancel_input(self):
                pass

        capture = Pattern(
            Options(mode="mirror"), Video(640, 640, 30, 8), threading.Event(), lambda *_: None
        )
        units = []
        try:
            iterator = capture._capture("videotestsrc num-buffers=6 is-live=true pattern=ball")
            for unit in iterator:
                units.append(unit)
                if len(units) == 3:
                    break
        finally:
            capture.close()
        self.assertEqual(len(units), 3)
        sps = next(n for n in units[0] if n[0] & 31 == 7)
        pps = next(n for n in units[0] if n[0] & 31 == 8)
        self.assertEqual(protocol.config(sps, pps, capture.video)[4], protocol.CONFIG)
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
