import socket
import struct
import threading
import unittest

from otter_sidecar import protocol as p
from otter_sidecar.backends.x11 import outputs
from otter_sidecar.domain.model import Options, Rect, Video, adjacent
from otter_sidecar.protocol.h264 import AnnexB


class ProtocolTests(unittest.TestCase):
    def test_android_hello_golden_bytes(self):
        # Android HelloMessage.serialize(): version, width, height, density, fps, bitrate, LE.
        body = bytes.fromhex("010080070000b0040000400100001e001200")
        self.assertEqual(p.Hello.parse(body), p.Hello(1920, 1200, 30, 18))
        self.assertEqual(p.Hello.parse(body[:14]).fps, 60)
        self.assertRaises(ValueError, p.Hello.parse, b"\x02\x00" + body[2:])
        self.assertRaises(ValueError, p.Hello.parse, body[:13])

    def test_fragmented_socket_reads_and_config_wire_layout(self):
        wire = p.config(b"\x67\x64\x00\x28", b"\x68\xee", Video(1920, 1200, 30, 18))
        expected = bytes.fromhex("1500000002040067640028020068ee80070000b00400001e00")
        self.assertEqual(wire, expected)
        left, right = socket.socketpair()
        left.settimeout(0.05)

        def send():
            for part in wire:
                right.sendall(bytes([part]))
            right.close()

        worker = threading.Thread(target=send)
        worker.start()
        try:
            kind, body = p.read_packet(left, threading.Event())
            self.assertEqual(kind, p.CONFIG)
            self.assertEqual(body, expected[5:])
        finally:
            left.close()
            worker.join()

    def test_malformed_lengths_eof_and_cancel(self):
        for length in (0, p.MAX_PACKET + 1):
            left, right = socket.socketpair()
            right.sendall(struct.pack("<I", length))
            with left, right:
                self.assertRaises(ValueError, p.read_packet, left, threading.Event())
        left, right = socket.socketpair()
        right.sendall(b"\x02\x00")
        right.close()
        with left:
            self.assertRaises(ConnectionError, p.read_packet, left, threading.Event())
        stop = threading.Event()
        stop.set()
        self.assertRaises(InterruptedError, p.read_exact, None, 4, stop)

    def test_frame_layout_accepted_by_android(self):
        wire = p.frame([b"\x65\x88\x84", b"\x06\x01"], 123456)
        self.assertEqual(struct.unpack_from("<I", wire)[0], len(wire) - 4)
        self.assertEqual(wire[4], p.FRAME)
        self.assertEqual(struct.unpack_from("<QBH", wire, 5), (123456, 1, 2))
        self.assertEqual(struct.unpack_from("<I", wire, 16)[0], 3)
        self.assertEqual(wire[20:23], b"\x65\x88\x84")
        touch = p.Touch.parse(bytes.fromhex("0101ffff00800080c07f"))
        self.assertEqual((touch.x, touch.y, touch.tilt_x, touch.tilt_y), (65535, 32768, -64, 127))
        self.assertRaises(ValueError, p.Touch.parse, b"\x04" + b"\x00" * 9)


class ParserTests(unittest.TestCase):
    def test_split_every_byte_and_mixed_start_codes(self):
        nals = [
            b"\x09\xf0",
            b"\x67\x64\x28",
            b"\x68\xee",
            b"\x65\x88\x84",
            b"\x09\xf0",
            b"\x41\x9a",
        ]
        stream = b"".join(
            (b"\x00\x00\x01" if i % 2 else b"\x00\x00\x00\x01") + nal for i, nal in enumerate(nals)
        )
        for split in range(1, len(stream) + 1):
            parser, result = AnnexB(), []
            for offset in range(0, len(stream), split):
                result += parser.feed(stream[offset : offset + split])
            result += parser.feed(b"", final=True)
            self.assertEqual(result, [nals[:4], nals[4:]], f"chunk size {split}")

    def test_unbounded_or_invalid_encoder_data_rejected(self):
        self.assertRaises(ValueError, AnnexB().feed, b"x" * (p.MAX_PACKET + 1))
        self.assertRaises(ValueError, p.config, b"", b"\x68", Video(1280, 800, 30, 8))
        self.assertRaises(ValueError, p.frame, [], 0)


class SettingsTests(unittest.TestCase):
    def test_options_strict_validation(self):
        for values in (
            {"mode": "silent-mirror"},
            {"fps": True},
            {"fps": "60"},
            {"bitrate": 101},
            {"serial": "tablet\nother"},
            {"input_enabled": "false"},
            {"resolution": "1x1"},
        ):
            self.assertRaises(ValueError, Options.parse, values)
        self.assertEqual(Options.parse({"mode": "mirror", "input_enabled": False}).mode, "mirror")

    def test_aspect_ratio_and_endpoint_coordinates(self):
        self.assertEqual(Video(1920, 1200, 30, 18).fit(2560, 1440), Video(1920, 1080, 30, 18))
        rect = adjacent(Rect(0, 0, 1920, 1080), 1280, 800, "left")
        self.assertEqual(rect.point(0, 0), (-1280, 0))
        self.assertEqual(rect.point(65535, 65535), (-1, 799))

    def test_xrandr_negative_coordinates_and_no_physical_fallback(self):
        result = outputs(
            "eDP-1 connected primary 1920x1080+0+0\n  1920x1080 60.00*\nVIRTUAL1 connected 1280x800-1280+0\nHDMI-1 disconnected\n"
        )
        self.assertEqual(result[0].name, "eDP-1")
        self.assertTrue(result[0].primary)
        self.assertEqual(result[0].rect, Rect(0, 0, 1920, 1080))
        self.assertEqual((result[0].mode, result[0].rate), ("1920x1080", "60.00"))
        self.assertEqual(result[1][2], Rect(-1280, 0, 1280, 800))
        self.assertIsNone(result[2][2])

    def test_xrandr_restores_a_rotated_monitor_by_mode_name(self):
        result = outputs(
            "HDMI-1 connected primary 1080x1920+0+0 left (normal left inverted right x axis y axis) 527mm x 296mm\n"
            "   1920x1080     60.00*+  50.00\n"
            "   1280x720      60.00\n"
            "DP-2 connected 1920x1080+1080+0 inverted X axis (normal left inverted right x axis y axis) 0mm x 0mm\n"
            "   1920x1080     59.94*\n"
            "VIRTUAL1 disconnected (normal left inverted right x axis y axis)\n"
        )
        rotated, flipped, virtual = result
        self.assertEqual(rotated.rect, Rect(0, 0, 1080, 1920))
        self.assertEqual(
            rotated.restore_args(),
            ["--output", "HDMI-1", "--mode", "1920x1080", "--rate", "60.00", "--rotate", "left"]
            + ["--reflect", "normal", "--pos", "0x0", "--primary"],
        )
        self.assertEqual(flipped.restore_args()[6:10], ["--rotate", "inverted", "--reflect", "x"])
        self.assertEqual(virtual.restore_args(), ["--output", "VIRTUAL1", "--off"])

    def test_xrandr_without_a_mode_line_unrotates_the_geometry(self):
        (row,) = outputs("HDMI-1 connected 1080x1920+0+0 right (normal left)\n")
        self.assertEqual(row.restore_args()[2:4], ["--mode", "1920x1080"])

    def test_gnome_mirror_keeps_a_rotated_monitor_upright(self):
        from otter_sidecar.backends.gnome import oriented

        requested = Video(1920, 1200, 60, 20)
        for transform in (1, 3, 5, 7):
            self.assertEqual(
                requested.fit(*oriented(1920, 1080, transform)), Video(674, 1200, 60, 20)
            )
        for transform in (0, 2, 4, 6):
            self.assertEqual(
                requested.fit(*oriented(1920, 1080, transform)), Video(1920, 1080, 60, 20)
            )


if __name__ == "__main__":
    unittest.main()
