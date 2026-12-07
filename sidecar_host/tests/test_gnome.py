import os
import threading
import time
import unittest
from unittest.mock import Mock, patch

from otter_sidecar import protocol as p
from otter_sidecar.domain.model import Options, Video


class GnomeInputTests(unittest.TestCase):
    def test_absolute_input_uses_capture_pixels_instead_of_logical_size(self):
        from otter_sidecar.backends.gnome import GnomeBackend

        with patch("otter_sidecar.backends.gnome.GStreamerCapture"):
            capture = GnomeBackend(
                Options(mode="mirror"), Video(1280, 720, 30, 8), threading.Event(), Mock()
            )
        capture.bus = Mock()
        capture.bus.property.return_value = {"size": (960, 540)}
        capture.stream = "/stream"
        capture.remote_session = "/remote"
        capture._on_first_sample((1920, 1080))

        with patch.object(capture, "_call") as notify:
            capture.touch(p.Touch(p.TouchAction.MOVE, p.TouchTool.FINGER, 65535, 65535, 0))
            capture.gesture(p.Gesture(p.SCROLL, p.CHANGED, 65535, 65535, 0, 16384))
        motions = [
            call.args[-1]
            for call in notify.call_args_list
            if call.args[3] == "NotifyPointerMotionAbsolute"
        ]
        self.assertEqual(motions, [("/stream", 1919, 1079), ("/stream", 1919, 1079)])
        self.assertEqual(notify.call_args.args[3], "NotifyPointerAxis")
        self.assertAlmostEqual(notify.call_args.args[-1][1], -540 * 16384 / 65535)


@unittest.skipUnless(os.environ.get("OTTER_TEST_GNOME") == "1", "Headless GNOME integration")
class GnomeTests(unittest.TestCase):
    def test_idle_virtual_display_keeps_frame_cadence(self):
        from otter_sidecar.backends.gnome import GnomeBackend

        for fps in (30, 60):
            with self.subTest(fps=fps):
                capture = GnomeBackend(
                    Options(mode="extend", input_enabled=False),
                    Video(640, 400, fps, 8),
                    threading.Event(),
                    lambda *_args: None,
                )
                gaps = []
                try:
                    capture.prepare()
                    frames = capture.frames()
                    next(frames)
                    started = previous = time.monotonic()
                    # Idle video must arrive regularly, not in delayed batches.
                    while time.monotonic() - started < 3:
                        next(frames)
                        now = time.monotonic()
                        if now - started >= 0.5:
                            gaps.append(now - previous)
                        previous = now
                    self.assertGreater(len(gaps), fps)
                    self.assertLess(max(gaps), 0.15, f"Idle frame gaps: {gaps}")
                    self.assertLess(
                        sum(gap < 0.5 / fps for gap in gaps),
                        len(gaps) * 0.1,
                        f"Idle frames arrived in bursts: {gaps}",
                    )
                finally:
                    capture.close()
                    time.sleep(0.3)

    def test_wayland_virtual_display_capture_input_and_removal(self):
        from otter_sidecar.backends.dbus import SessionBus
        from otter_sidecar.backends.gnome import GnomeBackend

        observer = SessionBus()
        capture = GnomeBackend(
            Options(mode="extend", position="left"),
            Video(1280, 800, 30, 8),
            threading.Event(),
            lambda *_args: None,
        )

        def state():
            return observer.call(
                GnomeBackend.DISPLAY,
                GnomeBackend.DISPLAY_PATH,
                GnomeBackend.DISPLAY,
                "GetCurrentState",
            )

        original = {m[0][0] for m in state()[1]}
        try:
            capture.prepare()
            frames = capture.frames()
            first = next(frames)
            self.assertTrue(any(n[0] & 31 == 5 for n in first))
            current = state()
            self.assertEqual(len(current[1]), len(original) + 1)
            self.assertEqual(len(current[2]), 2)
            virtual = next(
                row for row in current[2] if any(spec[0] not in original for spec in row[5])
            )
            primary = next(row for row in current[2] if row[4])
            self.assertLess(virtual[0], primary[0])
            from otter_sidecar.protocol import Touch

            capture.touch(Touch(0, 0, 32768, 32768, 65535))
            self.assertTrue(capture.down)
            capture.cancel_input()
            self.assertFalse(capture.down)
        finally:
            capture.close()
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if {m[0][0] for m in state()[1]} == original:
                    break
                time.sleep(0.1)
            self.assertEqual({m[0][0] for m in state()[1]}, original)
        finally:
            observer.close()

    def test_wayland_primary_mirror_without_remote_input(self):
        from otter_sidecar.backends.gnome import GnomeBackend

        capture = GnomeBackend(
            Options(mode="mirror", input_enabled=False),
            Video(640, 640, 30, 8),
            threading.Event(),
            lambda *_args: None,
        )
        try:
            video = capture.prepare()
            first = next(capture.frames())
            self.assertTrue(any(n[0] & 31 == 5 for n in first))
            self.assertIsNone(capture.remote_session)
            self.assertEqual((video.width, video.height), (640, 400))
        finally:
            capture.close()

    def test_system_stop_requires_explicit_restart(self):
        from otter_sidecar.backends.gnome import GnomeBackend
        from otter_sidecar.domain.errors import SetupRequired

        capture = GnomeBackend(
            Options(mode="mirror", input_enabled=False),
            Video(640, 640, 30, 8),
            threading.Event(),
            lambda *_args: None,
        )
        try:
            capture.prepare()
            frames = capture.frames()
            next(frames)
            capture._call(
                capture.SCREEN, capture.screen_session, capture.SCREEN + ".Session", "Stop"
            )
            self.assertTrue(capture.closed.wait(3))
            self.assertRaises(SetupRequired, next, frames)
        finally:
            capture.close()
