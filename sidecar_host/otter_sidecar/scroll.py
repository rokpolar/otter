"""Turn GESTURE scroll steps into whole wheel steps for hosts without smooth scrolling."""

from .protocol import BEGAN, ENDED, MOMENTUM_END


class WheelSteps:
    """Accumulates finger movement in pixels; a step is `pixels` of movement.

    Signs follow the finger: a positive y step means the finger moved down, so the
    content should follow it down (wheel "up").
    """

    def __init__(self, pixels):
        self.pixels = pixels
        self.rest_x = self.rest_y = 0.0

    def add(self, phase, dx, dy):
        if phase == BEGAN:
            self.rest_x = self.rest_y = 0.0
        self.rest_x += dx / self.pixels
        self.rest_y += dy / self.pixels
        steps = int(self.rest_x), int(self.rest_y)
        self.rest_x -= steps[0]
        self.rest_y -= steps[1]
        if phase in (ENDED, MOMENTUM_END):
            self.rest_x = self.rest_y = 0.0
        return steps
