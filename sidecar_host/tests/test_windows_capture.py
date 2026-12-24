import ctypes as C
import io
import threading
import unittest
from unittest.mock import Mock, patch

from otter_sidecar.backends import win32 as w
from otter_sidecar.backends import windows
from otter_sidecar.backends.ffmpeg import FfmpegCapture
from otter_sidecar.domain.errors import SetupRequired
from otter_sidecar.domain.model import Options, Rect, Video
from otter_sidecar.protocol import BEGAN, SECONDARY_CLICK, Gesture, Touch

VIDEO = Video(1280, 800, 30, 8)


class User32:
    def __init__(self):
        self.names = {"DISPLAY1": "Real", "DISPLAY2": "Virtual", "DISPLAY3": "Virtual off"}
        self.modes = {
            kind: w.DEVMODE(width=1024, height=768, frequency=60) for kind in self.names.values()
        }
        self.changes = []
        self.result = 0

    def EnumDisplayDevicesW(self, name, index, ptr, flags):
        device = ptr._obj
        if name:
            assert flags == w.EDD_GET_DEVICE_INTERFACE_NAME
            device.id = "path-" + self.names[name]
            return True
        if index >= len(self.names):
            return False
        device.name = list(self.names)[index]
        device.description = kind = self.names[device.name]
        device.flags = {"Real": 5, "Virtual": 1, "Virtual off": 0}[kind]
        return True

    def EnumDisplaySettingsW(self, name, index, ptr):
        if index == w.ENUM_CURRENT_SETTINGS:
            mode = self.modes[self.names[name]]
        elif index == 0:
            mode = w.DEVMODE(width=1280, height=800, frequency=30)
        else:
            return False
        C.memmove(ptr, C.byref(mode), C.sizeof(mode))
        return True

    def ChangeDisplaySettingsExW(self, name, ptr, hwnd, flags, param):
        self.changes.append((name, flags, ptr._obj.width))
        if not flags and not self.result:
            mode = w.DEVMODE.from_buffer_copy(ptr._obj)
            mode.position.x = 1234
            self.modes[self.names[name]] = mode
        return self.result


class WindowsTests(unittest.TestCase):
    def setUp(self):
        self.user = User32()

    def backend(self, mode="extend"):
        with (
            patch.object(windows, "os", name="nt") as system,
            patch.object(windows, "load_user32", return_value=self.user),
            patch.object(windows, "executable", return_value="mock"),
        ):
            system.name = "nt"
            return windows.WindowsBackend(Options(mode=mode), VIDEO, threading.Event(), Mock())

    def test_active_output_readback_and_renumbered_restore(self):
        backend = self.backend()
        backend.prepare()
        self.assertEqual(backend.rect, Rect(1234, 0, 1280, 800))
        self.assertEqual(backend.applied.position.x, 1234)
        self.user.names.update(DISPLAY1="Virtual", DISPLAY2="Real")
        self.user.modes["Real"].frequency += 1
        backend.close()
        self.assertEqual(self.user.changes[-1], ("DISPLAY1", 0, 1024))

    def test_rotation_reconnects_and_preserves_user_change(self):
        for mode, target in (("mirror", "Real"), ("extend", "Virtual")):
            backend = self.backend(mode)
            backend.prepare()
            backend._capture = Mock()
            backend._capture.frames.return_value = iter([[b"a"], [b"b"]])
            with patch.object(windows.time, "monotonic", side_effect=[0, 1, 2]):
                frames = backend.frames()
                self.user.modes[target].frequency += 1
                self.assertEqual(next(frames), [b"a"])
                self.user.modes[target].frequency -= 1
                self.user.modes[target].orientation += 1
                self.assertRaises(RuntimeError, next, frames)
            count = len(self.user.changes)
            backend.close()
            self.assertEqual(len(self.user.changes), count)

    def test_failure_classification(self):
        for result, expected in ((-1, RuntimeError), (-2, SetupRequired)):
            self.user.result = result
            with patch("sys.stderr", io.StringIO()) as log, self.assertRaises(expected) as exc:
                self.backend().prepare()
            self.assertIs(type(exc.exception), expected)
            self.assertIn(f"returned {result}", log.getvalue())
        self.user.result = 0
        backend = self.backend()
        backend.prepare()
        backend.close()
        self.user.result = -2
        with patch("sys.stderr", io.StringIO()) as log, self.assertRaises(SetupRequired):
            self.backend().prepare()
        self.assertIn("returned -2", log.getvalue())
        self.user.names = {"DISPLAY1": "Real"}
        with self.assertRaises(SetupRequired):
            self.backend().prepare()

    def test_partial_secondary_release_survives_swap_change(self):
        for swapped, up in ((0, w.MOUSE_RIGHT_UP), (1, w.MOUSE_LEFT_UP)):
            for retry in ("cancel_input", "close", "touch"):
                with self.subTest(swapped=swapped, retry=retry):
                    backend = self.backend()
                    backend.rect = Rect(0, 0, 1280, 800)
                    metrics = {23: swapped, 76: 0, 77: 0, 78: 1280, 79: 800}
                    self.user.GetSystemMetrics = metrics.__getitem__
                    self.user.SendInput = Mock(
                        side_effect=[1, 0, 0, 1] + ([1] if retry == "touch" else [])
                    )
                    with self.assertRaises(PermissionError):
                        backend.gesture(Gesture(SECONDARY_CLICK, BEGAN, 1, 2, 0, 0))
                    metrics[23] = 1 - swapped
                    if retry == "touch":
                        backend.touch(Touch(1, 0, 1, 2, 0))
                    else:
                        getattr(backend, retry)()
                    self.assertEqual(
                        self.user.SendInput.call_args_list[3].args[1][0].mouse.flags, up
                    )
                    self.assertFalse(backend.secondary_up)

    def test_swap_and_atomic_secondary_click(self):
        backend = self.backend()
        backend.rect = Rect(0, 0, 1280, 800)
        self.user.GetSystemMetrics = lambda index: {23: 1, 76: 0, 77: 0, 78: 1280, 79: 800}[index]
        self.user.SendInput = Mock(side_effect=[1, 0, 1, 2])
        backend.touch(Touch(0, 0, 1, 2, 0))
        backend.cancel_input()
        backend.gesture(Gesture(SECONDARY_CLICK, BEGAN, 1, 2, 0, 0))
        calls = self.user.SendInput.call_args_list
        self.assertEqual([call.args[0] for call in calls], [1, 1, 1, 2])
        self.assertTrue(calls[0].args[1][0].mouse.flags & w.MOUSE_RIGHT_DOWN)
        self.assertEqual(calls[2].args[1][0].mouse.flags, w.MOUSE_RIGHT_UP)
        pair = calls[-1].args[1]
        self.assertTrue(pair[0].mouse.flags & w.MOUSE_LEFT_DOWN)
        self.assertEqual(pair[1].mouse.flags, w.MOUSE_LEFT_UP)


class EncoderTests(unittest.TestCase):
    def capture(self, wifi=False):
        return FfmpegCapture("fake", VIDEO, Rect(0, 0, 1280, 800), threading.Event(), wifi=wifi)

    def test_capture_options(self):
        for wifi, interval in ((True, 1), (False, 2)):
            args = self.capture(wifi)._build_args()
            for flag, expected in (
                ("-fps_mode", "passthrough"),
                ("-maxrate", "8M"),
                ("-bufsize", "4800k"),
                ("-force_key_frames", f"expr:gte(t,n_forced*{interval})"),
                ("-forced-idr", "1"),
            ):
                self.assertEqual(args[args.index(flag) + 1], expected)
            filters = args[args.index("-vf") + 1]
            self.assertIn("out_color_matrix=bt709:out_range=tv", filters)
            self.assertIn("color_primaries=bt709:color_trc=bt709:colorspace=bt709", filters)

    @patch("otter_sidecar.backends.ffmpeg.subprocess.Popen")
    def test_only_permanent_startup_errors_stop_retries(self, popen):
        proc = popen.return_value
        for message, expected in (
            (b"Unknown encoder", SetupRequired),
            (b"Unknown input format", SetupRequired),
            (b"Unrecognized option", SetupRequired),
            (b"desktop unavailable", RuntimeError),
        ):
            proc.stderr = io.BytesIO(message + b"\n" + b"tail\n" * 10)
            proc.stdout = io.BytesIO()
            with self.assertRaises(expected) as exc:
                list(self.capture().frames())
            self.assertIs(type(exc.exception), expected)
        proc.stderr = io.BytesIO(b"Unknown encoder")
        proc.stdout = io.BytesIO(b"data")
        with patch("otter_sidecar.backends.ffmpeg.AnnexB") as parser:
            parser.return_value.feed.return_value = [[b"frame"]]
            with self.assertRaises(RuntimeError) as exc:
                list(self.capture().frames())
            self.assertIs(type(exc.exception), RuntimeError)
