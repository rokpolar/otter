import json
import socket
import struct
import threading
import unittest
from pathlib import Path

from otter_sidecar import protocol as p
from otter_sidecar.domain.model import Options, TransportConfig, Video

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
        bits |= {"wifiPairing": p.CAPS_WIFI_PAIRING, "camera": p.CAPS_CAMERA, "mic": p.CAPS_MIC}
        for case in VECTORS["caps"]:
            if case.get("canonical"):
                with self.subTest(case["name"]):
                    want = case["expect"]
                    flags = sum(bit for name, bit in bits.items() if want[name])
                    wire = p.caps(want["os"], flags)
                    self.assertEqual(wire, p.packet(p.CAPS, bytes.fromhex(case["body"])))

    def check_parser(self, name, parser, fields):
        """`fields` turns a parsed body into the vector's "expect"."""
        for case in VECTORS[name]:
            with self.subTest(case["name"]):
                body = bytes.fromhex(case["body"])
                if case["expect"] is None:
                    self.assertRaises(ValueError, parser, body)
                else:
                    self.assertEqual(fields(parser(body)), case["expect"])

    def test_camera_from_the_tablet(self):
        self.check_parser(
            "cameraStart",
            p.CameraStart.parse,
            lambda start: {
                "streamId": start.stream_id,
                "facing": start.facing,
                "fps": start.fps,
                "width": start.width,
                "height": start.height,
                "sps": start.sps.hex(),
                "pps": start.pps.hex(),
            },
        )
        self.check_parser(
            "cameraFrame",
            p.CameraFrame.parse,
            lambda frame: {
                "streamId": frame.stream_id,
                "idr": frame.idr,
                "pts": frame.pts_micros,
                "nals": [nal.hex() for nal in frame.nals],
            },
        )
        self.check_parser(
            "cameraStop",
            p.CameraStop.parse,
            lambda stop: {"streamId": stop.stream_id, "reason": stop.reason},
        )

    def test_mic_from_the_tablet(self):
        self.check_parser(
            "micStart",
            p.MicStart.parse,
            lambda start: {
                "streamId": start.stream_id,
                "channels": start.channels,
                "sampleRate": start.sample_rate,
                "frameSamples": start.frame_samples,
            },
        )
        self.check_parser(
            "micStop",
            p.MicStop.parse,
            lambda stop: {"streamId": stop.stream_id, "reason": stop.reason},
        )
        for case in VECTORS["micData"]:
            with self.subTest(case["name"]):
                body, size = bytes.fromhex(case["body"]), case["payloadBytes"]
                if case["expect"] is None:
                    self.assertRaises(ValueError, p.MicData.parse, body, size)
                    continue
                data = p.MicData.parse(body, size)
                got = {"streamId": data.stream_id, "discontinuity": data.discontinuity}
                got |= {"pts": data.pts_micros, "payload": data.payload.hex()}
                self.assertEqual(got, case["expect"])

    def test_no_microphone_packet_passes_the_payload_limit(self):
        start = p.MicStart.parse(struct.pack("<HBBBIH", 1, 1, 0, 2, 48000, 2880))
        self.assertLessEqual(start.payload_bytes, p.MAX_MIC_PAYLOAD)
        size = p.MAX_MIC_PAYLOAD + 2
        self.assertRaises(ValueError, p.MicData.parse, bytes(10 + size), size)

    def test_host_serializes_canonical_mic_control(self):
        for case in VECTORS["micControl"]:
            if case.get("canonical"):
                with self.subTest(case["name"]):
                    want = case["expect"]
                    wire = p.mic_control(want["streamId"], want["kind"], want["value"])
                    body = bytes.fromhex(case["body"])
                    self.assertEqual(wire, p.packet(p.PacketType.MIC_CONTROL, body))

    def test_host_serializes_canonical_camera_control(self):
        for case in VECTORS["cameraControl"]:
            if case.get("canonical"):
                with self.subTest(case["name"]):
                    want = case["expect"]
                    wire = p.camera_control(want["streamId"], want["kind"], want["value"])
                    body = bytes.fromhex(case["body"])
                    self.assertEqual(wire, p.packet(p.PacketType.CAMERA_CONTROL, body))

    def test_out_of_range_tablet_size_is_fit_like_the_macos_host(self):
        def hello(width, height):
            return p.Hello(width, height, 60, 18)

        def size(video):
            return video.width, video.height

        options = Options(resolution="followTablet")
        # Both sides scale together, so the ratio survives the encoder limits.
        self.assertEqual(size(options.resolve(hello(8192, 8192))), (2400, 2400))
        self.assertEqual(size(options.resolve(hello(320, 200))), (1024, 640))
        self.assertEqual(size(options.resolve(hello(2960, 1848))), (2960, 1848))

    def test_default_is_1920_wide_at_the_tablet_ratio(self):
        def size(width, height):
            video = Options().resolve(p.Hello(width, height, 60, 18))
            return video.width, video.height

        self.assertEqual(size(3200, 2000), (1920, 1200))  # 16:10
        self.assertEqual(size(2560, 1440), (1920, 1080))  # 16:9
        self.assertEqual(size(2960, 1848), (1920, 1198))  # 1.6017, even height
        self.assertEqual(size(2800, 1752), (1920, 1200))
        self.assertEqual(size(1280, 800), (1280, 800))  # never upscaled

    def test_fit2560_keeps_the_ratio_and_never_scales_up(self):
        def size(width, height):
            video = Options(resolution="fit2560").resolve(p.Hello(width, height, 60, 18))
            return video.width, video.height

        self.assertEqual(size(3200, 2000), (2560, 1600))
        self.assertEqual(size(2000, 3200), (1600, 2560))
        self.assertEqual(size(2960, 1848), (2560, 1598))
        self.assertEqual(size(2560, 1440), (2560, 1440))
        self.assertEqual(size(1920, 1200), (1920, 1200))
        self.assertEqual(size(4096, 4096), (2400, 2400))

    def test_the_note_names_the_side_that_limits_the_picture(self):
        def note(width, height, resolution, kind="wifi"):
            options = Options(resolution=resolution, transport=TransportConfig(kind))
            return options.resolution_note(p.Hello(width, height, 30, 8))

        for kind in ("wifi", "usb"):
            reduced = note(3200, 2000, "fit1920", kind)
            self.assertIn("3200×2000", reduced)
            self.assertIn("1920×1200", reduced)
            self.assertEqual(note(3200, 2000, "followTablet", kind), "")
            self.assertEqual(note(1920, 1200, "fit1920", kind), "")
            self.assertEqual(note(2560, 1600, "fit2560", kind), "")
            self.assertEqual(note(1591, 1851, "fit1920", kind), "")  # rounded to even
        self.assertIn("2560×1600", note(3200, 2000, "fit2560"))
        # The tablet's Wi-Fi default is 1920, so raising only the host's setting changes nothing.
        for resolution in ("fit2560", "followTablet"):
            self.assertIn("1920×1200", note(1920, 1200, resolution))
            self.assertEqual(note(1920, 1200, resolution, "usb"), "")

    def test_portrait_device_gets_a_portrait_display(self):
        def size(width, height, resolution="fit1920"):
            video = Options(resolution=resolution).resolve(p.Hello(width, height, 60, 18))
            return video.width, video.height

        self.assertEqual(size(1080, 2400), (864, 1920))  # phone held upright
        self.assertEqual(size(2000, 3200), (1200, 1920))
        self.assertEqual(size(2000, 3200, "1600x1000"), (1000, 1600))
        self.assertEqual(size(2000, 3200, "followTablet"), (2000, 3200))
        self.assertEqual(size(3000, 4000, "followTablet"), (2400, 3200))
        # Small or 3:4 screens keep their orientation and ratio (#36), both ways round.
        self.assertEqual(size(480, 854), (640, 1138))
        self.assertEqual(size(854, 480), (1138, 640))
        self.assertEqual(size(480, 854, "1600x1000"), (1000, 1600))
        self.assertEqual(size(3000, 4000), (1440, 1920))
        self.assertEqual(size(4000, 3000), (1920, 1440))


if __name__ == "__main__":
    unittest.main()
