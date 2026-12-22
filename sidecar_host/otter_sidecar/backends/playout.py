"""When each packet of the tablet's sound is played. Pure arithmetic: no threads, no audio system.

The tablet's packets come unevenly and its clock isn't this computer's clock. Sound is therefore
laid out about 40 ms ahead, on a timeline that never stops: what is missing becomes silence, and
the slow drift between the clocks is taken up by packets made a sample or two longer or shorter.
"""

import sys
from array import array
from dataclasses import dataclass


@dataclass(frozen=True)
class Chunk:
    at: float  # Seconds on the clock that `now` comes from.
    data: bytes
    restart: bool  # The timeline itself jumped: this doesn't continue the chunk before.


class Playout:
    AHEAD = 0.040  # Sound still waiting when the latest packet of the last second came in.
    SLACK = 0.005  # That much more or less isn't corrected.
    LIMIT = 0.120  # Never more than this waits, plus the packet that comes in.
    HURRY = 0.030  # Over AHEAD by more than this: leave out a packet a second to catch up.
    FLOOR = 0.012  # Less than this waits: play silence.
    FILL = 0.010
    FADE = 0.005
    MAX_STEP = 2  # Samples per packet: 0.2 % in packets of 20 ms, far above any real drift.

    def __init__(self, rate: int, channels: int):
        self.rate = rate
        self.channels = channels
        self.end: int | None = None  # Where the timeline ends, in samples since time 0.
        self.last = [0] * channels
        self.joined = False  # The next packet follows the one before without a gap.
        self.restarting = False
        self.waited: list[float] = []
        self.heard = 0.0
        self.step = 0
        self.silence = self.left_out = 0.0  # Seconds, for tests and measurements.

    def add(self, pcm: bytes, gap: bool, now: float) -> list[Chunk]:
        """One packet of 16-bit little-endian sound, which arrived at `now`."""
        samples = array("h", pcm)
        if sys.byteorder == "big":
            samples.byteswap()
        length = len(samples) // self.channels / self.rate
        if gap:
            self.joined = False
        if self.end is None or self.end < now * self.rate:
            self._restart(now)
        waiting = self.end / self.rate - now
        if waiting > self.LIMIT:
            return self._leave_out(length)
        self.waited.append(waiting)
        self.heard += length
        if self.heard >= 1:
            spare = min(self.waited) - self.AHEAD
            self._measure_again()
            if spare > self.HURRY:
                return self._leave_out(length)
            self.step = max(-self.MAX_STEP, min(self.MAX_STEP, int(spare / self.SLACK)))
        if self.step:
            samples = self._resize(samples, len(samples) // self.channels - self.step)
        if not self.joined:
            self._ease_in(samples)
            self.joined = True
        return [self._place(samples)]

    def idle(self, now: float) -> list[Chunk]:
        """Call at least every 10 ms: a microphone that goes quiet still delivers sound."""
        if self.end is None:
            return []
        chunks = []
        if self.end < now * self.rate:
            self._restart(now, ahead=0)
        while self.end / self.rate - now < self.FLOOR:
            samples = array("h", bytes(round(self.FILL * self.rate) * self.channels * 2))
            if self.joined:
                self._ease_in(samples)  # From the last sample down to nothing.
            self.joined = False
            self.last = [0] * self.channels
            self.silence += self.FILL
            chunks.append(self._place(samples))
            self._measure_again()
        return chunks

    def _restart(self, now: float, ahead: float = AHEAD) -> None:
        self.end = round((now + ahead) * self.rate)
        self.restarting = True
        self.joined = False
        self._measure_again()

    def _measure_again(self) -> None:
        self.waited.clear()
        self.heard = 0.0
        self.step = 0

    def _leave_out(self, length: float) -> list[Chunk]:
        self.joined = False
        self.left_out += length
        return []

    def _place(self, samples: array) -> Chunk:
        at, restart = self.end / self.rate, self.restarting
        self.restarting = False
        self.end += len(samples) // self.channels
        self.last = list(samples[-self.channels :])
        if sys.byteorder == "big":
            samples = array("h", samples)
            samples.byteswap()
        return Chunk(at, samples.tobytes(), restart)

    def _ease_in(self, samples: array) -> None:
        """Fades from the last sample that was played, so that no gap is heard as a click."""
        count = min(round(self.FADE * self.rate), len(samples) // self.channels)
        for index in range(count):
            share = (index + 1) / count
            for channel in range(self.channels):
                at = index * self.channels + channel
                samples[at] = round(self.last[channel] * (1 - share) + samples[at] * share)

    def _resize(self, samples: array, frames: int) -> array:
        """The same sound in slightly more or fewer samples, by linear interpolation."""
        channels, before = self.channels, len(samples) // self.channels
        resized = array("h", bytes(frames * channels * 2))
        scale = (before - 1) / (frames - 1)
        for index in range(frames):
            place = index * scale
            low = min(int(place), before - 2)
            share = place - low
            for channel in range(channels):
                first = samples[low * channels + channel]
                second = samples[(low + 1) * channels + channel]
                resized[index * channels + channel] = round(first + (second - first) * share)
        return resized
