"""Where the PC and the tablet sit in the picture. Distance says how connected the tablet is, side
says how the displays are arranged, and overlap says mirroring. Units of a 600 x 290 stage."""

from dataclasses import dataclass

from .status import OUTLINE_STEPS, Step

STAGE = (600, 290)
COMPUTER = (216, 136)
TABLET = (132, 84)
GAP = 6
SIDES = {"right": (1, 0), "left": (-1, 0), "above": (0, -1), "below": (0, 1)}
DRIFT = {Step.LIVE: 0, Step.PAUSED: 18, Step.CONNECTING: 34, Step.LOST: 58}


@dataclass(frozen=True)
class DeskLayout:
    """All spots are centers on the stage."""

    computer: tuple[float, float]
    tablet: tuple[float, float]
    rope_from: tuple[float, float]
    rope_to: tuple[float, float]
    stand: bool

    def drop(self, x: float, y: float) -> str | None:
        """What dropping the tablet with its center there means: a side, or None for mirroring."""
        x, y = x - self.computer[0], y - self.computer[1]
        if abs(x) < COMPUTER[0] * 0.42 and abs(y) < COMPUTER[1] * 0.42:
            return None
        x, y = x / (COMPUTER[0] + TABLET[0]), y / (COMPUTER[1] + TABLET[1])
        if abs(x) > abs(y):
            return "right" if x > 0 else "left"
        return "below" if y > 0 else "above"


def place(step: Step, mode: str, side: str) -> DeskLayout:
    dx, dy = SIDES[side]
    mirror = mode == "mirror"
    if mirror and step not in OUTLINE_STEPS and step != Step.ASKING:
        away = {Step.CONNECTING: 18, Step.PAUSED: 9}.get(step, 0)
        tablet, world = (104 + away, 44 + away * 0.3), (-30, -10)
    else:
        drift = DRIFT.get(step, 64) * (0.28 if dy else 1)
        tablet = (
            dx * (COMPUTER[0] / 2 + GAP + TABLET[0] / 2 + drift),
            dy * (COMPUTER[1] / 2 + GAP + TABLET[1] / 2 + drift) if dy else 22,
        )
        world = (
            -dx * (TABLET[0] + GAP + drift) / 2,
            -dy * (TABLET[1] + GAP + drift) / 2 - (12 if dy < 0 else 10) if dy else -10,
        )
    cx, cy = STAGE[0] / 2 + world[0], 146 + world[1]
    level = 0 if dy else 22
    return DeskLayout(
        computer=(cx, cy),
        tablet=(cx + tablet[0], cy + tablet[1]),
        rope_from=(cx + dx * (COMPUTER[0] / 2 + 8), cy + dy * (COMPUTER[1] / 2 + 6) + level),
        rope_to=(
            cx + tablet[0] - dx * (TABLET[0] / 2 + 8),
            cy + tablet[1] - dy * (TABLET[1] / 2 + 6),
        ),
        stand=side != "below" or mirror,
    )
