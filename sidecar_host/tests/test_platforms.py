import ctypes
import json
import os
import subprocess
import sys
import threading
import unittest
from pathlib import Path

from otter_sidecar.model import Options, Video


class RuntimeTests(unittest.TestCase):
    def test_cli_quit_and_eof_exit_cleanly(self):
        launcher = Path(__file__).resolve().parents[1] / "sidecar_launcher.py"
        for message in ('{"action":"quit"}\n', ""):
            result = subprocess.run(
                [sys.executable, str(launcher)],
                input=message,
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            for line in result.stdout.splitlines():
                self.assertIn("state", json.loads(line))

    @unittest.skipUnless(os.name == "nt", "Windows ABI sizes")
    def test_windows_native_structure_layout(self):
        from otter_sidecar.win32 import DEVICE, DEVMODE, INPUT

        self.assertEqual(ctypes.sizeof(DEVMODE), 220)
        self.assertEqual(ctypes.sizeof(DEVICE), 840)
        self.assertEqual(ctypes.sizeof(INPUT), 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)

    @unittest.skipUnless(
        sys.platform.startswith("linux") and os.environ.get("DISPLAY"), "Xvfb integration"
    )
    def test_x11_capture_mirror_and_input_cleanup(self):
        from otter_sidecar.x11 import X11

        capture = X11(
            Options(mode="mirror"), Video(640, 640, 30, 8), threading.Event(), lambda *_: None
        )
        from otter_sidecar import protocol as p
        from otter_sidecar.protocol import Touch

        try:
            video = capture.prepare()
            self.assertGreater(video.width, 0)
            frames = capture.frames()
            first = next(frames)
            self.assertTrue(any(n[0] & 31 == 5 for n in first))
            capture.touch(Touch(0, 0, 32768, 32768, 65535))
            self.assertTrue(capture.down)
            capture.cancel_input()
            self.assertFalse(capture.down)
            for phase, dy in ((p.BEGAN, 0), (p.CHANGED, 6000), (p.CHANGED, -9000), (p.ENDED, 0)):
                capture.gesture(p.Gesture(p.SCROLL, phase, 32768, 32768, 3000, dy))
            capture.gesture(p.Gesture(p.SECONDARY_CLICK, p.BEGAN, 32768, 32768, 0, 0))
            self.assertFalse(capture.down)
        finally:
            capture.close()


class PackagingTests(unittest.TestCase):
    def test_ubuntu_package_installs_every_host_module(self):
        root = Path(__file__).resolve().parents[2]
        meson = (root / "linux/meson.build").read_text(encoding="utf-8")
        for module in sorted((root / "sidecar_host/otter_sidecar").glob("*.py")):
            self.assertIn(f"'../sidecar_host/otter_sidecar/{module.name}'", meson, module.name)
