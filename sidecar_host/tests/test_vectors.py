import json
import socket
import threading
import unittest
from pathlib import Path

from otter_sidecar import protocol as p
from otter_sidecar.model import Options, Video

VECTORS = json.loads(
    (Path(__file__).resolve().parents[2] / "protocol/vectors/v1.json").read_text(encoding="utf-8")
)


class VectorTests(unittest.TestCase):
    def test_packet_framing(self):
        for case in VECTORS["packets"]:
            with self.subTest(case["name"]):
                left, right = socket.socketpair()
                wire = bytes.fromhex(case["stream"]) + bytes(case.get("padZeros", 0))
                worker = threading.Thread(target=lambda: (right.sendall(wire), right.close()))
                worker.start()
                try:
                    for want in case["expect"]:
                        kind, body = p.read_packet(left, threading.Event())
                        self.assertEqual((kind, len(body)), (want["type"], want["bodyLength"]))
                    error = ValueError if case["end"] == "reject" else ConnectionError
                    self.assertRaises(error, p.read_packet, left, threading.Event())
                finally:
                    worker.join()
                    left.close()

    def test_hello(self):
        for case in VECTORS["hello"]:
            with self.subTest(case["name"]):
                body, want = bytes.fromhex(case["body"]), case["expect"]
                if want is None:
                    self.assertRaises(ValueError, p.Hello.parse, body)
                else:
                    keys = ("width", "height", "fps", "bitrate")
                    self.assertEqual(p.Hello.parse(body), p.Hello(*(want[k] for k in keys)))

    def test_gesture(self):
        for case in VECTORS["gesture"]:
            with self.subTest(case["name"]):
                body, want = bytes.fromhex(case["body"]), case["expect"]
                if want is None:
                    self.assertRaises(ValueError, p.Gesture.parse, body)
                else:
                    keys = ("kind", "phase", "x", "y", "dx", "dy")
                    self.assertEqual(p.Gesture.parse(body), p.Gesture(*(want[k] for k in keys)))

    def test_touch(self):
        for case in VECTORS["touch"]:
            with self.subTest(case["name"]):
                body, want = bytes.fromhex(case["body"]), case["expect"]
                if want is None:
                    self.assertRaises(ValueError, p.Touch.parse, body)
                else:
                    keys = ("action", "tool", "x", "y", "pressure", "tiltX", "tiltY")
                    self.assertEqual(p.Touch.parse(body), p.Touch(*(want[k] for k in keys)))

    def test_host_serializes_canonical_config_and_frame(self):
        for case in VECTORS["config"]:
            if case.get("canonical"):
                with self.subTest(case["name"]):
                    want = case["expect"]
                    video = Video(want["width"], want["height"], want["fps"], 18)
                    wire = p.config(bytes.fromhex(want["sps"]), bytes.fromhex(want["pps"]), video)
                    self.assertEqual(wire, p.packet(p.CONFIG, bytes.fromhex(case["body"])))
        for case in VECTORS["frame"]:
            if case.get("canonical"):
                with self.subTest(case["name"]):
                    want = case["expect"]
                    wire = p.frame([bytes.fromhex(n) for n in want["nals"]], want["pts"])
                    self.assertEqual(wire, p.packet(p.FRAME, bytes.fromhex(case["body"])))

    def test_host_serializes_canonical_caps(self):
        bits = {"extended": p.CAPS_EXTENDED, "input": p.CAPS_INPUT}
        bits |= {"pressure": p.CAPS_PRESSURE, "tilt": p.CAPS_TILT, "gestures": p.CAPS_GESTURES}
        for case in VECTORS["caps"]:
            if case.get("canonical"):
                with self.subTest(case["name"]):
                    want = case["expect"]
                    flags = sum(bit for name, bit in bits.items() if want[name])
                    wire = p.caps(want["os"], flags)
                    self.assertEqual(wire, p.packet(p.CAPS, bytes.fromhex(case["body"])))

    def test_out_of_range_tablet_size_is_fit_like_the_macos_host(self):
        def hello(width, height):
            return p.Hello(width, height, 60, 18)

        def size(video):
            return video.width, video.height

        options = Options()
        self.assertEqual(size(options.resolve(hello(8192, 8192))), (3840, 2400))
        self.assertEqual(size(options.resolve(hello(320, 200))), (1920, 1200))
        self.assertEqual(size(options.resolve(hello(2960, 1848))), (2960, 1848))


if __name__ == "__main__":
    unittest.main()
