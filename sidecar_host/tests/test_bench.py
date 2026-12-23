import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/bench/tablet.py"
spec = importlib.util.spec_from_file_location("tablet_bench", SCRIPT)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)

CAMERA_SCRIPT = SCRIPT.with_name("check_ubuntu_camera.py")
camera_spec = importlib.util.spec_from_file_location("ubuntu_camera_bench", CAMERA_SCRIPT)
camera_bench = importlib.util.module_from_spec(camera_spec)
camera_spec.loader.exec_module(camera_bench)

# `adb logcat -v epoch` as Android 16 prints it.
LOGCAT = """\
--------- beginning of main
 1764590000.100  1234  1300 I Otter.StreamServer: Listening on port 27183
 1764590001.000  1234  1300 I Otter.StreamServer: Computer connected over ADB
 1764590001.350  1234  1301 I Otter.VideoSession: Video 1920x1200 configured
 1764590001.340  1234  1301 I Otter.Decoder: Decoder configured 1920x1200
 1764590001.384  1234  1234 I Otter.Decoder: First video frame rendered
 1764590011.400  1234  1234 I Otter.Decoder: Frame intervals: n=599 median=16.7ms p95=17.1ms max=48.0ms over50ms=0
 1764590021.400  1234  1234 I Otter.Decoder: Frame intervals: n=598 median=16.6ms p95=18.0ms max=66.2ms over50ms=2 latency median=12.5ms p95=20.1ms max=31.0ms
"""


class UbuntuCameraTests(unittest.TestCase):
    def signer(self, path, signer):
        answers = {"filename": f"/lib/modules/7.0.0-1-generic/{path}/v4l2loopback.ko.zst"}
        answers["signer"] = signer
        with patch.object(camera_bench, "ask", lambda *command: answers.get(command[-2], "")):
            return dict(camera_bench.environment(None, None))["Module signer"]

    def test_only_a_module_built_on_this_pc_is_reported_as_dkms(self):
        canonical = "Canonical Ltd. Kernel Module Signing"
        for path, signer in (
            ("ubuntu/dkms/v4l2loopback", canonical),
            ("kernel/v4l2loopback", canonical),
            ("updates/dkms", canonical),
        ):
            self.assertEqual(self.signer(path, signer), canonical, path)
        self.assertEqual(self.signer("ubuntu/dkms/v4l2loopback", ""), "no signature found")
        for path in ("updates/dkms", "updates", "extra/dkms"):
            for signer in ("", "my-pc Secure Boot Module Signature key"):
                self.assertIn("built on this PC (DKMS)", self.signer(path, signer), path)


class BenchTests(unittest.TestCase):
    def test_parses_one_run_on_the_tablet_clock(self):
        run = bench.parse(LOGCAT)
        self.assertEqual(run["connect_ms"], 384)
        self.assertEqual(run["decoder_ms"], 44)
        self.assertEqual([w["over50"] for w in run["windows"]], [0, 2])

    def test_runs_without_any_otter_line_are_silent(self):
        # The Otter.* tag filter drops an older build's SubMonitor.* lines, leaving only headers.
        filtered = "--------- beginning of main\n"
        self.assertTrue(bench.silent([bench.parse(filtered), bench.parse("")]))
        connected_only = bench.parse(
            " 1764590001.000  1 1 I Otter.StreamServer: Computer connected over ADB\n"
        )
        self.assertFalse(bench.silent([bench.parse(""), connected_only]))

    def test_missing_events_are_blank_not_zero(self):
        run = bench.parse(
            " 1764590001.000  1 1 I Otter.StreamServer: Computer connected over ADB\n"
        )
        self.assertIsNone(run["connect_ms"])
        self.assertIn("| 1 | — | — / 1 | — | — | — | — |", bench.summarize([run]))

    def test_summary_gives_each_run_then_median_and_max(self):
        first = bench.parse(LOGCAT)
        second = dict(first, connect_ms=500, decoder_ms=40)
        table = bench.summarize([first, second]).splitlines()
        self.assertEqual(
            table[2], "| 1 | 384 | 384 / 1 | 44 | 16.6 / 18.0 / 66.2 | 2 | 12.5 / 20.1 / 31.0 |"
        )
        self.assertEqual(table[4], "| Median | 442 | | 42 | | | |")
        self.assertEqual(table[5], "| Max | 500 | | 44 | | | |")
        # The header says what the window columns are: not a p95 over the whole run (#42).
        self.assertIn("worst window p95", table[0])

    def test_a_failed_attempt_is_not_paired_with_the_next_ones_frame(self):
        log = (
            " 100.000  1 1 I Otter.StreamServer: Computer connected over ADB\n"
            " 100.200  1 1 I Otter.Decoder: Decoder configured 1920x1200\n"
            " 106.000  1 1 I Otter.StreamServer: Computer connected over ADB\n"
            " 106.300  1 1 I Otter.Decoder: Decoder configured 1920x1200\n"
            " 106.400  1 1 I Otter.Decoder: First video frame rendered\n"
        )
        run = bench.parse(log)
        self.assertEqual(run["connect_ms"], 400)
        self.assertEqual(run["decoder_ms"], 100)
        self.assertEqual((run["wait_ms"], run["attempts"]), (6400, 2))

    def test_lines_from_before_the_run_are_ignored(self):
        older = " 1764589990.000  1 1 I Otter.Decoder: Frame intervals: n=10 median=99.0ms p95=99.0ms max=99.0ms over50ms=9\n"
        run = bench.parse(older + LOGCAT, since=1764590000.0)
        self.assertEqual([w["over50"] for w in run["windows"]], [0, 2])


if __name__ == "__main__":
    unittest.main()
