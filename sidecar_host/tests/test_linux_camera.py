"""Preparing Ubuntu's virtual camera: the root helper, how it is called, and what is installed."""

import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "linux"))

from otter import camera
from otter.camera import CameraSetup, Setup
from otter_sidecar.backends import v4l2
from otter_sidecar.i18n import CATALOGS, detect_language, set_language

SCRIPT = ROOT / "linux/scripts/prepare-camera.sh"


@unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "runs the POSIX helper without root")
class HelperScriptTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        (self.root / "bin").mkdir()
        self.log = self.root / "log"
        self.log.touch()
        for name in ("modinfo", "modprobe", "udevadm"):
            self.command(name)

    def command(self, name, code=0):
        path = self.root / "bin" / name
        path.write_text(f'#!/bin/sh\nprintf "%s|" {name} "$@" >> "{self.log}"\nexit {code}\n')
        path.chmod(0o755)

    def run_script(self, *arguments, root=True):
        environ = {"OTTER_TEST_ROOT": str(self.root)} if root else {}
        return subprocess.run(
            ["/bin/sh", str(SCRIPT), *arguments], env=environ, capture_output=True, timeout=10
        ).returncode

    def files(self):
        return sorted(str(p.relative_to(self.root)) for p in (self.root / "etc").rglob("*.conf"))

    def test_loads_the_module_the_way_chrome_needs_it(self):
        self.assertEqual(self.run_script(), 0)
        self.assertIn(
            "modprobe|v4l2loopback|exclusive_caps=1|card_label=Otter Camera|", self.log.read_text()
        )
        self.assertFalse((self.root / "etc").exists())  # Not kept without being asked.

    def test_never_touches_a_module_another_app_loaded(self):
        (self.root / "sys/module/v4l2loopback").mkdir(parents=True)
        self.assertEqual(self.run_script(), 0)
        self.assertEqual(self.log.read_text(), "")
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"rmmod|modprobe\s+(-r|--remove)|apt|mokutil")

    def test_says_why_it_could_not(self):
        self.command("modprobe", 1)
        self.assertEqual(self.run_script("--persist"), 4)
        self.command("modinfo", 1)
        self.assertEqual(self.run_script("--persist"), 3)
        self.assertFalse((self.root / "etc").exists())

    def test_keeping_it_and_forgetting_it(self):
        self.assertEqual(self.run_script("--persist"), 0)
        expected = ["etc/modprobe.d/otter-camera.conf", "etc/modules-load.d/otter-camera.conf"]
        self.assertEqual(self.files(), expected)
        options = (self.root / expected[0]).read_text()
        self.assertEqual(
            options, 'options v4l2loopback exclusive_caps=1 card_label="Otter Camera"\n'
        )
        postrm = (ROOT / "linux/debian/postrm").read_text(encoding="utf-8")
        for name in expected:
            self.assertIn(f"/{name}", postrm)
        self.assertEqual(self.run_script("--forget"), 0)
        self.assertEqual(self.files(), [])

    def test_refuses_anything_else(self):
        self.assertEqual(self.run_script("--unload"), 2)
        self.assertEqual(self.run_script("--persist", "extra"), 2)
        self.assertEqual(self.run_script(root=False), 2)
        self.assertEqual(self.log.read_text(), "")


class PrepareTests(unittest.TestCase):
    def setUp(self):
        set_language("en")
        self.addCleanup(set_language, detect_language())

    def test_only_a_helper_that_root_alone_can_change_is_run(self):
        if os.name != "nt":
            with tempfile.TemporaryDirectory() as scratch:
                path = Path(scratch) / "prepare-camera"
                missing = str(Path(scratch) / "missing")
                path.touch()
                path.chmod(0o755)
                owner = path.stat().st_uid
                self.assertEqual(camera.helper((missing, str(path)), owner), str(path))
                self.assertIsNone(camera.helper((str(path),), owner + 1))
                path.chmod(0o775)
                self.assertIsNone(camera.helper((str(path),), owner))
        run = Mock()
        self.assertIn(".deb", camera.run_helper(find=lambda: None, run=run))
        run.assert_not_called()

    def test_the_answer_says_what_to_do(self):
        def answer(code):
            run = Mock(return_value=SimpleNamespace(returncode=code))
            text = camera.run_helper("--persist", find=lambda: "/helper", run=run)
            self.assertEqual(run.call_args.args[0], ["pkexec", "/helper", "--persist"])
            return text

        self.assertEqual(answer(0), "")
        self.assertIn("password", answer(126))
        self.assertIn("linux-modules-v4l2loopback-generic", answer(3))
        self.assertIn("signed", answer(4))
        self.assertTrue(answer(1))
        for error in (FileNotFoundError(), subprocess.TimeoutExpired("pkexec", 1)):
            run = Mock(side_effect=error)
            self.assertTrue(camera.run_helper(find=lambda: "/helper", run=run))

    def test_the_state_comes_from_the_devices(self):
        device = v4l2.VideoDevice("/dev/video0", v4l2.LOOPBACK_DRIVER, "Otter Camera", 2)
        Gst = Mock()
        with patch.object(camera, "MODULE", Path("/nonexistent")):
            state = camera.inspect(lambda: None, lambda: Gst).state
            self.assertEqual(state, Setup.NEEDED)
        with patch.object(camera, "MODULE", ROOT):
            self.assertEqual(camera.inspect(lambda: None, lambda: Gst).state, Setup.BUSY)
        ready = camera.inspect(lambda: device, lambda: Gst)
        self.assertEqual((ready.state, ready.device), (Setup.READY, "Otter Camera"))
        self.assertEqual(camera.inspect(lambda: device, lambda: None).state, Setup.NO_PLUGINS)

    def test_notes_exist_for_every_state(self):
        status = {"device": "Otter Camera", "width": 1280, "height": 720, "fps": 30}
        status |= {"detail": "why"}
        for language in ("en", "ko"):
            set_language(language)
            for state in Setup:
                note = camera.setup_note(CameraSetup(state, "Otter Camera"))
                self.assertTrue(note)
                self.assertNotIn("{", note)
            notes = [
                camera.camera_note(status | {"state": state, "reason": reason})
                for state in ("ready", "starting", "active", "stopped", "error")
                for reason in range(5)
            ]
            self.assertTrue(all(notes))
            self.assertFalse(any("·" in note or "{" in note for note in notes))
        self.assertEqual(camera.camera_note({}), "")


class PackagingTests(unittest.TestCase):
    MESON = (ROOT / "linux/meson.build").read_text(encoding="utf-8")

    def test_every_module_is_installed(self):
        sources = [*(ROOT / "linux/otter").rglob("*.py")]
        sources += (ROOT / "sidecar_host/otter_sidecar").rglob("*.py")
        for path in sources:
            relative = os.path.relpath(path, ROOT / "linux").replace(os.sep, "/")
            self.assertIn(f"'{relative}'", self.MESON)

    def test_every_translation_is_installed_next_to_the_modules(self):
        block = re.search(
            r"install_sources\(\s*\[([^\]]*)\],\s*pure: true,\s*subdir: 'otter_sidecar/locales'",
            self.MESON,
        )
        installed = re.findall(r"'\.\./sidecar_host/otter_sidecar/locales/(.+)\.json'", block[1])
        self.assertEqual(sorted(installed), sorted(CATALOGS))

    def test_the_prompt_runs_only_the_installed_helper(self):
        self.assertIn("'libexecdir'", self.MESON)
        self.assertIn("rename: 'prepare-camera'", self.MESON)
        self.assertTrue(
            all(path.endswith("/libexec/otter/prepare-camera") for path in camera.HELPERS)
        )
        policy = (ROOT / "linux/data/com.rokpolar.otter.policy.in").read_text(encoding="utf-8")
        self.assertIn('policykit.exec.path">@HELPER@<', policy)
        self.assertEqual(set(re.findall(r"<allow_\w+>(\w+)<", policy)), {"auth_admin"})

    @unittest.skipIf(os.name == "nt", "file modes")
    def test_installing_prepares_nothing_and_needs_no_dkms(self):
        self.assertEqual([p.name for p in (ROOT / "linux/debian").iterdir()], ["postrm"])
        self.assertTrue((ROOT / "linux/debian/postrm").stat().st_mode & stat.S_IXUSR)
        packages = (ROOT / "linux/otter/packages.py").read_text(encoding="utf-8")
        self.assertNotIn("v4l2loopback", packages)


if __name__ == "__main__":
    unittest.main()
