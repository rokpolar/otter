"""Turn GESTURE scroll steps into whole wheel steps for hosts without smooth scrolling."""

from ..protocol.packets import GesturePhase


class WheelSteps:
    """Accumulates finger movement in pixels; a step is `pixels` of movement.

    Signs follow the finger: a positive y step means the finger moved down, so the
    content should follow it down (wheel "up").
    """

    def __init__(self, pixels: float):
        self.pixels = pixels
        self.rest_x = 0.0
        self.rest_y = 0.0

    def add(self, phase: int, dx: float, dy: float) -> tuple[int, int]:
        if phase == GesturePhase.BEGAN:
            self.rest_x = 0.0
            self.rest_y = 0.0
        self.rest_x += dx / self.pixels
        self.rest_y += dy / self.pixels
        steps = int(self.rest_x), int(self.rest_y)
        self.rest_x -= steps[0]
        self.rest_y -= steps[1]
        if phase in (GesturePhase.ENDED, GesturePhase.MOMENTUM_END):
            self.rest_x = 0.0
            self.rest_y = 0.0
        return steps
