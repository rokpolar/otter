import threading
import unittest

from otter_sidecar.application.controller import HostController
from otter_sidecar.application.diagnostics import EventLog, report
from otter_sidecar.domain.model import Options


class DiagnosticsTests(unittest.TestCase):
    def test_log_keeps_only_the_latest_lines(self):
        log = EventLog(capacity=3)
        for number in range(5):
            log.add(f"event {number}")
        self.assertEqual(
            [line.split(" ", 1)[1] for line in log.recent()], ["event 2", "event 3", "event 4"]
        )

    def test_report_has_environment_settings_and_events(self):
        text = report(Options(), ["12:00:00 paused: Paused | x"], {"XDG_SESSION_TYPE": "wayland"})
        lines = text.splitlines()
        self.assertEqual(lines[0], "Otter host diagnostics")
        self.assertIn("Session: wayland", lines)
        self.assertIn("mode='extend'", text)
        self.assertEqual(lines[-1], "12:00:00 paused: Paused | x")
        self.assertTrue(report(Options(), [], {}).endswith("Recent events (0):\nnone\n"))

    def test_controller_records_what_it_shows(self):
        shown = threading.Event()
        controller = HostController(lambda _event: shown.set())
        try:
            controller.start(Options(mode="mirror"))
            self.assertTrue(shown.wait(2))
            text = controller.diagnostics(Options(mode="mirror"))
            self.assertIn("preparing:", text)
            self.assertIn("mode='mirror'", text)
        finally:
            controller.close()


if __name__ == "__main__":
    unittest.main()
