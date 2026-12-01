import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/bench/tablet.py"
spec = importlib.util.spec_from_file_location("tablet_bench", SCRIPT)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)

# `adb logcat -v epoch` as Android 16 prints it.
LOGCAT = """\
--------- beginning of main
 1764590000.100  1234  1300 I SubMonitor.StreamServer: Listening on port 27183
 1764590001.000  1234  1300 I SubMonitor.StreamServer: Computer connected over ADB
 1764590001.350  1234  1301 I Otter.VideoSession: Video 1920x1200 configured
 1764590001.340  1234  1301 I SubMonitor.Decoder: Decoder configured 1920x1200
 1764590001.384  1234  1234 I SubMonitor.Decoder: First video frame rendered
 1764590011.400  1234  1234 I SubMonitor.Decoder: Frame intervals: n=599 median=16.7ms p95=17.1ms max=48.0ms over50ms=0
 1764590021.400  1234  1234 I SubMonitor.Decoder: Frame intervals: n=598 median=16.6ms p95=18.0ms max=66.2ms over50ms=2 latency median=12.5ms p95=20.1ms max=31.0ms
"""


class BenchTests(unittest.TestCase):
    def test_parses_one_run_on_the_tablet_clock(self):
        run = bench.parse(LOGCAT)
        self.assertEqual(run["connect_ms"], 384)
        self.assertEqual(run["decoder_ms"], 44)
        self.assertEqual([w["over50"] for w in run["windows"]], [0, 2])

    def test_missing_events_are_blank_not_zero(self):
        run = bench.parse(
            " 1764590001.000  1 1 I SubMonitor.StreamServer: Computer connected over ADB\n"
        )
        self.assertIsNone(run["connect_ms"])
        self.assertIn("| 1 | — | — | — | — | — |", bench.summarize([run]))

    def test_summary_gives_each_run_then_median_and_max(self):
        first = bench.parse(LOGCAT)
        second = dict(first, connect_ms=500, decoder_ms=40)
        table = bench.summarize([first, second]).splitlines()
        self.assertEqual(table[2], "| 1 | 384 | 44 | 16.6 / 18.0 / 66.2 | 2 | 12.5 / 20.1 / 31.0 |")
        self.assertEqual(table[4], "| Median | 442 | 42 | | | |")
        self.assertEqual(table[5], "| Max | 500 | 44 | | | |")


if __name__ == "__main__":
    unittest.main()
