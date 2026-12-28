import ctypes as C
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from otter_sidecar.application.streaming import StreamingSession
from otter_sidecar.backends import win32 as w
from otter_sidecar.backends import windows
from otter_sidecar.backends.windows_pen import WindowsPen, scale_pressure, scale_tilt
from otter_sidecar.domain.errors import SetupRequired
from otter_sidecar.domain.model import Options, Rect, Video
from otter_sidecar.protocol import BEGAN, SCROLL, SECONDARY_CLICK, CapsFlag, Gesture, HostOs, caps
from otter_sidecar.protocol.packets import Touch, TouchAction, TouchTool
from test_windows_capture import User32 as DisplayUser32

HOVER = w.POINTER_FLAG_UPDATE | w.POINTER_FLAG_INRANGE
CONTACT = w.POINTER_FLAG_INRANGE | w.POINTER_FLAG_INCONTACT | w.POINTER_FLAG_FIRSTBUTTON
DOWN = w.POINTER_FLAG_DOWN | CONTACT
MOVE = w.POINTER_FLAG_UPDATE | CONTACT
UP = w.POINTER_FLAG_UP | w.POINTER_FLAG_INRANGE
CANCEL = UP | w.POINTER_FLAG_CANCELED
LEAVE = w.POINTER_FLAG_UPDATE
TILT = w.PEN_MASK_TILT_X | w.PEN_MASK_TILT_Y


class User32:
    def __init__(self):
        self.events = []
        self.errors = []
        self.error = 0
        self.destroyed = []
        self.created = []
        self.handles = [42]
        self.used = []

    def CreateSyntheticPointerDevice(self, kind, count, mode):
        self.created.append((kind, count, mode))
        return self.handles.pop(0) if self.handles else 0

    def InjectSyntheticPointerInput(self, handle, ptr, count):
        assert handle and handle not in self.destroyed and count == 1
        if self.errors:
            self.error = self.errors.pop(0)
            return 0
        info = w.POINTER_TYPE_INFO.from_buffer_copy(ptr._obj)
        assert info.type == info.penInfo.pointerInfo.pointerType == w.PT_PEN
        self.events.append(info.penInfo)
        self.used.append(handle)
        return 1

    def DestroySyntheticPointerDevice(self, handle):
        self.destroyed.append(handle)

    @property
    def flags(self):
        return [event.pointerInfo.pointerFlags for event in self.events]

    @property
    def points(self):
        return [
            (e.pointerInfo.ptPixelLocation.x, e.pointerInfo.ptPixelLocation.y) for e in self.events
        ]


def touch(action, tool=TouchTool.STYLUS, pressure=65535, tilt_x=127, tilt_y=-127):
    return Touch(action, tool, 0, 0, pressure, tilt_x, tilt_y)


class LayoutTests(unittest.TestCase):
    @unittest.skipUnless(C.sizeof(C.c_void_p) == 8, "64-bit layout")
    def test_sizes_and_offsets_match_winuser(self):
        for struct, size in (
            (w.POINT, 8),
            (w.RECT, 16),
            (w.POINTER_INFO, 96),
            (w.POINTER_PEN_INFO, 120),
            (w.POINTER_TOUCH_INFO, 144),
            (w.POINTER_TYPE_INFO, 152),
        ):
            self.assertEqual(C.sizeof(struct), size, struct.__name__)
        for struct, offsets in (
            (
                w.POINTER_INFO,
                {
                    "pointerFlags": 12,
                    "sourceDevice": 16,
                    "hwndTarget": 24,
                    "ptPixelLocation": 32,
                    "dwTime": 64,
                    "PerformanceCount": 80,
                    "ButtonChangeType": 88,
                },
            ),
            (
                w.POINTER_PEN_INFO,
                {"penFlags": 96, "penMask": 100, "pressure": 104, "tiltX": 112, "tiltY": 116},
            ),
            (w.POINTER_TOUCH_INFO, {"rcContact": 104, "orientation": 136, "pressure": 140}),
            (w.POINTER_TYPE_INFO, {"type": 0, "pointerInfo": 8, "touchInfo": 8, "penInfo": 8}),
        ):
            for name, offset in offsets.items():
                self.assertEqual(getattr(struct, name).offset, offset, name)

    def test_binding_declares_the_api_or_tolerates_its_absence(self):
        user = Mock()
        w.bind_synthetic_pointer(user)
        self.assertIs(user.CreateSyntheticPointerDevice.restype, w.W.HANDLE)
        self.assertEqual(len(user.InjectSyntheticPointerInput.argtypes), 3)
        self.assertIsNone(user.DestroySyntheticPointerDevice.restype)
        w.bind_synthetic_pointer(SimpleNamespace())


class ScaleTests(unittest.TestCase):
    def test_pressure(self):
        for raw, expected in ((0, 0), (32768, 512), (65535, 1024), (-1, 0), (70000, 1024)):
            self.assertEqual(scale_pressure(raw), expected)

    def test_tilt(self):
        for raw, expected in ((-127, -90), (0, 0), (127, 90), (-128, -90), (200, 90), (64, 45)):
            self.assertEqual(scale_tilt(raw), expected)


class CreateTests(unittest.TestCase):
    def test_success(self):
        user = User32()
        pen = WindowsPen.create(user)
        self.assertEqual(pen.handle, 42)
        self.assertEqual(user.created, [(w.PT_PEN, 1, w.POINTER_FEEDBACK_DEFAULT)])

    def test_unavailable(self):
        self.assertIsNone(WindowsPen.create(SimpleNamespace()))
        for behavior in ({"return_value": 0}, {"return_value": None}, {"side_effect": OSError}):
            user = SimpleNamespace(CreateSyntheticPointerDevice=Mock(**behavior))
            self.assertIsNone(WindowsPen.create(user))


class PenTests(unittest.TestCase):
    def setUp(self):
        self.user = User32()
        self.pen = WindowsPen(self.user, 42, lambda: self.user.error)
        sleep = patch("otter_sidecar.backends.windows_pen.time.sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def inject(self, action, x=0, y=0, **fields):
        self.pen.inject(touch(action, **fields), x, y)

    def test_full_stroke(self):
        self.inject(TouchAction.HOVER, -5, 6)
        self.assertEqual((self.pen.in_range, self.pen.in_contact), (True, False))
        self.inject(TouchAction.DOWN, 10, 20)
        self.assertTrue(self.pen.in_contact)
        self.inject(TouchAction.MOVE, 30, 40, pressure=32768)
        self.inject(TouchAction.UP, 31, 41)
        self.assertEqual((self.pen.in_range, self.pen.in_contact), (True, False))
        self.pen.cancel()
        self.assertEqual((self.pen.in_range, self.pen.in_contact), (False, False))

        self.assertEqual(self.user.flags, [HOVER, DOWN, MOVE, UP, LEAVE])
        # The pen lifts where it last was: Windows can reject an UP anywhere else.
        self.assertEqual(self.user.points, [(-5, 6), (10, 20), (30, 40), (30, 40), (30, 40)])
        self.assertEqual([e.pressure for e in self.user.events], [0, 1024, 512, 0, 0])
        pressed = TILT | w.PEN_MASK_PRESSURE
        self.assertEqual(
            [e.penMask for e in self.user.events],
            [TILT, pressed, pressed, TILT, w.PEN_MASK_NONE],
        )
        self.assertEqual((self.user.events[1].tiltX, self.user.events[1].tiltY), (90, -90))

        self.pen.cancel()
        self.assertEqual(len(self.user.events), 5)

    def test_repeated_down_starts_a_new_stroke(self):
        self.inject(TouchAction.DOWN, 1, 1)
        self.inject(TouchAction.DOWN, 500, 500)
        self.assertEqual(self.user.flags, [DOWN, CANCEL, LEAVE, DOWN])
        self.assertEqual(self.user.points, [(1, 1)] * 3 + [(500, 500)])

    def fail_to_release(self):
        """A stylus stroke at (1, 1) that neither UP nor cancel() can end."""
        self.inject(TouchAction.DOWN, 1, 1)
        self.user.errors = [w.ERROR_ACCESS_DENIED] * 2
        with self.assertRaises(PermissionError):
            self.inject(TouchAction.UP, 1, 1)
        with self.assertRaises(PermissionError):
            self.pen.cancel()
        self.assertTrue(self.pen.in_contact and self.pen.needs_reset)

    def test_down_after_a_failed_release_ends_the_old_stroke_first(self):
        self.fail_to_release()
        self.inject(TouchAction.DOWN, 500, 500, tool=TouchTool.ERASER)
        self.assertEqual(DOWN, 0x10016)
        self.assertEqual(self.user.flags, [DOWN, CANCEL, LEAVE, DOWN])
        self.assertEqual(self.user.points, [(1, 1)] * 3 + [(500, 500)])
        eraser = w.PEN_FLAG_INVERTED | w.PEN_FLAG_ERASER
        self.assertEqual([e.penFlags for e in self.user.events], [0, 0, 0, eraser])
        self.assertEqual(self.user.destroyed, [])
        self.assertFalse(self.pen.needs_reset)

    def test_down_replaces_a_device_that_stays_stuck(self):
        self.fail_to_release()
        self.user.errors = [w.ERROR_ACCESS_DENIED]
        self.user.handles = [43]
        self.inject(TouchAction.DOWN, 500, 500, tool=TouchTool.ERASER)
        self.assertEqual(self.user.destroyed, [42])
        self.assertEqual(list(zip(self.user.used, self.user.flags)), [(42, DOWN), (43, DOWN)])
        self.assertEqual(self.user.points[-1], (500, 500))
        self.assertFalse(self.pen.needs_reset)

    def test_failed_replacement_sends_nothing_and_is_retried(self):
        self.fail_to_release()
        self.user.errors = [w.ERROR_ACCESS_DENIED]
        self.user.handles = []
        for action in (TouchAction.DOWN, TouchAction.MOVE):
            with self.assertRaisesRegex(OSError, "CreateSyntheticPointerDevice"):
                self.inject(action, 500, 500, tool=TouchTool.ERASER)
            self.pen.cancel()  # The session does this after every failure.
        self.assertEqual(self.user.flags, [DOWN])
        self.assertEqual(self.user.destroyed, [42])

        self.user.handles = [43]
        self.inject(TouchAction.MOVE, 500, 500)
        self.inject(TouchAction.DOWN, 500, 500)
        self.assertEqual(self.user.flags, [DOWN, HOVER, DOWN])

    def test_closing_a_lost_device_does_not_bring_it_back(self):
        self.fail_to_release()
        self.user.errors = [w.ERROR_ACCESS_DENIED]
        self.user.handles = []
        with self.assertRaises(OSError):
            self.inject(TouchAction.DOWN)
        self.pen.close()
        self.assertFalse(self.pen.needs_reset)
        self.assertEqual(self.user.destroyed, [42])

    def test_tool_change_during_contact_starts_a_new_stroke(self):
        flags = {
            TouchTool.STYLUS: w.PEN_FLAG_NONE,
            TouchTool.ERASER: w.PEN_FLAG_INVERTED | w.PEN_FLAG_ERASER,
        }
        for old, new in (
            (TouchTool.STYLUS, TouchTool.ERASER),
            (TouchTool.ERASER, TouchTool.STYLUS),
        ):
            for action in (TouchAction.MOVE, TouchAction.DOWN):
                with self.subTest(old=old, action=action):
                    self.pen.cancel()
                    self.user.events.clear()
                    self.inject(TouchAction.DOWN, 1, 1, tool=old)
                    self.inject(action, 2, 2, tool=new)
                    self.assertEqual(self.user.flags, [DOWN, UP, DOWN])
                    self.assertEqual(self.user.points, [(1, 1), (1, 1), (2, 2)])
                    self.assertEqual(
                        [e.penFlags for e in self.user.events], [flags[old], flags[old], flags[new]]
                    )

    def test_tool_change_replaces_a_stuck_device(self):
        self.inject(TouchAction.DOWN, 1, 1)
        self.user.errors = [w.ERROR_ACCESS_DENIED]
        self.user.handles = [43]
        self.inject(TouchAction.MOVE, 2, 2, tool=TouchTool.ERASER)
        self.assertEqual(self.user.destroyed, [42])
        self.assertEqual(list(zip(self.user.used, self.user.flags)), [(42, DOWN), (43, DOWN)])

    def test_hover_during_contact_lifts_first(self):
        self.inject(TouchAction.DOWN, 1, 2)
        self.inject(TouchAction.HOVER, 3, 4)
        self.assertEqual(self.user.flags, [DOWN, UP, HOVER])
        self.assertEqual(self.user.points, [(1, 2), (1, 2), (3, 4)])
        self.assertFalse(self.pen.in_contact)

    def test_up_and_move_without_contact(self):
        self.inject(TouchAction.UP)
        self.assertEqual(self.user.events, [])
        self.inject(TouchAction.MOVE)
        self.assertEqual(self.user.flags, [HOVER])
        self.assertEqual(self.user.events[0].pressure, 0)

    def test_eraser_flags_last_through_cancel(self):
        self.inject(TouchAction.DOWN, 7, 8, tool=TouchTool.ERASER)
        self.pen.cancel()
        self.assertEqual(self.user.flags, [DOWN, CANCEL, LEAVE])
        self.assertEqual(self.user.points, [(7, 8)] * 3)
        eraser = w.PEN_FLAG_INVERTED | w.PEN_FLAG_ERASER
        self.assertEqual([e.penFlags for e in self.user.events], [eraser] * 3)
        self.inject(TouchAction.HOVER)
        self.assertEqual(self.user.events[-1].penFlags, w.PEN_FLAG_NONE)

    def test_blocked_input_is_a_permission_error_and_keeps_state(self):
        for error in (w.ERROR_ACCESS_DENIED, 0):
            self.user.errors = [error]
            with self.assertRaises(PermissionError):
                self.inject(TouchAction.DOWN)
            self.assertEqual((self.pen.in_range, self.pen.in_contact), (False, False))

    def test_other_errors_report_the_code(self):
        self.user.errors = [87]
        with self.assertRaisesRegex(OSError, "87") as caught:
            self.inject(TouchAction.DOWN)
        self.assertNotIsInstance(caught.exception, PermissionError)

    def test_not_ready_is_retried(self):
        self.user.errors = [w.ERROR_NOT_READY] * 2
        self.inject(TouchAction.DOWN)
        self.assertEqual(self.user.flags, [DOWN])
        self.user.errors = [w.ERROR_NOT_READY] * 4
        with self.assertRaises(OSError):
            self.inject(TouchAction.MOVE)

    def test_failed_cancel_can_be_retried(self):
        self.inject(TouchAction.DOWN)
        self.user.errors = [w.ERROR_ACCESS_DENIED]
        with self.assertRaises(PermissionError):
            self.pen.cancel()
        self.assertTrue(self.pen.in_contact)
        self.pen.cancel()
        self.assertEqual(self.user.flags, [DOWN, CANCEL, LEAVE])

    def test_close_twice_destroys_once(self):
        self.inject(TouchAction.DOWN)
        self.pen.close()
        self.pen.close()
        self.assertEqual(self.user.flags, [DOWN, CANCEL, LEAVE])
        self.assertEqual(self.user.destroyed, [42])
        self.assertIsNone(self.pen.handle)

    def test_close_destroys_the_device_when_release_fails(self):
        self.inject(TouchAction.DOWN)
        self.user.errors = [w.ERROR_ACCESS_DENIED]
        with self.assertRaises(PermissionError):
            self.pen.close()
        self.assertEqual(self.user.destroyed, [42])
        self.pen.close()
        self.assertEqual(self.user.destroyed, [42])


class BackendUser32(DisplayUser32):
    """Records pen and mouse events in one list, so that their order can be checked."""

    def __init__(self):
        super().__init__()
        self.handle = 42
        self.log = []
        self.destroyed = []
        self.metrics = {76: 0, 77: 0, 78: 2280, 79: 1568}
        self.blocked = False

    def GetSystemMetrics(self, index):
        return self.metrics.get(index, 0)

    def CreateSyntheticPointerDevice(self, kind, count, mode):
        return self.handle

    def InjectSyntheticPointerInput(self, handle, ptr, count):
        if self.blocked:
            return 0
        info = w.POINTER_TYPE_INFO.from_buffer_copy(ptr._obj).penInfo.pointerInfo
        point = info.ptPixelLocation
        self.log.append(("pen", info.pointerFlags, point.x, point.y))
        return 1

    def DestroySyntheticPointerDevice(self, handle):
        self.destroyed.append(handle)

    def SendInput(self, count, events, size):
        for index in range(count):
            flags = events[index].mouse.flags
            self.log.append(("mouse", flags & ~(w.MOUSE_ABSOLUTE | w.MOUSE_VIRTUAL_DESKTOP)))
        return count


class WindowsBackendTests(unittest.TestCase):
    RECT = Rect(1000, 500, 1280, 800)

    def setUp(self):
        self.user = BackendUser32()
        last_error = patch.object(C, "get_last_error", return_value=0, create=True)
        last_error.start()
        self.addCleanup(last_error.stop)

    def backend(self, prepare=True, **options):
        with (
            patch.object(windows, "os") as system,
            patch.object(windows, "load_user32", return_value=self.user),
            patch.object(windows, "executable", return_value="mock"),
        ):
            system.name = "nt"
            backend = windows.WindowsBackend(
                Options(**{"mode": "mirror", **options}),
                Video(1280, 800, 30, 8),
                threading.Event(),
                Mock(),
            )
        if prepare:
            backend.prepare()
            backend.rect = self.RECT
        return backend

    def stylus(self, backend, action, tool=TouchTool.STYLUS, x=65535, y=65535):
        backend.touch(Touch(action, tool, x, y, 65535))

    def test_supports_pen_follows_device_creation(self):
        for mode in ("mirror", "extend"):
            backend = self.backend(prepare=False, mode=mode)
            self.assertFalse(backend.supports_pen)
            backend.prepare()
            self.assertTrue(backend.supports_pen)
            backend.close()
            self.assertFalse(backend.supports_pen)
        self.assertEqual(self.user.destroyed, [42, 42])

    def test_no_pen_device_falls_back_to_the_mouse(self):
        self.user.handle = 0
        with self.assertLogs(windows.__name__, "WARNING"):
            backend = self.backend()
        self.assertFalse(backend.supports_pen)
        self.stylus(backend, TouchAction.DOWN)
        self.assertEqual(self.user.log, [("mouse", w.MOUSE_MOVE | w.MOUSE_LEFT_DOWN)])
        backend.close()
        self.assertEqual(self.user.destroyed, [])

    def test_no_device_without_input_or_after_a_failed_prepare(self):
        self.user.CreateSyntheticPointerDevice = Mock(return_value=42)
        self.assertFalse(self.backend(input_enabled=False).supports_pen)
        self.user.names = {"DISPLAY1": "Real"}
        backend = self.backend(prepare=False, mode="extend")
        with self.assertRaises(SetupRequired):
            backend.prepare()
        self.assertFalse(backend.supports_pen)
        self.user.CreateSyntheticPointerDevice.assert_not_called()

    def test_stylus_and_eraser_use_screen_pixels(self):
        for tool in (TouchTool.STYLUS, TouchTool.ERASER):
            with self.subTest(tool=tool):
                self.user.log.clear()
                backend = self.backend()
                self.stylus(backend, TouchAction.DOWN, tool)
                self.stylus(backend, TouchAction.MOVE, tool, 0, 0)
                self.assertEqual(
                    self.user.log, [("pen", DOWN, 2279, 1299), ("pen", MOVE, 1000, 500)]
                )

    def test_finger_and_gesture_release_the_pen_first(self):
        released = [("pen", CANCEL, 2279, 1299), ("pen", LEAVE, 2279, 1299)]
        click = [("mouse", w.MOUSE_MOVE | w.MOUSE_RIGHT_DOWN), ("mouse", w.MOUSE_RIGHT_UP)]
        for send, expected in (
            (
                lambda b: self.stylus(b, TouchAction.DOWN, TouchTool.FINGER),
                [("mouse", w.MOUSE_MOVE | w.MOUSE_LEFT_DOWN)],
            ),
            (lambda b: b.gesture(Gesture(SECONDARY_CLICK, BEGAN, 0, 0, 0, 0)), click),
            (lambda b: b.gesture(Gesture(SCROLL, BEGAN, 0, 0, 0, 0)), []),
        ):
            backend = self.backend()
            self.stylus(backend, TouchAction.DOWN)
            self.user.log.clear()
            send(backend)
            self.assertEqual(self.user.log, released + expected)

    def test_stylus_releases_pressed_mouse_buttons_first(self):
        backend = self.backend()
        self.stylus(backend, TouchAction.DOWN, TouchTool.FINGER)
        backend.secondary_up = w.MOUSE_RIGHT_UP
        self.user.log.clear()
        self.stylus(backend, TouchAction.DOWN)
        self.assertEqual(
            self.user.log,
            [
                ("mouse", w.MOUSE_RIGHT_UP),
                ("mouse", w.MOUSE_LEFT_UP),
                ("pen", DOWN, 2279, 1299),
            ],
        )
        self.assertFalse(backend.down or backend.secondary_up)

    def test_cancel_input_releases_the_pen_and_keeps_the_device(self):
        backend = self.backend()
        self.stylus(backend, TouchAction.DOWN)
        backend.cancel_input()
        self.assertEqual([event[1] for event in self.user.log], [DOWN, CANCEL, LEAVE])
        self.assertTrue(backend.supports_pen)
        self.assertEqual(self.user.destroyed, [])

    def test_close_restores_the_display_when_the_pen_is_stuck(self):
        backend = self.backend(mode="extend")
        self.stylus(backend, TouchAction.DOWN)
        self.user.blocked = True
        with (
            patch.object(windows.VIRTUAL_MONITOR, "release") as release,
            self.assertLogs("otter_sidecar", "WARNING"),
        ):
            backend.close()
        release.assert_called_once_with()
        self.assertEqual(self.user.changes[-1], ("DISPLAY2", 0, 1024))
        self.assertEqual(self.user.destroyed, [42])
        self.assertFalse(backend.supports_pen)
        backend.close()
        self.assertEqual(self.user.destroyed, [42])


class CapabilityTests(unittest.TestCase):
    def test_pressure_and_tilt_need_a_pen_and_input(self):
        pointer = CapsFlag.INPUT | CapsFlag.GESTURES
        for supports_pen, input_enabled, expected in (
            (True, True, pointer | CapsFlag.PRESSURE | CapsFlag.TILT),
            (False, True, pointer),
            (None, True, pointer),
            (True, False, CapsFlag.NONE),
            (False, False, CapsFlag.NONE),
        ):
            with self.subTest(supports_pen=supports_pen, input_enabled=input_enabled):
                options = Options(mode="mirror", input_enabled=input_enabled)
                session = StreamingSession(options, threading.Event(), Mock(), Mock(), Mock())
                session.capture = (
                    SimpleNamespace()
                    if supports_pen is None
                    else SimpleNamespace(supports_pen=supports_pen)
                )
                with patch("otter_sidecar.application.streaming.sys.platform", "win32"):
                    self.assertEqual(session._capabilities(), caps(HostOs.WINDOWS, expected))


if __name__ == "__main__":
    unittest.main()
