import ctypes as C
import unittest

from otter_sidecar import protocol as p
from otter_sidecar.backends.scroll import WheelSteps
from otter_sidecar.domain.model import Rect


class WheelStepsTests(unittest.TestCase):
    def test_whole_steps_follow_the_finger_and_keep_the_remainder(self):
        wheel = WheelSteps(10)
        self.assertEqual(wheel.add(p.BEGAN, 0, 0), (0, 0))
        self.assertEqual(wheel.add(p.CHANGED, 4, 25), (0, 2))
        self.assertEqual(wheel.add(p.CHANGED, 7, -4), (1, 0))
        self.assertEqual(wheel.add(p.CHANGED, 0, -11), (0, -1))

    def test_a_new_scroll_starts_from_zero(self):
        wheel = WheelSteps(10)
        wheel.add(p.CHANGED, 9, 9)
        self.assertEqual(wheel.add(p.BEGAN, 2, 2), (0, 0))
        wheel.add(p.CHANGED, 9, 0)
        self.assertEqual(wheel.add(p.ENDED, 0, 0), (0, 0))
        self.assertEqual(wheel.add(p.CHANGED, 2, 0), (0, 0))


class WindowsGestureTests(unittest.TestCase):
    """Checks the SendInput records without Windows: user32 is replaced by a recorder."""

    def setUp(self):
        from otter_sidecar.backends.win32 import INPUT
        from otter_sidecar.backends.windows import WindowsBackend

        sent = self.sent = []

        class User32:
            def GetSystemMetrics(self, index):
                return {76: 0, 77: 0, 78: 2000, 79: 1000}[index]

            def SendInput(self, count, pointer, size):
                event = C.cast(pointer, C.POINTER(INPUT)).contents
                sent.append((event.mouse.flags, C.c_int32(event.mouse.data).value))
                return 1

        self.backend = WindowsBackend.__new__(WindowsBackend)
        self.backend.user, self.backend.rect = User32(), Rect(0, 0, 1000, 500)
        self.backend.wheel, self.backend.down = WheelSteps(10), False

    def test_finger_down_scrolls_forward_and_finger_left_scrolls_right(self):
        from otter_sidecar.backends.win32 import MOUSE_HWHEEL, MOUSE_WHEEL

        self.backend.gesture(p.Gesture(p.SCROLL, p.BEGAN, 100, 100, 0, 0))
        # 1311/65535 of 500 px = 10 px down, -1967/65535 of 1000 px = 30 px left
        self.backend.gesture(p.Gesture(p.SCROLL, p.CHANGED, 100, 100, -1967, 1311))
        wheels = [(f & (MOUSE_WHEEL | MOUSE_HWHEEL), d) for f, d in self.sent]
        self.assertEqual(wheels, [(MOUSE_WHEEL, 24), (MOUSE_HWHEEL, 72)])

    def test_secondary_click_presses_and_releases_the_right_button(self):
        from otter_sidecar.backends.win32 import MOUSE_RIGHT_DOWN, MOUSE_RIGHT_UP

        self.backend.gesture(p.Gesture(p.SECONDARY_CLICK, p.BEGAN, 0, 0, 0, 0))
        buttons = [f & (MOUSE_RIGHT_DOWN | MOUSE_RIGHT_UP) for f, _data in self.sent]
        self.assertEqual(buttons, [MOUSE_RIGHT_DOWN, MOUSE_RIGHT_UP])


if __name__ == "__main__":
    unittest.main()
