"""The real virtual microphone. Needs a PipeWire session of its own: tests/gnome-headless.sh sets
OTTER_TEST_PIPEWIRE=1 inside one."""

import json
import math
import os
import subprocess
import tempfile
import threading
import time
import unittest
from array import array
from unittest.mock import patch

from otter_sidecar.backends import create_mic_sink, pipewire
from otter_sidecar.domain.ports import MicSinkError
from otter_sidecar.protocol import MicFailure, MicStart

RATE = 48000
TONE = 2 * math.pi * 440 / RATE


def tone(first, samples=960):
    return array(
        "h", [round(8000 * math.sin(TONE * (first + n))) for n in range(samples)]
    ).tobytes()


def nodes():
    dump = subprocess.run(["pw-dump"], capture_output=True, text=True, timeout=10).stdout
    found = [item.get("info", {}).get("props", {}) for item in json.loads(dump)]
    return [node for node in found if node.get("node.name") == pipewire.NODE_NAME]


class Listener:
    """An app that records from the microphone, asking for `latency` milliseconds."""

    def __init__(self, latency=20):
        self.process = subprocess.Popen(
            ["pw-cat", "--record", "--target", pipewire.NODE_NAME, "--latency", f"{latency}ms"]
            + ["--rate", str(RATE), "--channels", "1", "--format", "s16", "-"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        self.sound = bytearray()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        while part := self.process.stdout.read1(65536):
            self.sound += part

    def stop(self):
        self.process.terminate()
        self.process.wait(5)
        self.reader.join(5)
        self.process.stdout.close()
        # Newer versions of pw-cat write a file header in front of raw sound too.
        return array("h", bytes(self.sound[: len(self.sound) // 2 * 2]))[100:]


def analyse(sound):
    """How many seconds of tone there are, and where it breaks."""
    first = next((index for index, value in enumerate(sound) if abs(value) > 500), len(sound))
    heard = sound[first + 480 :]
    factor = 2 * math.cos(TONE)
    breaks = [
        index
        for index in range(2, len(heard))
        if abs(heard[index] - factor * heard[index - 1] + heard[index - 2]) > 500
    ]
    return len(heard) / RATE, breaks


@unittest.skipUnless(os.environ.get("OTTER_TEST_PIPEWIRE") == "1", "needs a PipeWire session")
class VirtualMicrophoneTests(unittest.TestCase):
    def setUp(self):
        self.sink = create_mic_sink()
        self.assertIsNotNone(self.sink, "the virtual microphone isn't available")
        self.addCleanup(self.sink.close)
        self.stopping = threading.Event()
        self.thread = None
        self.problem = None
        self.delivered = threading.Event()

    def feed(self, start=MicStart(1, 1, RATE, 960), packet=tone):
        """What the microphone's worker thread does while a tablet sends an even stream."""

        def work():
            began, index = time.monotonic(), 0
            try:
                self.sink.open(start)
                while not self.stopping.is_set():
                    if time.monotonic() >= began + index * start.frame_samples / start.sample_rate:
                        self.sink.write(packet(index * start.frame_samples), False)
                        index += 1
                    if self.sink.poll():
                        self.delivered.set()
                    time.sleep(0.004)
            except MicSinkError as error:
                self.problem = error
            finally:
                self.sink.close()

        self.thread = threading.Thread(target=work, daemon=True)
        self.thread.start()
        self.addCleanup(self.finish)
        self.assertTrue(self.delivered.wait(5), self.problem)

    def finish(self):
        self.stopping.set()
        self.thread.join(5)

    def test_apps_see_it_only_while_it_is_on(self):
        self.assertEqual(nodes(), [])
        self.feed()
        (node,) = nodes()
        self.assertEqual(node["media.class"], "Audio/Source")
        self.assertEqual(node["node.description"], "Otter Microphone")
        began = time.monotonic()
        self.finish()
        self.assertLess(time.monotonic() - began, 1)
        self.assertEqual(nodes(), [])

    def test_apps_that_come_and_go_with_other_latencies_all_hear_it_whole(self):
        # 5 ms makes PipeWire want rounds shorter than a buffer, which stalled 1.0 for good.
        self.feed()
        long = Listener(100)
        time.sleep(1)
        short = Listener(5)
        time.sleep(1.5)
        sounds = {"short": short.stop()}
        time.sleep(1)
        sounds["long"] = long.stop()
        time.sleep(0.5)
        again = Listener(20)
        time.sleep(1.5)
        sounds["again"] = again.stop()
        for (name, sound), least in zip(sounds.items(), (1, 2.8, 1)):
            with self.subTest(name):
                seconds, breaks = analyse(sound)
                self.assertGreater(seconds, least)
                # A busy test machine may miss a deadline; a stall or a wrong size breaks often.
                self.assertLess(len(breaks), 6, breaks[:10])
        self.assertIsNone(self.problem)

    def test_a_tablet_with_another_rate_and_two_channels(self):
        def stereo(first):
            values = array("h", bytes(882 * 2))
            for n in range(441):
                values[2 * n] = values[2 * n + 1] = round(
                    8000 * math.sin(TONE * RATE / 44100 * (first + n))
                )
            return values.tobytes()

        self.feed(MicStart(1, 2, 44100, 441), stereo)
        listener = Listener()
        time.sleep(1.5)
        seconds, breaks = analyse(listener.stop())
        self.assertGreater(seconds, 1)
        self.assertLess(len(breaks), 6, breaks[:10])

    def test_the_end_of_pipewire_ends_it(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, PIPEWIRE_RUNTIME_DIR=folder),
        ):
            daemon = subprocess.Popen(
                ["pipewire"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            self.addCleanup(daemon.wait)
            self.addCleanup(daemon.kill)
            limit = time.monotonic() + 5
            while not (connection := pipewire.connect_daemon()) and time.monotonic() < limit:
                time.sleep(0.02)
            connection.close()
            self.feed()
            daemon.kill()
            self.thread.join(2)
            self.assertFalse(self.thread.is_alive())
            self.assertEqual(self.problem.failure, MicFailure.DEVICE)
            with self.assertRaises(MicSinkError):  # And it can't be started without one.
                self.sink.open(MicStart(2, 1, RATE, 960))
            self.sink.close()


if __name__ == "__main__":
    unittest.main()
