import os
import threading
import time
import unittest
from unittest.mock import Mock, patch

from otter_sidecar import protocol as p
from otter_sidecar.domain.errors import SetupRequired
from otter_sidecar.domain.model import Options, Video
from otter_sidecar.i18n import _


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


def monitor(connector, modes, current):
    """A GetCurrentState monitor. `modes`: {id: (width, height, scales)}."""
    return (
        (connector, "V", "P", "S"),
        [
            (mode, w, h, 60.0, 1.0, scales, {"is-current": True} if mode == current else {})
            for mode, (w, h, scales) in modes.items()
        ],
        {},
    )


def logical(x, y, scale, transform, primary, *connectors):
    return (x, y, scale, transform, primary, [(name, "V", "P", "S") for name in connectors], {})


class GnomeExtendTests(unittest.TestCase):
    """Mutter's D-Bus answers are scripted; no GNOME needed."""

    MODES = {
        "4k@60": (3840, 2160, [1.0, 1.5, 2.0]),
        "4k@120": (3840, 2160, [1.0, 1.5, 2.0]),
    }
    VIRTUAL = monitor("Meta-0", {"v": (1280, 800, [1.0])}, "v")

    def backend(self, *states, position="right"):
        from otter_sidecar.backends.gnome import GnomeBackend

        with patch("otter_sidecar.backends.gnome.GStreamerCapture"):
            capture = GnomeBackend(
                Options(mode="extend", position=position),
                Video(1280, 800, 30, 8),
                threading.Event(),
                Mock(),
            )
        capture.bus = Mock()
        answers = iter(states)
        self.calls = []

        def call(_service, _path, _interface, method, _signature=None, args=()):
            self.calls.append((method, args))
            return next(answers) if method == "GetCurrentState" else None

        capture._call = call
        return capture

    def arrange(self, before, after, position="right"):
        capture = self.backend(after, position=position)
        capture.initial_state = before
        capture.initial_connectors = {"DP-1"}
        capture._arrange_virtual_monitor()
        method, args = self.calls[-1]
        self.assertEqual(method, "ApplyMonitorsConfig")
        self.assertEqual(args[1], 1)  # Temporary.
        return capture, args[2]

    def before(self, scale=1.5, transform=1, mode="4k@120"):
        return (
            1,
            [monitor("DP-1", self.MODES, mode)],
            [logical(0, 0, scale, transform, True, "DP-1")],
            {"layout-mode": 1},
        )

    def after(self, modes=None):
        """Mutter put the monitor back to its default mode, scale 1 and no rotation."""
        return (
            2,
            [monitor("DP-1", modes or self.MODES, "4k@60"), self.VIRTUAL],
            [
                logical(0, 0, 1.0, 0, True, "DP-1"),
                logical(3840, 0, 1.0, 0, False, "Meta-0"),
            ],
            {"layout-mode": 1},
        )

    def test_several_monitors_are_refused_before_anything_is_created(self):
        monitors = [monitor(name, self.MODES, "4k@60") for name in ("DP-1", "DP-2")]
        layouts = {
            "side by side": [
                logical(0, 0, 1.0, 0, True, "DP-1"),
                logical(3840, 0, 1.0, 0, False, "DP-2"),
            ],
            "cloned": [logical(0, 0, 1.0, 0, True, "DP-1", "DP-2")],
        }
        for name, layout in layouts.items():
            with self.subTest(name):
                capture = self.backend((1, monitors, layout, {}))
                with (
                    patch("otter_sidecar.backends.gnome.SessionBus"),
                    self.assertRaises(SetupRequired) as raised,
                ):
                    capture.prepare()
                self.assertEqual(
                    str(raised.exception),
                    _(
                        "Arrange multiple monitors in the system display settings, then share with Mirror."
                    ),
                )
                self.assertEqual([method for method, _args in self.calls], ["GetCurrentState"])

    def test_the_monitor_keeps_its_mode_scale_and_rotation(self):
        # 3840x2160 turned 90 degrees at 150% is 1440x2560.
        primary = (1.5, 1, True, [("DP-1", "4k@120", {})])
        virtual = (1.0, 0, False, [("Meta-0", "v", {})])
        for position, monitor_at, virtual_at in (
            ("right", (0, 0), (1440, 0)),
            ("below", (0, 0), (0, 2560)),
            ("left", (1280, 0), (0, 0)),
            ("above", (0, 800), (0, 0)),
        ):
            with self.subTest(position):
                capture, applied = self.arrange(self.before(), self.after(), position)
                self.assertEqual(applied, [(*monitor_at, *primary), (*virtual_at, *virtual)])
                self.assertEqual(capture.applied, applied)
                self.assertEqual(capture.restore, [(0, 0, *primary), (1440, 0, *virtual)])

    def test_an_unchanged_monitor_is_restored_to_the_layout_mutter_made(self):
        capture, _applied = self.arrange(self.before(1.0, 0, "4k@60"), self.after(), "left")
        self.assertEqual(capture.restore, capture._layout(self.after()))

    def test_a_mode_or_scale_no_longer_offered_is_not_requested(self):
        gone = {"4k@60": self.MODES["4k@60"]}
        unscaled = {**gone, "4k@120": (3840, 2160, [1.0])}
        for modes in (gone, unscaled):
            _capture, applied = self.arrange(self.before(), self.after(modes))
            self.assertEqual(applied[0], (0, 0, 1.0, 0, True, [("DP-1", "4k@60", {})]))
            self.assertEqual(applied[1][:2], (3840, 0))


@unittest.skipUnless(
    os.environ.get("OTTER_TEST_NATIVE_GNOME_CURSOR") == "1",
    "Requires native GNOME 50.1 Wayland with one physical display and a hardware cursor",
)
class GnomeCursorTests(unittest.TestCase):
    def test_motion_without_click_erases_old_cursor_from_decoded_video(self):
        from otter_sidecar.backends.gnome import GnomeBackend

        video = Video(640, 400, 30, 8)
        capture = GnomeBackend(Options(mode="extend"), video, threading.Event(), Mock())
        gst = capture.gst.Gst
        decoder = gst.parse_launch(
            "appsrc name=encoded is-live=true format=time "
            "caps=video/x-h264,stream-format=byte-stream,alignment=au"
            " ! avdec_h264 max-threads=1 ! videoconvert ! video/x-raw,format=GRAY8"
            " ! appsink name=decoded sync=false"
        )
        source = decoder.get_by_name("encoded")
        sink = decoder.get_by_name("decoded")

        def snapshot():
            latest = None
            deadline = time.monotonic() + 0.7
            while time.monotonic() < deadline:
                access_unit = b"".join(b"\x00\x00\x00\x01" + nal for nal in next(frames))
                buffer = gst.Buffer.new_wrapped(access_unit)
                self.assertEqual(source.emit("push-buffer", buffer), gst.FlowReturn.OK)
                sample = sink.emit("try-pull-sample", 30 * gst.MSECOND)
                if sample is not None:
                    decoded = sample.get_buffer()
                    latest = decoded.extract_dup(0, decoded.get_size())
            self.assertIsNotNone(latest)
            return latest

        def changed_pixels(before, after, x, y):
            return sum(
                abs(before[index] - after[index]) > 48
                for row in range(y - 8, y + 30)
                for index in range(row * video.width + x - 8, row * video.width + x + 30)
            )

        def move(x, y):
            nx = round(x * 65535 / (video.width - 1))
            ny = round(y * 65535 / (video.height - 1))
            capture.touch(p.Touch(p.TouchAction.MOVE, p.TouchTool.FINGER, nx, ny, 0))

        try:
            decoder.set_state(gst.State.PLAYING)
            capture.prepare()
            frames = capture.frames()
            background = snapshot()
            move(160, 100)
            left = snapshot()
            move(480, 280)
            right = snapshot()
            self.assertGreaterEqual(changed_pixels(background, left, 160, 100), 8)
            self.assertGreaterEqual(changed_pixels(background, right, 480, 280), 8)
            self.assertLess(changed_pixels(background, right, 160, 100), 8)
            self.assertLess(changed_pixels(background, left, 480, 280), 8)
        finally:
            capture.close()
            decoder.set_state(gst.State.NULL)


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
                    source = capture.gst.pipeline.get_by_name("capture_source")
                    if not source.get_factory().check_version(1, 6, 12):
                        if source.find_property("use-bufferpool"):
                            self.assertFalse(source.get_property("use-bufferpool"))
                        else:
                            self.assertTrue(source.get_property("always-copy"))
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
