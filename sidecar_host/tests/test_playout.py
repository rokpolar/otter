"""The jitter buffer of the tablet's microphone, against simulated clocks and networks."""

import math
import random
import unittest
from array import array

from otter_sidecar.backends.playout import Playout

RATE, SAMPLES = 48000, 960
PACKET = SAMPLES / RATE
TONE = 2 * math.pi * 440 / RATE


def tone(first, channels=1, samples=SAMPLES):
    values = [round(8000 * math.sin(TONE * (first + n))) for n in range(samples)]
    return array("h", [value for value in values for _channel in range(channels)]).tobytes()


class PlayoutTests(unittest.TestCase):
    def setUp(self):
        self.playout = Playout(RATE, 1)
        self.chunks = []

    def run_link(self, seconds, delay, ppm=0.0, sound=None, lost=()):
        """Packets of a tablet whose clock is `ppm` off, each `delay(index)` seconds late. Returns
        how much sound waited when each packet came in."""
        waited, arrivals, now, last = [], [], 0.0, 0.0
        for index in range(round(seconds / PACKET)):
            last = max(last, index * PACKET * (1 + ppm * 1e-6) + delay(index))  # TCP keeps order.
            arrivals.append((last, index))
        for arrival, index in arrivals:
            while now + 0.01 < arrival:
                now += 0.01
                self.chunks += self.playout.idle(now)
            if index in lost:
                continue
            if self.playout.end is not None:
                waited.append(self.playout.end / RATE - arrival)
            pcm = sound(index) if sound else bytes(SAMPLES * 2)
            self.chunks += self.playout.add(pcm, index - 1 in lost, arrival)
        return waited

    def check_timeline(self):
        """One chunk after the other, except where the timeline says that it jumps."""
        end = None
        for chunk in self.chunks:
            if not chunk.restart:
                self.assertAlmostEqual(chunk.at, end, delta=0.5 / RATE)
            elif end is not None:
                self.assertGreaterEqual(chunk.at, end)
            end = chunk.at + len(chunk.data) / 2 / RATE

    def clicks(self, limit):
        """Samples that don't follow from the two before, as they do in a pure tone. Where a fade
        begins the slope changes, by 460 at most for this tone; a step would be up to 8000."""
        sound = array("h", b"".join(chunk.data for chunk in self.chunks))
        factor = 2 * math.cos(TONE)
        return [
            index
            for index in range(2, len(sound))
            if abs(sound[index] - factor * sound[index - 1] + sound[index - 2]) > limit
        ]

    def test_an_even_stream_passes_unchanged(self):
        self.run_link(5, lambda _index: 0.0, sound=lambda index: tone(index * SAMPLES))
        self.assertEqual([chunk.restart for chunk in self.chunks[:3]], [True, False, False])
        self.assertAlmostEqual(self.chunks[0].at, Playout.AHEAD)
        sent = b"".join(tone(index * SAMPLES) for index in range(1, 250))
        self.assertEqual(b"".join(chunk.data for chunk in self.chunks[1:]), sent)
        self.assertEqual((self.playout.silence, self.playout.left_out), (0, 0))

    def test_40_minutes_of_drift_neither_fill_nor_drain_the_buffer(self):
        for ppm in (-300, -40, 40, 300):
            with self.subTest(ppm=ppm):
                self.setUp()
                # Only the length matters here, and working out millions of zeros takes a minute.
                self.playout._resize = lambda _samples, frames: array("h", bytes(frames * 2))
                chance = random.Random(1)
                waited = self.run_link(2400, lambda _i, c=chance: c.random() * 0.015, ppm)
                self.assertEqual((self.playout.silence, self.playout.left_out), (0, 0))
                self.assertGreater(min(waited), 0.025)
                self.assertLess(max(waited), 0.075)
                self.check_timeline()

    def test_correcting_the_drift_is_not_heard(self):
        self.run_link(60, lambda _index: 0.0, ppm=-500, sound=lambda index: tone(index * SAMPLES))
        lengths = {len(chunk.data) // 2 for chunk in self.chunks}
        self.assertGreater(len(lengths), 1)  # It did have to correct.
        self.assertEqual(self.clicks(150), [])

    def test_a_stall_becomes_silence_and_the_delay_goes_back_down(self):
        def delay(index):
            return 0.4 if index == 100 else 0.0  # And everything behind it waits as well.

        waited = self.run_link(12, delay, sound=lambda index: tone(index * SAMPLES))
        self.assertGreater(self.playout.silence, 0.3)
        self.assertLessEqual(max(waited), Playout.LIMIT + PACKET + 0.02)
        self.assertLess(waited[-1], Playout.AHEAD + Playout.HURRY + 0.01)
        self.assertEqual(self.clicks(500), [])
        self.check_timeline()

    def test_a_missing_packet_is_joined_without_a_click(self):
        # Short enough to be covered by what waits: the sound goes straight on after the gap.
        self.playout.add(tone(0), False, 0.0)
        self.playout.add(tone(1500), False, 0.02)
        jumped = self.playout.last[0]
        (after,) = self.playout.add(tone(5000), True, 0.04)
        self.assertLess(abs(array("h", after.data)[0] - jumped), 100)
        self.setUp()
        lost = {20, 21, 22, 23}
        self.run_link(1, lambda _i: 0.0, sound=lambda index: tone(index * SAMPLES), lost=lost)
        self.assertEqual(self.clicks(500), [])
        self.assertGreater(self.playout.silence, 0)

    def test_a_flood_never_piles_up(self):
        for index in range(500):
            self.chunks += self.playout.add(tone(index * SAMPLES), False, 1.0)
        self.assertLessEqual(self.playout.end / RATE - 1.0, Playout.LIMIT + PACKET)

    def test_a_worker_that_slept_goes_on_from_now(self):
        self.playout.add(tone(0), False, 1.0)
        chunks = self.playout.idle(31.0)
        self.assertTrue(chunks[0].restart)
        self.assertGreaterEqual(chunks[0].at, 31.0)
        self.assertLess(len(chunks), 5)

    def test_nothing_plays_before_the_first_packet(self):
        self.assertEqual(self.playout.idle(5.0), [])

    def test_stereo_channels_stay_apart(self):
        self.playout = Playout(RATE, 2)
        self.playout.step = 2
        left = array("h", [value for n in range(SAMPLES) for value in (n, -n)])
        (chunk,) = self.playout.add(left.tobytes(), False, 0.0)
        (second,) = self.playout.add(left.tobytes(), False, 0.02)
        self.assertEqual(len(second.data) % 4, 0)
        for data in (chunk.data, second.data):
            played = array("h", data)
            self.assertTrue(all(a == -b for a, b in zip(played[::2], played[1::2])))


if __name__ == "__main__":
    unittest.main()
