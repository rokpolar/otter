"""The Ubuntu window's connection state and QR picture, without a display or a tablet."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "linux"))

try:
    import cairo
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from otter.session import HostSession
    from otter.ui.sidecar_page import PairingCode
except (ImportError, ValueError) as error:
    raise unittest.SkipTest(f"GTK 4 is not installed: {error}")

from otter.camera import CameraSetup, Setup
from otter.status import Step
from otter_sidecar.domain.model import TransportConfig

WAITING = {"state": "waiting", "detail": "", "active": True}
LIVE = {"state": "streaming", "detail": "", "active": True, "width": 1920, "height": 1200}
LIVE |= {"bitrate": 18, "measuredFps": 60}


class FakeGLib:
    """Timers that run when the test says so."""

    SOURCE_REMOVE = False

    def __init__(self):
        self.timers = {}
        self.last = 0

    def timeout_add(self, milliseconds, action):
        self.last += 1
        self.timers[self.last] = (milliseconds, action)
        return self.last

    def source_remove(self, source):
        del self.timers[source]

    def fire(self, milliseconds):
        for source, (delay, action) in list(self.timers.items()):
            if delay == milliseconds:
                del self.timers[source]
                action()


class SessionTestCase(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.glib = FakeGLib()
        for patcher in (
            patch.dict(os.environ, {"OTTER_CONFIG_DIR": scratch.name}),
            patch("otter.session.GLib", self.glib),
            patch("otter.session.HostController"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.session = HostSession()
        self.session.start()
        self.session._apply(WAITING)

    @property
    def step(self):
        return self.session.status.step

    @property
    def transport(self):
        return self.session.options.transport.kind

    def wifi(self, **fields):
        self.session._apply({"state": "wifi", "wifi": {"port": 27184, **fields}})


class RestartTests(SessionTestCase):
    def test_a_restart_for_the_camera_cannot_get_stuck(self):
        self.session._apply(LIVE)
        with patch("otter.session.inspect", return_value=CameraSetup(Setup.READY, "")):
            self.session.camera_changed()
        self.session._apply(WAITING)
        self.assertEqual(self.step, Step.CONNECTING)
        self.glib.fire(8000)
        self.assertEqual(self.step, Step.WAITING)

    def test_a_new_connection_method_does_not_wait_for_the_old_tablet(self):
        self.session._apply(LIVE)
        self.session.set_transport("wifi")
        self.session._apply(LIVE)  # The old connection reports until the restart.
        self.glib.fire(350)
        self.session._apply(WAITING)
        self.assertEqual(self.step, Step.WAITING)

    def test_other_settings_still_wait_for_the_tablet(self):
        self.session._apply(LIVE)
        self.session.update(mode="mirror")
        self.glib.fire(350)
        self.session._apply(WAITING)
        self.assertEqual(self.step, Step.CONNECTING)


class CodeTests(SessionTestCase):
    def create(self):
        self.session.create_code()
        self.glib.fire(350)
        self.session._apply(WAITING)
        self.wifi(invitation="otter-pair:x")
        self.assertEqual((self.step, self.transport), (Step.PAIRING, "wifi"))

    def cancel(self):
        self.session.cancel_code()
        self.assertEqual(self.session.controller.wifi_command.call_args, call("cancel", None))
        self.wifi()

    def test_cancel_returns_to_usb(self):
        self.create()
        self.cancel()
        self.assertEqual(self.transport, "usb")
        self.glib.fire(350)
        started = self.session.controller.start.call_args.args[0]
        self.assertEqual(started.transport.kind, "usb")

    def test_a_second_code_still_returns_to_usb(self):
        self.create()
        self.wifi()  # The first one expired.
        self.create()
        self.cancel()
        self.assertEqual(self.transport, "usb")

    def test_cancel_keeps_a_wifi_connection_that_was_there_or_got_used(self):
        def chosen():
            self.session.set_transport("wifi")
            self.create()

        def approved():
            self.create()
            self.session.decide(True)

        def connected():
            self.create()
            self.wifi(activePeer="a")

        for before in (chosen, approved, connected):
            with self.subTest(before.__name__):
                self.session.set_transport("usb")
                before()
                self.cancel()
                self.assertEqual(self.transport, "wifi")


class QualityTests(SessionTestCase):
    def quality(self):
        return self.session.options.bitrate, self.session.options.fps

    def test_every_priority_undoes_lower_quality(self):
        for bitrate in (8, 18, 30):
            self.session.lower_quality()
            self.assertEqual(self.quality(), (4, 30))
            self.assertIsNone(self.session.priority)
            self.session.prioritize(bitrate)
            self.assertEqual(self.quality(), (bitrate, 0))
            self.assertEqual(self.session.priority, bitrate)

    def test_a_chosen_frame_rate_survives_a_priority(self):
        self.session.update(bitrate=18, fps=30, transport=TransportConfig("wifi"))
        self.session.prioritize(30)
        self.assertEqual(self.quality(), (30, 30))


class QrTests(unittest.TestCase):
    def drawn(self, modules, side):
        """The columns and rows the picture reaches, for a code that is all black."""
        surface = cairo.ImageSurface(cairo.FORMAT_A8, side, side)
        code = SimpleNamespace(matrix=[[True] * modules] * modules)
        PairingCode._draw(code, None, cairo.Context(surface), side, side)
        surface.flush()
        data, stride = bytes(surface.get_data()), surface.get_stride()
        rows = [y for y in range(side) if any(data[y * stride : y * stride + side])]
        columns = [x for x in range(side) if data[rows[0] * stride + x]]
        self.assertEqual(rows, columns)
        return rows

    def test_dense_codes_fill_the_picture_and_keep_a_margin(self):
        for modules in (65, 85, 93, 109, 125):
            with self.subTest(modules=modules):
                drawn = self.drawn(modules, 200)
                self.assertEqual(len(drawn), drawn[-1] - drawn[0] + 1)  # No gaps.
                self.assertGreaterEqual(len(drawn), 125 if modules < 85 else 168)
                self.assertGreaterEqual(drawn[0], 8)
                self.assertLess(drawn[-1], 192)


if __name__ == "__main__":
    unittest.main()
