"""What the Ubuntu window says and draws at each step. No GTK, so it runs anywhere."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "linux"))

from otter.desk_layout import COMPUTER, STAGE, TABLET, place
from otter.status import ConnectionMemory, Step, host_status, priority
from otter_sidecar.domain.model import Options, TransportConfig
from otter_sidecar.i18n import detect_language, set_language

USB, WIFI = Options(), Options(transport=TransportConfig("wifi"))
STARTING = {"state": "preparing", "detail": "", "starting": True}
WAITING = {"state": "waiting", "detail": ""}
PREPARING = {"state": "preparing", "detail": ""}
PAUSED = {"state": "paused", "detail": ""}
LIVE = {
    "state": "streaming",
    "detail": "",
    "width": 1920,
    "height": 1200,
    "measuredFps": 60,
    "bitrate": 18,
}


class WindowStatusTests(unittest.TestCase):
    def setUp(self):
        set_language("en")
        self.addCleanup(set_language, detect_language())
        self.memory = ConnectionMemory()

    def status(self, event, options=USB, active=True, wifi=None):
        video = event if event.get("width") else None
        return host_status(event, active, wifi or {}, self.memory, options, video)

    def test_waiting_says_what_to_do_or_what_is_wrong(self):
        self.assertEqual(self.status(STARTING).title, "Waiting for a tablet")
        self.assertEqual(self.status(STARTING).hint, "Plug in a USB-C cable or create a code.")
        self.assertIn("saved tablet", self.status(STARTING, WIFI).hint)
        self.assertEqual(self.status(WAITING | {"detail": "unlock"}).hint, "unlock")
        self.assertEqual(self.status(WAITING, wifi={"problem": "no network"}).hint, "no network")
        self.memory.observe({"state": "error", "detail": "no encoder"})
        self.assertEqual(self.status(WAITING).hint, "no encoder")

    def test_code_and_permission_come_from_wifi(self):
        self.assertEqual(self.status(WAITING, wifi={"invitation": "x"}).step, Step.PAIRING)
        asking = self.status(WAITING, wifi={"approval": "x", "pending": "Tab"})
        self.assertEqual((asking.step, asking.title), (Step.ASKING, "Connect “Tab”?"))

    def test_live_names_the_place_and_the_link(self):
        live = self.status(LIVE)
        self.assertEqual(live.title, "The tablet is to the right of the PC")
        self.assertEqual(live.facts, "USB cable, 1920×1200, 60 fps")
        slow = self.status(LIVE | {"congested": True}, WIFI)
        self.assertTrue(slow.congested)
        self.assertFalse(self.status(LIVE | {"congested": True, "bitrate": 4}, WIFI).congested)
        self.memory.observe(LIVE)
        self.memory.observe({"state": "streaming", "detail": "touch stopped"})
        self.assertEqual(self.status(LIVE).hint, "touch stopped")

    def test_stopping_is_a_pause_or_a_failure(self):
        self.assertEqual(self.status(PAUSED, active=False).step, Step.PAUSED)
        failed = self.status({"state": "error", "detail": "adb"}, active=False)
        self.assertEqual((failed.step, failed.hint), (Step.FAILED, "adb"))

    def test_a_dropped_tablet_stays_lost_until_it_answers(self):
        for event in (LIVE, {"state": "error", "detail": "closed"}, WAITING):
            self.memory.observe(event)
        self.assertEqual(self.status(WAITING).step, Step.LOST)
        self.assertEqual(self.status(WAITING).hint, "Check the cable.")
        self.memory.observe(PREPARING)
        self.assertEqual(self.status(PREPARING).step, Step.CONNECTING)
        self.assertEqual(self.status(WAITING).step, Step.WAITING)

    def test_a_settings_change_is_not_a_loss(self):
        self.memory.restart()
        self.assertEqual(self.status(WAITING).step, Step.WAITING)
        self.memory.observe(LIVE)
        self.memory.restart()
        self.memory.restart()
        for event in (STARTING, WAITING):
            self.memory.observe(event)
            self.assertEqual(self.status(event).step, Step.CONNECTING)
        self.memory.observe({"state": "error", "detail": "closed"})
        self.assertEqual(self.status(WAITING).step, Step.WAITING)

    def test_priority_is_the_nearest_bitrate(self):
        self.assertEqual([priority(*p) for p in ((0, 0), (0, 30), (4, 30))], [18, 30, 8])


class DeskLayoutTests(unittest.TestCase):
    def inside(self, center, size):
        for value, half, limit in zip(center, (size[0] / 2, size[1] / 2), STAGE):
            self.assertTrue(half <= value <= limit - half, center)

    def test_everything_stays_in_the_picture_and_drops_where_it_is(self):
        for step in Step:
            for side in ("left", "right", "above", "below"):
                layout = place(step, "extend", side)
                self.assertEqual(layout.drop(*layout.tablet), side)
                self.assertIsNone(layout.drop(*layout.computer))
                self.inside(layout.computer, COMPUTER)
                self.inside(layout.tablet, TABLET)
                self.inside(place(step, "mirror", side).tablet, TABLET)

    def test_distance_follows_the_connection(self):
        steps = (Step.LIVE, Step.PAUSED, Step.CONNECTING, Step.LOST, Step.WAITING)
        layouts = [place(step, "extend", "right") for step in steps]
        gaps = [layout.tablet[0] - layout.computer[0] for layout in layouts]
        self.assertEqual(gaps, sorted(gaps))


if __name__ == "__main__":
    unittest.main()
