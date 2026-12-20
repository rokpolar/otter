import threading
import time
import unittest
from unittest.mock import Mock

from otter_sidecar import protocol as p
from otter_sidecar.application import VideoSender
from otter_sidecar.domain.model import Video


class VideoSenderTests(unittest.TestCase):
    def setUp(self):
        self.sock = Mock()
        self.video = Video(1280, 800, 30, 8)
        self.caps = p.caps(p.HOST_LINUX, p.CAPS_INPUT)
        self.first = threading.Event()
        self.sender = VideoSender(
            self.sock, self.video, Mock(), time.monotonic(), self.first, self.caps
        )

    def test_waits_for_both_parameter_sets_and_a_keyframe(self):
        self.sender.send([b"\x67a"])
        self.sender.send([b"\x65a"])
        self.sender.send([b"\x68b", b"\x41b"])
        self.sock.sendall.assert_not_called()
        self.assertFalse(self.first.is_set())

        self.sender.send([b"\x65c", b"\x41c"])
        self.sender.send([b"\x41d"])
        setup, keyframe, delta = [call.args[0] for call in self.sock.sendall.call_args_list]
        self.assertEqual(setup, self.caps + p.config(b"\x67a", b"\x68b", self.video))
        self.assertEqual((keyframe[4], keyframe[13], delta[13]), (p.FRAME, 1, 0))
        self.assertTrue(self.first.is_set())

    def test_changed_parameter_sets_resend_only_config(self):
        for sps in (b"\x67a", b"\x67a", b"\x67b"):
            self.sender.send([sps, b"\x68b", b"\x65c"])
        packets = [call.args[0] for call in self.sock.sendall.call_args_list]
        self.assertEqual(
            [wire[4] for wire in packets], [p.CAPS, p.FRAME, p.FRAME, p.CONFIG, p.FRAME]
        )
        self.assertEqual(packets[3], p.config(b"\x67b", b"\x68b", self.video))

    def test_empty_nal_is_rejected_before_writing_configuration(self):
        with self.assertRaises(ValueError):
            self.sender.send([b"\x67a", b"\x68b", b"\x65c", b""])
        self.sock.sendall.assert_not_called()
