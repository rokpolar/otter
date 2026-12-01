"""Windows display arrangement and pointer input for the shared USB host."""

import ctypes as C
import os

from .adb import SetupRequired, executable
from .ffmpeg import FrameCapture
from .i18n import _
from .model import Rect, adjacent
from .protocol import SECONDARY_CLICK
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
    load_user32,
)


class Backend:
    def __init__(self, options, video, stop, emit):
        if os.name != "nt":
            raise SetupRequired(_("Run this on a Windows host."))
        self.options, self.video, self.stop, self.emit = options, video, stop, emit
        self.user = load_user32()
        # 120 wheel units (one notch, about 3 lines) per 50 px of finger movement.
        self.wheel = WheelSteps(10)
        self.ffmpeg = executable("ffmpeg")
        self.original = self.applied = self.target = None
        self.layout_applied = None
        self.down = False
        self._capture = None

    def _mode(self, name, index=ENUM_CURRENT_SETTINGS):
        mode = DEVMODE(size=C.sizeof(DEVMODE))
        return mode if self.user.EnumDisplaySettingsW(name, index, C.byref(mode)) else None

    def _displays(self):
        displays = []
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

    def prepare(self):
        displays = self._displays()
        primary = next(((d, m) for d, m in displays if d.flags & DISPLAY_PRIMARY), None)
        if not primary:
            raise SetupRequired(_("Couldn't find the main display to share."))
        device, mode = primary
        primary_rect = Rect(mode.position.x, mode.position.y, mode.width, mode.height)
        if self.options.mode == "mirror":
            self.rect = primary_rect
            self.video = self.video.fit(mode.width, mode.height)
            return self._ready()
        # Only use a virtual adapter explicitly identified by its driver. Never
        # repurpose a physical secondary monitor or silently mirror on failure.
        candidates = [
            (d, m)
            for d, m in displays
            if not d.flags & DISPLAY_PRIMARY
            and any(
                word in d.description.lower()
                for word in ("virtual", "indirect", "idd", "spacedesk")
            )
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
        if not device.flags & DISPLAY_ATTACHED:
            raise SetupRequired(
                _(
                    "In Windows display settings, set the virtual monitor to “Extend these displays”."
                )
            )
        index, chosen = 0, None
        while True:
            candidate = self._mode(device.name, index)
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
        self.rect = adjacent(primary_rect, chosen.width, chosen.height, self.options.position)
        # Preserve every other display's current geometry and reject overlap.
        for other, current in displays:
            if other.name in (primary[0].name, device.name) or not other.flags & DISPLAY_ATTACHED:
                continue
            if (
                self.rect.x < current.position.x + current.width
                and current.position.x < self.rect.x + self.rect.width
                and self.rect.y < current.position.y + current.height
                and current.position.y < self.rect.y + self.rect.height
            ):
                raise SetupRequired(
                    _("Another monitor is in the selected position. Choose another side.")
                )
        chosen.position = POINT(self.rect.x, self.rect.y)
        chosen.fields |= DM_DISPLAY_GEOMETRY
        if (
            self.user.ChangeDisplaySettingsExW(device.name, C.byref(chosen), None, CDS_TEST, None)
            != 0
        ):
            raise SetupRequired(_("Windows doesn't support this virtual display mode."))
        self.target, self.original = device.name, original
        if self.user.ChangeDisplaySettingsExW(self.target, C.byref(chosen), None, 0, None) != 0:
            raise SetupRequired(_("Couldn't apply the virtual display position."))
        self.applied = chosen
        self.layout_applied = self._layout()
        return self._ready()

    def _ready(self):
        self._capture = FrameCapture(self.ffmpeg, self.video, self.rect, self.stop)
        return self.video

    def frames(self):
        yield from self._capture.frames()

    def interrupt(self):
        if self._capture:
            self._capture.interrupt()

    def touch(self, touch):
        flags = MOUSE_MOVE
        if touch.action == 0:
            self.down = True
            flags |= MOUSE_LEFT_DOWN
        elif touch.action == 2 and self.down:
            self.down = False
            flags |= MOUSE_LEFT_UP
        self._mouse(touch.x, touch.y, flags)

    def gesture(self, gesture):
        if gesture.kind == SECONDARY_CLICK:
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
            self._mouse(gesture.x, gesture.y, MOUSE_MOVE | MOUSE_WHEEL, steps_y * 24)
        if steps_x:
            self._mouse(gesture.x, gesture.y, MOUSE_MOVE | MOUSE_HWHEEL, -steps_x * 24)

    def _mouse(self, nx, ny, flags, data=0):
        x, y = self.rect.point(nx, ny)
        origin_x, origin_y = self.user.GetSystemMetrics(76), self.user.GetSystemMetrics(77)
        width, height = self.user.GetSystemMetrics(78), self.user.GetSystemMetrics(79)
        if width < 2 or height < 2:
            return
        event = INPUT(
            0,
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

    def cancel_input(self):
        if self.down:
            self.down = False
            event = INPUT(0, MOUSE(0, 0, 0, MOUSE_LEFT_UP, 0, 0))
            self.user.SendInput(1, C.byref(event), C.sizeof(INPUT))

    def close(self):
        self.interrupt()
        self.cancel_input()
        if self.applied and self.target:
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
