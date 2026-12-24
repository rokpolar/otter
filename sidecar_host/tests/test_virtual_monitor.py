import ctypes as C
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from otter_sidecar.backends import virtual_monitor, windows
from otter_sidecar.backends import win32 as w
from otter_sidecar.domain.errors import SetupRequired
from otter_sidecar.domain.model import Options, Rect, Video

REAL, VIRTUAL = "Intel Graphics", virtual_monitor.BUNDLED_DRIVER


class Desktop:
    """The parts of Windows that decide which monitors are on, as observed on Windows 11."""

    def __init__(self, virtual_on=False):
        self.on = {REAL: w.DEVMODE(width=2560, height=1440, frequency=60)}
        self.saved = {}
        self.main = REAL
        self.descriptions = [REAL, VIRTUAL]
        self.refuse = 0
        if virtual_on:
            self.on[VIRTUAL] = w.DEVMODE(width=1920, height=1080, frequency=60)

    def EnumDisplayDevicesW(self, name, index, ptr, flags):
        device = ptr._obj
        if name:
            device.id = "path-" + name
            return True
        if index >= len(self.descriptions):
            return False
        device.name = device.description = kind = self.descriptions[index]
        device.flags = (w.DISPLAY_ATTACHED if kind in self.on else 0) | (
            w.DISPLAY_PRIMARY if kind == self.main else 0
        )
        return True

    def EnumDisplaySettingsW(self, name, index, ptr):
        if index == w.ENUM_CURRENT_SETTINGS:
            mode = self.on.get(name)
        elif index == 0:
            mode = w.DEVMODE(width=1280, height=800, frequency=60)
        else:
            mode = None
        if mode:
            C.memmove(ptr, C.byref(mode), C.sizeof(mode))
        return bool(mode)

    def ChangeDisplaySettingsExW(self, name, ptr, hwnd, flags, param):
        if ptr is None:
            self._apply(name, self.saved[name])
            return 0
        mode = w.DEVMODE.from_buffer_copy(ptr._obj)
        if flags & w.CDS_NORESET:
            if not self.refuse:
                self.saved[name] = mode
            return self.refuse
        if mode.width and name not in self.on:
            return -1  # Windows can't attach a monitor in one step.
        if flags & w.CDS_UPDATEREGISTRY:
            self.saved[name] = mode
        if not flags & w.CDS_TEST:
            self._apply(name, mode)
        return 0

    def _apply(self, name, mode):
        if mode.width:
            self.on[name] = mode
        else:
            self.on.pop(name, None)


class VirtualMonitorTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.note = Path(folder.name) / "virtual-monitor.json"
        self.desktop = Desktop()
        self.monitor = virtual_monitor.VirtualMonitor()
        self.addCleanup(self.monitor.hold)  # Leaves no timer behind.
        for change in (
            patch.dict(os.environ, OTTER_CONFIG_DIR=folder.name),
            patch.object(windows, "VIRTUAL_MONITOR", self.monitor),
            patch.object(windows, "executable", return_value="mock"),
            patch.object(windows, "load_user32", side_effect=lambda: self.desktop),
            patch.object(virtual_monitor, "load_user32", side_effect=lambda: self.desktop),
        ):
            change.start()
            self.addCleanup(change.stop)

    def backend(self, mode="extend", **options):
        with patch.object(windows, "os") as system:
            system.name = "nt"
            return windows.WindowsBackend(
                Options(mode=mode, **options), Video(1280, 800, 60, 8), threading.Event(), Mock()
            )

    def test_turned_on_for_the_session_and_off_after_it(self):
        backend = self.backend()
        backend.prepare()
        self.assertEqual(backend.rect, Rect(2560, 0, 1280, 800))
        self.assertIn(VIRTUAL, self.desktop.on)
        self.assertTrue(self.note.exists())

        backend.close()
        self.assertIn(VIRTUAL, self.desktop.on, "A short disconnect must not move its windows")
        self.monitor.turn_off()
        self.assertNotIn(VIRTUAL, self.desktop.on)
        self.assertEqual(self.desktop.saved[VIRTUAL].width, 0)
        self.assertFalse(self.note.exists())

    def test_goes_off_by_itself_after_a_while(self):
        self.monitor.KEEP_ON = 0.01
        backend = self.backend()
        backend.prepare()
        backend.close()
        self.monitor.timer.join(5)
        self.assertNotIn(VIRTUAL, self.desktop.on)

    def test_reconnecting_keeps_it_on(self):
        for _attempt in range(2):
            backend = self.backend()
            backend.prepare()
            self.assertIsNone(self.monitor.timer)
            backend.close()
            timer = self.monitor.timer
        self.backend().prepare()
        # The timer had already fired and was waiting for the lock when the session came back.
        with patch.object(virtual_monitor.threading, "current_thread", return_value=timer):
            self.monitor._expire()
        self.assertIn(VIRTUAL, self.desktop.on)

    def test_one_the_user_keeps_on_is_put_back_not_turned_off(self):
        self.desktop = Desktop(virtual_on=True)
        backend = self.backend()
        backend.prepare()
        self.assertEqual(self.desktop.on[VIRTUAL].height, 800)
        backend.close()
        self.monitor.turn_off()
        self.assertEqual(self.desktop.on[VIRTUAL].height, 1080)
        self.assertIsNone(self.monitor.timer)
        self.assertFalse(self.note.exists())

    def test_next_start_cleans_up_after_a_killed_host(self):
        self.backend().prepare()
        replacement = virtual_monitor.VirtualMonitor()
        replacement.recover()
        self.assertNotIn(VIRTUAL, self.desktop.on)
        self.assertFalse(self.note.exists())
        self.note.write_text("not json", encoding="utf-8")
        replacement.recover()

    def test_main_monitor_stays_on_until_a_later_start(self):
        self.backend().prepare()
        self.desktop.main = VIRTUAL
        self.monitor.turn_off()
        self.assertIn(VIRTUAL, self.desktop.on)
        self.assertTrue(self.note.exists())
        self.desktop.main = REAL
        virtual_monitor.VirtualMonitor().recover()
        self.assertNotIn(VIRTUAL, self.desktop.on)

    def test_failure_leaves_nothing_behind(self):
        for refused, expected in ((-1, RuntimeError), (-2, SetupRequired)):
            self.desktop.refuse = refused
            with patch("sys.stderr"), self.assertRaises(expected) as raised:
                self.backend().prepare()
            self.assertIs(type(raised.exception), expected)
            self.assertNotIn(VIRTUAL, self.desktop.on)
            self.assertFalse(self.note.exists())

    def test_mirror_and_unclear_choices_turn_nothing_on(self):
        self.backend("mirror").prepare()
        self.desktop.descriptions = [REAL, "Virtual A", "Virtual B"]
        with self.assertRaises(SetupRequired):
            self.backend().prepare()
        self.assertEqual(list(self.desktop.on), [REAL])
        self.backend(virtual_display="Virtual B").prepare()
        self.assertEqual(list(self.desktop.on), [REAL, "Virtual B"])

    def test_setup_turns_off_only_the_new_monitor(self):
        self.desktop = Desktop(virtual_on=True)
        self.assertTrue(self.monitor.turn_off_new(0))
        self.assertEqual(list(self.desktop.on), [REAL])
        self.assertFalse(self.monitor.turn_off_new(0))
        self.desktop = Desktop(virtual_on=True)
        self.desktop.main = VIRTUAL
        self.assertFalse(self.monitor.turn_off_new(0))


if __name__ == "__main__":
    unittest.main()
