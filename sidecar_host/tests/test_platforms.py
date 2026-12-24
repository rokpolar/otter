import ctypes
import json
import os
import re
import subprocess
import sys
import threading
import unittest
from pathlib import Path

from otter_sidecar import i18n
from otter_sidecar.domain.errors import SetupRequired
from otter_sidecar.domain.model import Options, Video
from otter_sidecar.process import run_command


class RuntimeTests(unittest.TestCase):
    def test_cli_quit_and_eof_exit_cleanly(self):
        launcher = Path(__file__).resolve().parents[1] / "sidecar_launcher.py"
        for message in ('{"action":"quit"}\n', '\ufeff{"action":"quit"}\n', ""):
            result = subprocess.run(
                [sys.executable, str(launcher)],
                input=message,
                capture_output=True,
                encoding="utf-8",
                timeout=5,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            for line in result.stdout.splitlines():
                self.assertEqual(json.loads(line)["state"], "paused")

    def test_cli_speaks_utf8_in_every_language_whatever_the_code_page(self):
        launcher = Path(__file__).resolve().parents[1] / "sidecar_launcher.py"
        # A Korean Windows pipe is cp949, which has no é, 対 or 请. The third line isn't UTF-8.
        lines = [b'{"action":"nope"}', '{"action":"무엇"}'.encode(), "깨짐".encode("cp949")]
        for language in i18n.SUPPORTED_LANGUAGES:
            env = os.environ | {
                "PYTHONUTF8": "0",
                "PYTHONIOENCODING": "cp949",
                "OTTER_LANG": language,
            }
            with self.subTest(language=language):
                result = subprocess.run(
                    [sys.executable, str(launcher)],
                    input=b"\r\n".join([*lines, b'{"action":"quit"}', b""]),
                    capture_output=True,
                    env=env,
                    timeout=10,
                )
                self.assertEqual((result.returncode, result.stderr), (0, b""))
                events = [json.loads(line) for line in result.stdout.decode("utf-8").splitlines()]
                self.assertEqual([e["state"] for e in events], ["error"] * 3 + ["paused"])
                title = i18n.CATALOGS.get(language, {}).get("Check the settings")
                self.assertEqual(events[0]["title"], title or "Check the settings")

    def test_commands_leave_the_hosts_stdin_alone(self):
        # The app keeps that pipe open and sends commands on it. `adb shell` reads its stdin.
        reads = "import sys; print(len(sys.stdin.read()))"
        code = (
            "import sys; from otter_sidecar.process import run_command; "
            f"print(run_command([sys.executable, '-c', {reads!r}], timeout=5).stdout)"
        )
        with subprocess.Popen(
            [sys.executable, "-c", code],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=Path(__file__).resolve().parents[1],
        ) as host:
            self.assertEqual(host.stdout.read().strip(), b"0")

    def test_command_output_is_utf8_whatever_the_code_page(self):
        # adb's own words, such as "연결할 수 없음", and a byte that isn't UTF-8 at all.
        code = "import sys; [s.buffer.write('é 없음'.encode() + b'\\xff') for s in (sys.stdout, sys.stderr)]"
        result = run_command([sys.executable, "-c", code])
        self.assertEqual((result.stdout, result.stderr), ("é 없음\ufffd",) * 2)

    @unittest.skipUnless(os.name == "nt", "Windows ABI sizes")
    def test_windows_native_structure_layout(self):
        from otter_sidecar.backends.win32 import DEVICE, DEVMODE, INPUT

        self.assertEqual(ctypes.sizeof(DEVMODE), 220)
        self.assertEqual(ctypes.sizeof(DEVICE), 840)
        self.assertEqual(ctypes.sizeof(INPUT), 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)

    def test_extend_says_why_when_the_virtual_monitor_is_the_main_display(self):
        from otter_sidecar.backends.win32 import (
            DEVICE,
            DEVMODE,
            DISPLAY_ATTACHED,
            DISPLAY_PRIMARY,
        )
        from otter_sidecar.backends.windows import WindowsBackend

        self.addCleanup(i18n.set_language, i18n.current_language())
        i18n.set_language("en")
        backend = WindowsBackend.__new__(WindowsBackend)
        real, virtual = "Intel(R) UHD Graphics", "Virtual Display Driver"

        def select(*names, main):
            displays = [
                DEVICE(
                    name=name,
                    description=name,
                    flags=DISPLAY_ATTACHED | (DISPLAY_PRIMARY if name == main else 0),
                )
                for name in names
            ]
            return backend._select_virtual_display([(d, DEVMODE()) for d in displays])[0].name

        for chosen in ("", virtual):
            backend.options = Options(virtual_display=chosen)
            with self.subTest(virtual_display=chosen):
                self.assertEqual(select(real, virtual, main=real), virtual)
                # The driver is there, so sending people to the setup guide would be wrong.
                with self.assertRaisesRegex(
                    RuntimeError, "is the main display right now"
                ) as raised:
                    select(real, virtual, main=virtual)
                self.assertNotIsInstance(raised.exception, SetupRequired)
                with self.assertRaisesRegex(SetupRequired, "needs a signed virtual display"):
                    select(real, main=real)

    @unittest.skipUnless(
        sys.platform.startswith("linux") and os.environ.get("DISPLAY"), "Xvfb integration"
    )
    def test_x11_capture_mirror_and_input_cleanup(self):
        from otter_sidecar import protocol as p
        from otter_sidecar.backends.x11 import X11Backend
        from otter_sidecar.protocol import Touch

        capture = X11Backend(
            Options(mode="mirror"), Video(640, 640, 30, 8), threading.Event(), lambda *_args: None
        )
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
    def test_windows_app_has_the_release_version(self):
        root = Path(__file__).resolve().parents[2]
        props = (root / "windows/Directory.Build.props").read_text(encoding="utf-8")
        gradle = (root / "android/app/build.gradle.kts").read_text(encoding="utf-8")
        version = re.search(r'versionName = "([^"]+)"', gradle).group(1)
        self.assertIn(f"<Version>{version}</Version>", props)

    def test_ubuntu_package_installs_every_host_and_shell_module(self):
        root = Path(__file__).resolve().parents[2]
        meson = (root / "linux/meson.build").read_text(encoding="utf-8")
        for module in sorted((root / "sidecar_host/otter_sidecar").rglob("*.py")):
            rel = module.relative_to(root / "sidecar_host").as_posix()
            self.assertIn(f"'../sidecar_host/{rel}'", meson, rel)
        for module in sorted((root / "linux/otter").rglob("*.py")):
            rel = module.relative_to(root / "linux").as_posix()
            self.assertIn(f"'{rel}'", meson, rel)
