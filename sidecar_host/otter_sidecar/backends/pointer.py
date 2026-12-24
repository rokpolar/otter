import logging
import threading
import time
from abc import abstractmethod

from ..domain.model import Options, Rect, Video
from ..domain.ports import DisplayBackend, EmitCallback
from ..protocol.packets import Gesture, GesturePhase, Touch, TouchAction


class PointerBackend(DisplayBackend):
    def __init__(self, options: Options, video: Video, stop: threading.Event, emit: EmitCallback):
        self.options = options
        self.video = video
        self.stop = stop
        self.emit = emit
        self.down = False

    def touch(self, touch: Touch) -> None:
        pressed = None
        if touch.action == TouchAction.DOWN and not self.down:
            pressed = True
        elif touch.action == TouchAction.UP and self.down:
            pressed = False
        self._send_pointer(touch, pressed)
        if pressed is not None:
            self.down = pressed

    def cancel_input(self) -> None:
        if self.down:
            self._retry_release(self._release_primary)

    def _release_primary(self):
        self._send_pointer(None, False)
        self.down = False

    @staticmethod
    def _retry_release(release):
        for attempt in range(3):
            try:
                release()
                return
            except Exception:
                if attempt == 2:
                    logging.getLogger(__name__).warning(
                        "Could not release the pointer button", exc_info=True
                    )
                else:
                    time.sleep(0.01)

    @abstractmethod
    def _send_pointer(self, position: Touch | None, pressed: bool | None) -> None: ...


class WheelSteps:
    def __init__(self, pixels: float):
        self.pixels = pixels
        self.rest_x = 0.0
        self.rest_y = 0.0

    def from_gesture(self, gesture: Gesture, rect: Rect) -> tuple[int, int]:
        return self.add(
            gesture.phase, gesture.dx * rect.width / 65535, gesture.dy * rect.height / 65535
        )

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
