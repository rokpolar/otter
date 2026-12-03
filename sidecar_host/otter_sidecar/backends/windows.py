"""Windows display arrangement, FFmpeg capture, and Win32 SendInput pointer injection."""

import ctypes as C
import os
import threading
from collections.abc import Iterator

from ..domain.errors import SetupRequired
from ..domain.model import Options, Rect, Video, adjacent
from ..domain.ports import DisplayBackend
from ..i18n import _
from ..process import executable
from ..protocol.packets import Gesture, GestureKind, Touch, TouchAction
from .ffmpeg import FfmpegCapture
from .scroll import WheelSteps
from .win32 import (
    CDS_TEST,
    DEVICE,
    DEVMODE,
    DISPLAY_ATTACHED,
    DISPLAY_MIRROR,
    DISPLAY_PRIMARY,
    DM_DISPLAY_GEOMETRY,
    ENUM_CURRENT_SETTINGS,
    ENUM_REGISTRY_SETTINGS,
    INPUT,
    INPUT_MOUSE,
    MOUSE,
    MOUSE_ABSOLUTE,
    MOUSE_HWHEEL,
    MOUSE_LEFT_DOWN,
    MOUSE_LEFT_UP,
    MOUSE_MOVE,
    MOUSE_RIGHT_DOWN,
    MOUSE_RIGHT_UP,
    MOUSE_VIRTUAL_DESKTOP,
    MOUSE_WHEEL,
    POINT,
    SM_CXVIRTUALSCREEN,
    SM_CYVIRTUALSCREEN,
    SM_XVIRTUALSCREEN,
    SM_YVIRTUALSCREEN,
    load_user32,
)

VIRTUAL_ADAPTER_KEYWORDS = ("virtual", "indirect", "idd", "spacedesk")
WHEEL_UNITS_PER_STEP = 24


class WindowsBackend(DisplayBackend):
    """Windows display backend using Win32 ChangeDisplaySettingsExW, FFmpeg gdigrab, and SendInput."""

    def __init__(self, options: Options, video: Video, stop: threading.Event, emit):
        if os.name != "nt":
            raise SetupRequired(_("Run this on a Windows host."))
        self.options = options
        self.video = video
        self.stop = stop
        self.emit = emit
        self.user = load_user32()
        # 120 wheel units (one notch, about 3 lines) per 50 px of finger movement.
        self.wheel = WheelSteps(10)
        self.ffmpeg = executable("ffmpeg")
        self.rect: Rect | None = None
        self.original: DEVMODE | None = None
        self.applied: DEVMODE | None = None
        self.target: str | None = None
        self.layout_applied = None
        self.down = False
        self._capture: FfmpegCapture | None = None

    def _mode(self, name: str, index: int = ENUM_CURRENT_SETTINGS) -> DEVMODE | None:
        mode = DEVMODE(size=C.sizeof(DEVMODE))
        return mode if self.user.EnumDisplaySettingsW(name, index, C.byref(mode)) else None

    def _displays(self) -> list[tuple[DEVICE, DEVMODE]]:
        displays: list[tuple[DEVICE, DEVMODE]] = []
        index = 0
        while True:
            device = DEVICE(size=C.sizeof(DEVICE))
            if not self.user.EnumDisplayDevicesW(None, index, C.byref(device), 0):
                break
            index += 1
            if device.flags & DISPLAY_MIRROR:  # Exclude mirroring drivers.
                continue
            mode = self._mode(device.name) or self._mode(device.name, ENUM_REGISTRY_SETTINGS)
            if mode and mode.width and mode.height:
                displays.append((device, mode))
        return displays

    def _layout(self):
        return sorted(
            (d.name, m.position.x, m.position.y, m.width, m.height, m.orientation, m.frequency)
            for d, m in self._displays()
            if d.flags & DISPLAY_ATTACHED
        )

    def prepare(self) -> Video:
        displays = self._displays()
        primary = next(((d, m) for d, m in displays if d.flags & DISPLAY_PRIMARY), None)
        if not primary:
            raise SetupRequired(_("Couldn't find the main display to share."))
        primary_device, primary_mode = primary
        primary_rect = Rect(
            primary_mode.position.x,
            primary_mode.position.y,
            primary_mode.width,
            primary_mode.height,
        )
        if self.options.mode == "mirror":
            self.rect = primary_rect
            self.video = self.video.fit(primary_mode.width, primary_mode.height)
            return self._start_capture()

        device, original = self._select_virtual_display(displays)
        chosen = self._find_matching_mode(device.name)
        self.rect = adjacent(primary_rect, chosen.width, chosen.height, self.options.position)
        self._ensure_no_overlap(displays, primary_device.name, device.name)
        self._apply_virtual_display(device.name, original, chosen)
        return self._start_capture()

    def _select_virtual_display(
        self, displays: list[tuple[DEVICE, DEVMODE]]
    ) -> tuple[DEVICE, DEVMODE]:
        # Only use a virtual adapter explicitly identified by its driver. Never
        # repurpose a physical secondary monitor or silently mirror on failure.
        candidates = [
            (d, m)
            for d, m in displays
            if not (d.flags & DISPLAY_PRIMARY)
            and any(word in d.description.lower() for word in VIRTUAL_ADAPTER_KEYWORDS)
        ]
        if self.options.virtual_display:
            candidates = [(d, m) for d, m in candidates if d.name == self.options.virtual_display]
        if len(candidates) != 1:
            raise SetupRequired(
                _(
                    "Extend needs a signed virtual display driver and one virtual monitor. See the setup guide, then extend to it in Windows display settings."
                )
            )
        device, original = candidates[0]
        if not (device.flags & DISPLAY_ATTACHED):
            raise SetupRequired(
                _(
                    "In Windows display settings, set the virtual monitor to “Extend these displays”."
                )
            )
        return device, original

    def _find_matching_mode(self, device_name: str) -> DEVMODE:
        index = 0
        chosen: DEVMODE | None = None
        while True:
            candidate = self._mode(device_name, index)
            if candidate is None:
                break
            index += 1
            if (candidate.width, candidate.height) == (self.video.width, self.video.height):
                chosen = candidate
                if candidate.frequency == self.video.fps:
                    break
        if chosen is None:
            raise SetupRequired(
                _(
                    "The virtual display driver doesn't offer the selected resolution. Add the mode to the driver or pick another resolution under Quality."
                )
            )
        return chosen

    def _ensure_no_overlap(
        self, displays: list[tuple[DEVICE, DEVMODE]], primary_name: str, virtual_name: str
    ) -> None:
        assert self.rect is not None
        for other, current in displays:
            if other.name in (primary_name, virtual_name) or not (other.flags & DISPLAY_ATTACHED):
                continue
            other_rect = Rect(current.position.x, current.position.y, current.width, current.height)
            if self.rect.overlaps(other_rect):
                raise SetupRequired(
                    _("Another monitor is in the selected position. Choose another side.")
                )

    def _apply_virtual_display(self, device_name: str, original: DEVMODE, chosen: DEVMODE) -> None:
        assert self.rect is not None
        chosen.position = POINT(self.rect.x, self.rect.y)
        chosen.fields |= DM_DISPLAY_GEOMETRY
        if (
            self.user.ChangeDisplaySettingsExW(device_name, C.byref(chosen), None, CDS_TEST, None)
            != 0
        ):
            raise SetupRequired(_("Windows doesn't support this virtual display mode."))
        self.target, self.original = device_name, original
        if self.user.ChangeDisplaySettingsExW(self.target, C.byref(chosen), None, 0, None) != 0:
            raise SetupRequired(_("Couldn't apply the virtual display position."))
        self.applied = chosen
        self.layout_applied = self._layout()

    def _start_capture(self) -> Video:
        assert self.rect is not None
        self._capture = FfmpegCapture(self.ffmpeg, self.video, self.rect, self.stop)
        return self.video

    def frames(self) -> Iterator[list[bytes]]:
        assert self._capture is not None
        yield from self._capture.frames()

    def interrupt(self) -> None:
        if self._capture:
            self._capture.interrupt()

    def touch(self, touch: Touch) -> None:
        flags = MOUSE_MOVE
        if touch.action == TouchAction.DOWN:
            self.down = True
            flags |= MOUSE_LEFT_DOWN
        elif touch.action == TouchAction.UP and self.down:
            self.down = False
            flags |= MOUSE_LEFT_UP
        self._mouse(touch.x, touch.y, flags)

    def gesture(self, gesture: Gesture) -> None:
        assert self.rect is not None
        if gesture.kind == GestureKind.SECONDARY_CLICK:
            self._mouse(gesture.x, gesture.y, MOUSE_MOVE | MOUSE_RIGHT_DOWN)
            self._mouse(gesture.x, gesture.y, MOUSE_RIGHT_UP)
            return
        steps_x, steps_y = self.wheel.add(
            gesture.phase,
            gesture.dx * self.rect.width / 65535,
            gesture.dy * self.rect.height / 65535,
        )
        # Finger down shows the content above (wheel forward); finger left shows the right side.
        if steps_y:
            self._mouse(
                gesture.x, gesture.y, MOUSE_MOVE | MOUSE_WHEEL, steps_y * WHEEL_UNITS_PER_STEP
            )
        if steps_x:
            self._mouse(
                gesture.x, gesture.y, MOUSE_MOVE | MOUSE_HWHEEL, -steps_x * WHEEL_UNITS_PER_STEP
            )

    def _mouse(self, nx: int, ny: int, flags: int, data: int = 0) -> None:
        assert self.rect is not None
        x, y = self.rect.point(nx, ny)
        origin_x = self.user.GetSystemMetrics(SM_XVIRTUALSCREEN)
        origin_y = self.user.GetSystemMetrics(SM_YVIRTUALSCREEN)
        width = self.user.GetSystemMetrics(SM_CXVIRTUALSCREEN)
        height = self.user.GetSystemMetrics(SM_CYVIRTUALSCREEN)
        if width < 2 or height < 2:
            return
        event = INPUT(
            INPUT_MOUSE,
            MOUSE(
                round((x - origin_x) * 65535 / (width - 1)),
                round((y - origin_y) * 65535 / (height - 1)),
                data & 0xFFFFFFFF,
                flags | MOUSE_ABSOLUTE | MOUSE_VIRTUAL_DESKTOP,
                0,
                0,
            ),
        )
        if self.user.SendInput(1, C.byref(event), C.sizeof(INPUT)) != 1:
            raise PermissionError(
                _(
                    "Windows blocked the input. Apps running as administrator and secure screens can't be controlled."
                )
            )

    def cancel_input(self) -> None:
        if self.down:
            self.down = False
            event = INPUT(INPUT_MOUSE, MOUSE(0, 0, 0, MOUSE_LEFT_UP, 0, 0))
            self.user.SendInput(1, C.byref(event), C.sizeof(INPUT))

    def close(self) -> None:
        self.interrupt()
        self.cancel_input()
        if self.applied and self.target and self.original:
            current = self._mode(self.target)
            # Do not undo a layout the user changed while sharing.
            if (
                self._layout() == self.layout_applied
                and current
                and (current.position.x, current.position.y, current.width, current.height)
                == (
                    self.applied.position.x,
                    self.applied.position.y,
                    self.applied.width,
                    self.applied.height,
                )
            ):
                self.user.ChangeDisplaySettingsExW(
                    self.target, C.byref(self.original), None, 0, None
                )
            self.applied = None
